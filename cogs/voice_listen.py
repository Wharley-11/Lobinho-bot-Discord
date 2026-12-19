from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import discord
from davey import MediaType
from discord.ext import commands, voice_recv
from discord.ext.voice_recv.opus import PacketDecoder, VoiceData

from core.config import LLM_MAX_HISTORY_TURNS, VOICE_CHANNEL_ID
from services.cog_command_error import cog_command_error as handle_cog_command_error
from services.llm import FALLBACK_REPLIES, RATE_LIMIT_REPLY, stream_voice_reply
from services.stt import PCM_FRAME_BYTES, pcm_rms, transcribe_pcm

logger = logging.getLogger(__name__)

# Aceita "Lobinho, como você está?", "Lobinho. ...", "Robinho, ..." (erro comum de STT)
WAKE_RE = re.compile(r"^\s*(?:lobinho|robinho)[\s,.:;!?-]*", re.IGNORECASE)
OPUS_INVALID_PACKET = -4
# A malformed payload can fail during parsing or later as an invalid decode argument.
OPUS_PACKET_DECODE_ERRORS = frozenset({discord.opus.BAD_ARG, OPUS_INVALID_PACKET})
_opus_packet_drop_count = 0
_dave_packet_drop_count = 0

SILENCE_FLUSH_SEC = 0.55
MIN_PCM_BYTES = 48000 * 2 * 2 // 2  # ~0.5s de PCM 48kHz stereo 16-bit
MIN_RMS_THRESHOLD = 350

def channel_command():
    async def predicate(ctx: commands.Context) -> bool:
        return ctx.channel.id == VOICE_CHANNEL_ID
    return commands.check(predicate)

@dataclass
class SpeakerBuffer:
    chunks: bytearray = field(default_factory=bytearray)
    last_packet_at: float = 0.0
    flush_task: Optional[asyncio.Task] = None


class LobinhoSink(voice_recv.AudioSink):
    def __init__(self, on_pcm: Callable[[Optional[discord.User], bytes], None]):
        super().__init__()
        self._on_pcm = on_pcm
        self._logged_first_frame = False
        self._logged_missing_source = False

    def wants_opus(self) -> bool:
        return False

    def write(self, user: Optional[discord.User], data: voice_recv.VoiceData) -> None:
        pcm = getattr(data, "pcm", None)
        if (
            not isinstance(pcm, bytes)
            or len(pcm) < PCM_FRAME_BYTES
            or len(pcm) % PCM_FRAME_BYTES
        ):
            logger.debug("Ignorando quadro PCM vazio ou desalinhado.")
            return
        if not self._logged_first_frame:
            logger.info(
                "voice-recv entregou PCM ao sink (source_id=%s, bytes=%d).",
                getattr(user, "id", None),
                len(pcm),
            )
            self._logged_first_frame = True
        if user is None and not self._logged_missing_source:
            logger.warning(
                "voice-recv decodificou PCM sem identificar o usuário; "
                "o segmento não será processado."
            )
            self._logged_missing_source = True
        self._on_pcm(user, pcm)

    def cleanup(self) -> None:
        pass


