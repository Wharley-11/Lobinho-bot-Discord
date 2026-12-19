from __future__ import annotations

import asyncio
import discord
from discord.ext import commands

from core.config import REACT_EMOJIS_WELCOME, WELCOME_CHANNEL_ID


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._verify_lock = asyncio.Lock()

    async def _send_welcome_message(
        self, canal: discord.TextChannel, member: discord.Member
    ) -> None:
        msg = await canal.send(
            f"AaAuuU! A alcateia cresceu, **{member.guild.name}** {member.mention}!"
        )

        emoji_for_name = {emoji.name: emoji for emoji in member.guild.emojis}

        for react in REACT_EMOJIS_WELCOME:
            alvo = emoji_for_name.get(react, react)
            try:
                await msg.add_reaction(alvo)
            except discord.HTTPException:
                break

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        canal = member.guild.get_channel(WELCOME_CHANNEL_ID)
        if not isinstance(canal, discord.TextChannel):
            return

        await self._send_welcome_message(canal, member)

    async def _collect_welcomed_member_ids(
        self, canal: discord.TextChannel, bot_user_id: int
    ) -> set[int]:
        welcomed_ids: set[int] = set()

        async for message in canal.history(limit=None):
            if message.author.id != bot_user_id:
                continue

            for mentioned in message.mentions:
                welcomed_ids.add(mentioned.id)

            # Fallback caso alguma mensagem antiga tenha usado ID puro no texto
            raw_content = message.content
            for token in raw_content.split():
                cleaned = token.strip("<@!>")
                if cleaned.isdigit():
                    welcomed_ids.add(int(cleaned))

        return welcomed_ids

    @commands.command(name="verify_newmembers")
    @commands.guild_only()
    @commands.has_permissions(administrator=True)
    @commands.cooldown(1, 30, commands.BucketType.guild)
    async def verify_newmembers(self, ctx: commands.Context):
        assert ctx.guild is not None and self.bot.user is not None

        canal = ctx.guild.get_channel(WELCOME_CHANNEL_ID)
        if not isinstance(canal, discord.TextChannel):
            await ctx.reply(
                "Canal de boas-vindas inválido ou não configurado.",
                mention_author=False,
            )
            return

        if self._verify_lock.locked():
            await ctx.reply(
                "Já existe uma verificação de membros em andamento.",
                mention_author=False,
            )
            return

        async with self._verify_lock:
            status_msg = await ctx.reply(
                "Verificando histórico de boas-vindas e membros do servidor...",
                mention_author=False,
            )

            try:
                welcomed_ids = await self._collect_welcomed_member_ids(
                    canal, self.bot.user.id
                )
            except discord.Forbidden:
                await status_msg.edit(
                    content="Sem permissão para ler o histórico do canal de boas-vindas."
                )
                return

            missing_members = [
                member
                for member in ctx.guild.members
                if not member.bot and member.id not in welcomed_ids
            ]

            if not missing_members:
                await status_msg.edit(
                    content="Todos os membros humanos já receberam boas-vindas."
                )
                return

            sent_count = 0
            failed_mentions: list[str] = []

            for member in missing_members:
                try:
                    await self._send_welcome_message(canal, member)
                    sent_count += 1
                    await asyncio.sleep(0.5)
                except discord.HTTPException:
                    failed_mentions.append(member.mention)

            resumo = (
                f"Verificação concluída: {sent_count} mensagem(ns) de boas-vindas "
                f"enviada(s) em {canal.mention}."
            )
            if failed_mentions:
                resumo += f" Falha ao enviar para: {', '.join(failed_mentions[:10])}."

            await status_msg.edit(content=resumo)


async def setup(bot: commands.Bot):
    await bot.add_cog(Welcome(bot))