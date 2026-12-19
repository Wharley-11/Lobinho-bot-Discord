import asyncio
import logging
import time
from collections.abc import AsyncIterable
from pathlib import Path
from typing import Optional

import discord
from discord.ext import commands

from core.config import GERAL_CALL_ID, IDLE_TIMEOUT_SECONDS, TTS_BACKEND, VOICE_CHANNEL_ID
from services.cog_command_error import cog_command_error as handle_cog_command_error
from services.tts import synthesize_to_temp, warm_up

logger = logging.getLogger(__name__)
_STREAM_END = object()


def channel_command():
    async def predicate(ctx: commands.Context) -> bool:
        return ctx.channel.id == VOICE_CHANNEL_ID
    return commands.check(predicate)

def _remove_temp_audio(audio_path: Path) -> None:
    try:
        audio_path.unlink()
    except FileNotFoundError:
        pass


class VoiceCog(commands.Cog):
    def __init__(self, bot: commands.Bot, geral_call_id: int = GERAL_CALL_ID):
        self.bot = bot
        self.geral_call_id = geral_call_id
        self._locks: dict[int, asyncio.Lock] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._idle_tasks: dict[int, asyncio.Task] = {}

    def _cancel_idle_timer(self, guild_id: int) -> None:
        task = self._idle_tasks.pop(guild_id, None)
        if task is not None and not task.done():
            task.cancel()

    def _schedule_idle_disconnect(
        self, guild: discord.Guild, timeout: float = IDLE_TIMEOUT_SECONDS
        ) -> None:
        self._cancel_idle_timer(guild.id)

        async def _wait_and_leave() -> None:
            try:
                await asyncio.sleep(timeout)
                vc = guild.voice_client
                if isinstance(vc, discord.VoiceClient) and vc.is_connected():
                    if not vc.is_playing() and not vc.is_paused():
                        await self.leave(guild)
            except asyncio.CancelledError:
                pass
            finally:
                self._idle_tasks.pop(guild.id, None)

        self._idle_tasks[guild.id] = self.bot.loop.create_task(_wait_and_leave())

    def _get_guild_lock(self, guild_id: int) -> asyncio.Lock:
        lock = self._locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[guild_id] = lock
        return lock

    async def _resolve_voice_channel(
        self, guild: discord.Guild, channel_id: Optional[int] = None
    ) -> Optional[discord.VoiceChannel]:
        target_id = channel_id or self.geral_call_id
        channel = guild.get_channel(target_id)
        if isinstance(channel, discord.VoiceChannel):
            return channel
        return None

    async def _ensure_connected(
        self, guild: discord.Guild, channel: discord.VoiceChannel
    ) -> discord.VoiceClient:
        vc = guild.voice_client
        if isinstance(vc, discord.VoiceClient):
            if vc.channel != channel:
                await vc.move_to(channel)
            return vc
        return await channel.connect()

    async def speak(
        self,
        guild: discord.Guild,
        text: str,
        *,
        channel_id: Optional[int] = None,
        lang: str = "pt",
        ffmpeg_executable: str = "ffmpeg",
    ) -> bool:
        """Entra na call alvo e reproduz `text` em áudio. Retorna False se o canal não existir."""
        clean_text = text.strip()
        if not clean_text:
            return False

        async def text_chunks():
            yield clean_text

        return await self.speak_stream(
            guild,
            text_chunks(),
            channel_id=channel_id,
            lang=lang,
            ffmpeg_executable=ffmpeg_executable,
        )

    async def speak_stream(
        self,
        guild: discord.Guild,
        text_chunks: AsyncIterable[str],
        *,
        channel_id: Optional[int] = None,
        lang: str = "pt",
        ffmpeg_executable: str = "ffmpeg",
    ) -> bool:
        """Sintetiza e reproduz frases em sequência enquanto o texto ainda é gerado."""
        channel = await self._resolve_voice_channel(guild, channel_id)
        if channel is None:
            return False

        async with self._get_guild_lock(guild.id):
            self._cancel_idle_timer(guild.id)
            vc = await self._ensure_connected(guild, channel)
            get_cog = getattr(self.bot, "get_cog", None)
            listen_cog = get_cog("VoiceListenCog") if callable(get_cog) else None
            begin_playback = getattr(listen_cog, "begin_playback", None)
            end_playback = getattr(listen_cog, "end_playback", None)
            playback_started = False
            audio_queue: asyncio.Queue[object] = asyncio.Queue(maxsize=1)
            producer_task: Optional[asyncio.Task[None]] = None

            async def _synthesize_chunk(text: str) -> Path:
                synthesis_task = self.bot.loop.create_task(
                    asyncio.to_thread(synthesize_to_temp, text, lang)
                )
                try:
                    return await asyncio.shield(synthesis_task)
                except asyncio.CancelledError:
                    try:
                        generated_path = await synthesis_task
                    except Exception as exc:
                        logger.warning(
                            "Síntese Piper falhou durante o cancelamento: %s",
                            exc,
                        )
                    else:
                        _remove_temp_audio(generated_path)
                    raise

            async def _prepare_audio_chunks() -> None:
                try:
                    async for text_chunk in text_chunks:
                        if not isinstance(text_chunk, str):
                            raise TypeError(
                                "Cada trecho de fala precisa ser uma string; "
                                f"recebido {type(text_chunk).__name__}."
                            )
                        clean_chunk = text_chunk.strip()
                        if not clean_chunk:
                            continue

                        synthesis_started = time.perf_counter()
                        audio_path = await _synthesize_chunk(clean_chunk)
                        queued = False
                        try:
                            audio_size = audio_path.stat().st_size
                            await audio_queue.put(audio_path)
                            queued = True
                        finally:
                            if not queued:
                                _remove_temp_audio(audio_path)
                        logger.info(
                            "Trecho TTS sintetizado em %.0f ms (%d bytes).",
                            (time.perf_counter() - synthesis_started) * 1000,
                            audio_size,
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await audio_queue.put(exc)
                else:
                    await audio_queue.put(_STREAM_END)

            try:
                producer_task = self.bot.loop.create_task(_prepare_audio_chunks())
                played_any = False
                while True:
                    item = await audio_queue.get()
                    if item is _STREAM_END:
                        break
                    if isinstance(item, Exception):
                        raise item
                    if not isinstance(item, Path):
                        raise TypeError("O produtor TTS retornou um item inválido.")

                    audio_path = item
                    try:
                        if not playback_started and callable(begin_playback):
                            begin_playback(guild.id)
                            playback_started = True

                        done = asyncio.Event()
                        playback_error: list[BaseException] = []

                        def _after_play(err: Optional[BaseException]) -> None:
                            if err is not None:
                                playback_error.append(err)
                            self.bot.loop.call_soon_threadsafe(done.set)

                        source = discord.FFmpegOpusAudio(
                            str(audio_path),
                            executable=ffmpeg_executable,
                        )
                        vc.play(source, after=_after_play)
                        await done.wait()

                        if playback_error:
                            raise playback_error[0]
                        played_any = True
                    finally:
                        _remove_temp_audio(audio_path)
                return played_any
            finally:
                try:
                    if producer_task is not None and not producer_task.done():
                        producer_task.cancel()
                    if producer_task is not None:
                        try:
                            await producer_task
                        except asyncio.CancelledError:
                            pass
                    while not audio_queue.empty():
                        item = audio_queue.get_nowait()
                        if isinstance(item, Path):
                            _remove_temp_audio(item)
                finally:
                    try:
                        if playback_started and callable(end_playback):
                            end_playback(guild.id)
                    finally:
                        self._schedule_idle_disconnect(guild)

    async def leave(self, guild: discord.Guild) -> None:
        self._cancel_idle_timer(guild.id)
        vc = guild.voice_client
        if isinstance(vc, discord.VoiceClient) and vc.is_connected():
            await vc.disconnect()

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

    @commands.command(name="falar")
    @channel_command()
    async def falar_cmd(self, ctx: commands.Context, *, frase: str):
        if ctx.guild is None:
            return
        ok = await self.speak(ctx.guild, frase)
        if not ok:
            await ctx.reply("Canal de voz geral não encontrado.")

    @commands.command(name="saircall")
    @channel_command()
    async def sair_call_cmd(self, ctx: commands.Context):
        if ctx.guild is None:
            return
        await self.leave(ctx.guild)
        await ctx.reply("Saí da call.")


async def setup(bot: commands.Bot):
    cfg = getattr(bot, "config", None)
    geral_call_id = getattr(cfg, "general_voice_channel_id", GERAL_CALL_ID)
    await bot.add_cog(VoiceCog(bot, geral_call_id=geral_call_id))
    if TTS_BACKEND.strip().lower() == "piper":
        bot.loop.create_task(_warm_piper())


async def _warm_piper() -> None:
    try:
        await asyncio.to_thread(warm_up)
    except (FileNotFoundError, RuntimeError) as exc:
        logger.warning("Piper não foi pré-carregado; será carregado ao falar: %s", exc)