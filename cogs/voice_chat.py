from __future__ import annotations

import logging
from typing import Optional

import discord
from discord.ext import commands

from core.config import LLM_MAX_HISTORY_TURNS, VOICE_CHANNEL_ID
from services.cog_command_error import cog_command_error as handle_cog_command_error
from services.llm import generate_voice_reply

logger = logging.getLogger(__name__)

def channel_command():
    async def predicate(ctx: commands.Context) -> bool:
        return ctx.channel.id == VOICE_CHANNEL_ID
    return commands.check(predicate)

class VoiceChatCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._histories: dict[int, list[dict[str, str]]] = {}

    def _get_voice_cog(self):
        return self.bot.get_cog("VoiceCog")

    def _append_history(self, guild_id: int, user_text: str, assistant_text: str) -> None:
        if LLM_MAX_HISTORY_TURNS <= 0:
            return
        history = self._histories.setdefault(guild_id, [])
        history.append({"role": "user", "content": user_text})
        history.append({"role": "assistant", "content": assistant_text})
        max_messages = LLM_MAX_HISTORY_TURNS * 2
        if len(history) > max_messages:
            del history[:-max_messages]

    @commands.command(name="ia")
    @commands.cooldown(1, 4.0, commands.BucketType.user)
    @channel_command()
    async def ia_cmd(self, ctx: commands.Context, *, pergunta: str):
        if ctx.guild is None:
            return

        voice_cog = self._get_voice_cog()
        if voice_cog is None:
            await ctx.reply("VoiceCog não está carregado.")
            return

        history = self._histories.get(ctx.guild.id, [])
        reply = await generate_voice_reply(pergunta, history=history)
        if not reply:
            return

        # Guarda histórico só se não for resposta vazia
        self._append_history(ctx.guild.id, pergunta, reply)

        channel_id: Optional[int] = None
        if isinstance(ctx.author, discord.Member) and ctx.author.voice and ctx.author.voice.channel:
            channel_id = ctx.author.voice.channel.id

        ok = await voice_cog.speak(ctx.guild, reply, channel_id=channel_id)
        if not ok:
            await ctx.reply("Canal de voz não encontrado.")

    async def cog_command_error(
        self,
        ctx: commands.Context,
        error: commands.CommandError,
    ) -> None:
        if await handle_cog_command_error(ctx, error, VOICE_CHANNEL_ID):
            return
        if isinstance(error, commands.CommandOnCooldown):
            await ctx.reply(f"Calma aí, espera {error.retry_after:.1f}s pra perguntar de novo.")
            return
        logger.error(
            "Erro no comando %s: %s",
            ctx.command,
            error,
            exc_info=(type(error), error, error.__traceback__),
        )

    @commands.command(name="limparia")
    @channel_command()
    async def limpar_ia_cmd(self, ctx: commands.Context):
        if ctx.guild is None:
            return
        self._histories.pop(ctx.guild.id, None)
        await ctx.reply("Memória da conversa limpa.")


async def setup(bot: commands.Bot):
    await bot.add_cog(VoiceChatCog(bot))