def _install_opus_packet_guard() -> None:
    marker = "_lobinho_voice_packet_guard_installed"
    if getattr(PacketDecoder, marker, False):
        return

    original_process_packet = PacketDecoder._process_packet

    def decrypt_dave_packet(decoder: PacketDecoder, packet: Any) -> bool:
        global _dave_packet_drop_count

        if not packet:
            return True

        is_silence = getattr(packet, "is_silence", None)
        if callable(is_silence) and is_silence():
            return True

        payload = getattr(packet, "decrypted_data", None)
        if payload is None:
            return True

        voice_client = decoder.sink.voice_client
        session = getattr(voice_client._connection, "dave_session", None)
        if session is None:
            return True

        user_id = voice_client._get_id_from_ssrc(decoder.ssrc)
        if user_id is None:
            reason = "sem usuário associado ao SSRC"
            decrypted = None
        else:
            try:
                decrypted = session.decrypt(
                    user_id,
                    MediaType.audio,
                    bytes(payload),
                )
                reason = "sessão DAVE ainda não descriptografou o frame"
            except Exception as error:
                decrypted = None
                reason = f"falha DAVE: {error}"

        if decrypted is None:
            _dave_packet_drop_count += 1
            if _dave_packet_drop_count == 1 or _dave_packet_drop_count % 100 == 0:
                logger.warning(
                    "Descartados %d frames DAVE (último motivo=%s, ssrc=%s, "
                    "sequência=%s).",
                    _dave_packet_drop_count,
                    reason,
                    decoder.ssrc,
                    packet.sequence,
                )
            else:
                logger.debug(
                    "Frame DAVE descartado (motivo=%s, ssrc=%s, sequência=%s).",
                    reason,
                    decoder.ssrc,
                    packet.sequence,
                )
            return False

        packet.decrypted_data = decrypted
        return True

    def process_packet(
        decoder: PacketDecoder, packet: Any
    ) -> Optional[VoiceData]:
        global _opus_packet_drop_count
        if not decrypt_dave_packet(decoder, packet):
            return None
        try:
            return original_process_packet(decoder, packet)
        except discord.opus.OpusError as error:
            if error.code not in OPUS_PACKET_DECODE_ERRORS:
                raise
            _opus_packet_drop_count += 1
            if _opus_packet_drop_count == 1 or _opus_packet_drop_count % 100 == 0:
                logger.warning(
                    "Descartados %d pacotes Opus rejeitados pelo decoder "
                    "(último código=%s, ssrc=%s, sequência=%s).",
                    _opus_packet_drop_count,
                    error.code,
                    decoder.ssrc,
                    packet.sequence,
                )
            else:
                logger.debug(
                    "Descartando pacote Opus rejeitado pelo decoder "
                    "(código=%s, ssrc=%s, sequência=%s).",
                    error.code,
                    decoder.ssrc,
                    packet.sequence,
                )
            return None

    setattr(PacketDecoder, "_process_packet", process_packet)
    setattr(PacketDecoder, marker, True)


class VoiceListenCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._buffers: dict[tuple[int, int], SpeakerBuffer] = {}
        self._turn_locks: dict[int, asyncio.Lock] = {}
        self._speaking_guilds: set[int] = set()
        self._histories: dict[int, list[dict[str, str]]] = {}

    async def cog_command_error(
        self,
        ctx: commands.Context,
        error: commands.CommandError,
    ) -> None:
        if await handle_cog_command_error(ctx, error, VOICE_CHANNEL_ID):
            return
        logger.error(
            "Erro no comando %s: %s",
            ctx.command,
            error,
            exc_info=(type(error), error, error.__traceback__),
        )

    def _get_voice_cog(self):
        return self.bot.get_cog("VoiceCog")

    def _lock_for(self, guild_id: int) -> asyncio.Lock:
        return self._turn_locks.setdefault(guild_id, asyncio.Lock())

    @staticmethod
    def _retrieve_flush_result(task: asyncio.Task) -> None:
        try:
            task.result()
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Falha ao processar segmento de voz.")

    def _clear_guild_buffers(self, guild_id: int) -> None:
        current_task = asyncio.current_task()
        keys = [k for k in self._buffers if k[0] == guild_id]
        for k in keys:
            buf = self._buffers.pop(k, None)
            if (
                buf
                and buf.flush_task
                and buf.flush_task is not current_task
                and not buf.flush_task.done()
            ):
                buf.flush_task.cancel()

    def begin_playback(self, guild_id: int) -> None:
        self._speaking_guilds.add(guild_id)
        self._clear_guild_buffers(guild_id)

    def end_playback(self, guild_id: int) -> None:
        self._clear_guild_buffers(guild_id)
        self._speaking_guilds.discard(guild_id)

    def _append_history(self, guild_id: int, user_text: str, assistant_text: str) -> None:
        if LLM_MAX_HISTORY_TURNS <= 0:
            return
        hist = self._histories.setdefault(guild_id, [])
        hist.append({"role": "user", "content": user_text})
        hist.append({"role": "assistant", "content": assistant_text})
        max_msgs = LLM_MAX_HISTORY_TURNS * 2
        if len(hist) > max_msgs:
            del hist[:-max_msgs]

    @commands.command(name="invite_ia")
    @channel_command()
    async def invite_ia_cmd(self, ctx: commands.Context):
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return
        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.reply("Entre em um canal de voz primeiro.")
            return

        voice_cog = self._get_voice_cog()
        if voice_cog is None:
            await ctx.reply("VoiceCog não está carregado.")
            return

        channel = ctx.author.voice.channel
        vc = ctx.guild.voice_client

        if vc is None:
            vc = await channel.connect(cls=voice_recv.VoiceRecvClient)
        elif not isinstance(vc, voice_recv.VoiceRecvClient):
            await vc.disconnect(force=True)
            vc = await channel.connect(cls=voice_recv.VoiceRecvClient)
        elif vc.channel != channel:
            await vc.move_to(channel)

        if hasattr(voice_cog, "reset_idle_timer"):
            voice_cog.reset_idle_timer(ctx.guild.id)

        self._attach_listener(ctx.guild, vc)
        await ctx.reply(
            f"Entrei em **{channel.name}**. Diga **\"Lobinho, ...\"** para falar."
        )

    def _attach_listener(self, guild: discord.Guild, vc: voice_recv.VoiceRecvClient) -> None:
        guild_id = guild.id

        def on_pcm(user: Optional[discord.User], pcm: bytes) -> None:
            try:
                self.bot.loop.call_soon_threadsafe(
                    self._accept_pcm, guild_id, user, pcm
                )
            except RuntimeError:
                logger.debug("Ignorando PCM após o encerramento do event loop.")

        sink = LobinhoSink(on_pcm)
        if vc.is_listening():
            vc.stop_listening()
        vc.listen(sink)
        logger.info(
            "Listener de voz conectado (servidor=%s, canal=%s).",
            guild_id,
            getattr(vc.channel, "id", None),
        )

    def _accept_pcm(
        self, guild_id: int, user: Optional[discord.User], pcm: bytes
    ) -> None:
        if guild_id in self._speaking_guilds or user is None or user.bot:
            return

        lock = self._lock_for(guild_id)
        if lock.locked():
            return

        key = (guild_id, user.id)
        buf = self._buffers.setdefault(key, SpeakerBuffer())
        buf.chunks.extend(pcm)
        buf.last_packet_at = time.monotonic()

        if buf.flush_task is None or buf.flush_task.done():
            flush_task = self.bot.loop.create_task(
                self._flush_after_silence(guild_id, user.id, buf)
            )
            flush_task.add_done_callback(self._retrieve_flush_result)
            buf.flush_task = flush_task

    async def _flush_after_silence(
        self, guild_id: int, user_id: int, buf: SpeakerBuffer
    ) -> None:
        try:
            while True:
                silence_remaining = SILENCE_FLUSH_SEC - (
                    time.monotonic() - buf.last_packet_at
                )
                if silence_remaining <= 0:
                    break
                await asyncio.sleep(silence_remaining)
        except asyncio.CancelledError:
            return
        if buf.flush_task is asyncio.current_task():
            buf.flush_task = None

        pcm = bytes(buf.chunks)
        buf.chunks.clear()

        if guild_id in self._speaking_guilds:
            logger.debug("Segmento descartado durante a reprodução do bot.")
            return
        if len(pcm) < MIN_PCM_BYTES:
            logger.info(
                "Segmento de voz curto demais (%d bytes; mínimo=%d).",
                len(pcm),
                MIN_PCM_BYTES,
            )
            return
        rms = pcm_rms(pcm)
        if rms < MIN_RMS_THRESHOLD:
            logger.info(
                "Segmento de voz abaixo do limiar de áudio (rms=%d; mínimo=%d).",
                rms,
                MIN_RMS_THRESHOLD,
            )
            return
        lock = self._lock_for(guild_id)
        if lock.locked():
            logger.debug("Segmento descartado enquanto outro turno está ativo.")
            return

        logger.info(
            "Segmento de voz enviado para STT (%d bytes, rms=%d).",
            len(pcm),
            rms,
        )
        async with lock:
            transcription_started = time.perf_counter()
            transcript = await transcribe_pcm(pcm)
            logger.info(
                "STT concluído em %.0f ms (caracteres=%d).",
                (time.perf_counter() - transcription_started) * 1000,
                len(transcript),
            )
            if not transcript:
                logger.info("STT não retornou uma transcrição utilizável.")
                return
            if not WAKE_RE.match(transcript):
                logger.info(
                    "STT não reconheceu a wake word (caracteres=%d).",
                    len(transcript),
                )
                return

            pergunta = WAKE_RE.sub("", transcript, count=1).strip()
            if not pergunta:
                logger.info("Wake word reconhecida, mas sem pergunta após o prefixo.")
                return
            logger.info(
                "Wake word reconhecida; iniciando resposta de voz (caracteres=%d).",
                len(pergunta),
            )

            voice_cog = self._get_voice_cog()
            guild = self.bot.get_guild(guild_id)
            if voice_cog is None or guild is None:
                logger.warning(
                    "Não é possível responder: VoiceCog ou servidor indisponível "
                    "(servidor=%s).",
                    guild_id,
                )
                return

            if hasattr(voice_cog, "cancel_idle_timer"):
                voice_cog.cancel_idle_timer(guild_id)

            history = self._histories.get(guild_id, [])
            generation_started = time.perf_counter()
            reply_parts: list[str] = []

            async def _reply_chunks():
                async for part in stream_voice_reply(
                    pergunta,
                    history=history,
                    max_tokens=256,
                ):
                    if not reply_parts:
                        logger.info(
                            "Primeiro trecho da IA recebido em %.0f ms.",
                            (time.perf_counter() - generation_started) * 1000,
                        )
                    reply_parts.append(part)
                    yield part
                logger.info(
                    "Geração da resposta concluída em %.0f ms (caracteres=%d).",
                    (time.perf_counter() - generation_started) * 1000,
                    sum(map(len, reply_parts)),
                )

            voice_client = guild.voice_client
            if voice_client is None or voice_client.channel is None:
                logger.warning(
                    "Não é possível responder por voz: o bot não está conectado "
                    "a um canal no servidor %s.",
                    guild_id,
                )
                return

            self._clear_guild_buffers(guild_id)
            try:
                played = await voice_cog.speak_stream(
                    guild,
                    _reply_chunks(),
                    channel_id=voice_client.channel.id,
                )
                reply = " ".join(reply_parts).strip()
                if not reply:
                    logger.warning("A geração de resposta de voz retornou texto vazio.")
                    return

                if reply not in (*FALLBACK_REPLIES, RATE_LIMIT_REPLY):
                    self._append_history(guild_id, pergunta, reply)

                if played:
                    logger.info("Resposta de voz reproduzida no canal atual.")
                else:
                    logger.error(
                        "VoiceCog.speak_stream não reproduziu a resposta no canal %s.",
                        voice_client.channel.id,
                    )
            finally:
                self._clear_guild_buffers(guild_id)
                if hasattr(voice_cog, "reset_idle_timer"):
                    voice_cog.reset_idle_timer(guild_id)


async def setup(bot: commands.Bot):
    _install_opus_packet_guard()
    await bot.add_cog(VoiceListenCog(bot))