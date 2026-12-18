import asyncio
from pathlib import Path
from typing import Optional

import discord
from discord.ext import commands

from core.config import GERAL_CALL_ID, IDLE_TIMEOUT_SECONDS
from services.tts import synthesize_to_temp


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

        channel = await self._resolve_voice_channel(guild, channel_id)
        if channel is None:
            return False

        async with self._get_guild_lock(guild.id):
            self._cancel_idle_timer(guild.id)
            vc = await self._ensure_connected(guild, channel)
            audio_path: Optional[Path] = None
            try:
                audio_path = await asyncio.to_thread(
                    synthesize_to_temp,
                    clean_text,
                    lang,
                )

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
                return True
            finally:
                try:
                    if audio_path is not None:
                        try:
                            audio_path.unlink()
                        except FileNotFoundError:
                            pass
                finally:
                    self._schedule_idle_disconnect(guild)

    async def leave(self, guild: discord.Guild) -> None:
        self._cancel_idle_timer(guild.id)
        vc = guild.voice_client
        if isinstance(vc, discord.VoiceClient) and vc.is_connected():
            await vc.disconnect()

    @commands.command(name="falar")
    async def falar_cmd(self, ctx: commands.Context, *, frase: str):
        if ctx.guild is None:
            return
        ok = await self.speak(ctx.guild, frase)
        if not ok:
            await ctx.reply("Canal de voz geral não encontrado.")

    @commands.command(name="saircall")
    async def sair_call_cmd(self, ctx: commands.Context):
        if ctx.guild is None:
            return
        await self.leave(ctx.guild)
        await ctx.reply("Saí da call.")


async def setup(bot: commands.Bot):
    cfg = getattr(bot, "config", None)
    geral_call_id = getattr(cfg, "general_voice_channel_id", GERAL_CALL_ID)
    await bot.add_cog(VoiceCog(bot, geral_call_id=geral_call_id))