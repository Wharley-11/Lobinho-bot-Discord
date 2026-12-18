import asyncio
import logging
from typing import Awaitable, Callable, Optional

import discord
from discord import app_commands
from discord.ext import commands

from services import server_actions
from services.server_actions import (
    MinecraftAutomationError,
    MinecraftInviteError,
    MinecraftLaunchError,
    MinecraftScreenTimeout,
)
from views.painel import PainelView, criar_embed_painel

log = logging.getLogger("bot.servidor")

MSG_OCUPADO = "Já existe uma operação em andamento."
MSG_SEM_PERMISSAO = "Você não tem permissão para usar este comando."


class Servidor(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Impede que start/invite/dell rodem ao mesmo tempo
        self._lock = asyncio.Lock()

    async def cog_load(self) -> None:
        # Mantém os botões do painel funcionando mesmo após reiniciar o bot
        self.bot.add_view(PainelView(self))

    # Operações: usadas pelos comandos e pelos botões do painel.
    # Todas devolvem o texto que deve ser enviado ao usuário.

    async def _executar(self, acao: Callable[[], Awaitable[str]]) -> str:
        """Executa a ação e traduz os erros conhecidos em mensagens."""
        try:
            return await acao()
        except MinecraftInviteError as exc:
            return f"Não foi possível enviar o convite: {exc}"
        except MinecraftScreenTimeout as exc:
            log.warning("Timeout na automação: %s", exc)
            return (
                "Uma tela do Minecraft não apareceu a tempo. "
                "Confira se o jogo está aberto e tente novamente."
            )
        except MinecraftLaunchError as exc:
            log.warning("Falha ao iniciar o Minecraft: %s", exc)
            return (
                "Não foi possível localizar o Minecraft aberto. "
                "Inicie o jogo e tente novamente."
            )
        except MinecraftAutomationError as exc:
            return f"Erro na automação do Minecraft: {exc}"
        except Exception:
            log.exception("Erro inesperado ao executar a ação")
            return "Ocorreu um erro. Veja os logs do bot."

    async def _executar_exclusivo(self, acao: Callable[[], Awaitable[str]]) -> str:
        if self._lock.locked():
            return MSG_OCUPADO
        async with self._lock:
            return await self._executar(acao)

    async def iniciar(self, nome: str) -> str:
        async def acao() -> str:
            if await server_actions.minecraft_is_running():
                return server_actions.MINECRAFT_ALREADY_RUNNING_MESSAGE
            return await server_actions.start_server(nome)

        return await self._executar_exclusivo(acao)

    async def _notificar_solicitante(
        self,
        mensagem: str,
        interaction: Optional[discord.Interaction],
        requester: Optional[discord.abc.User],
    ) -> None:
        if interaction is not None:
            await interaction.followup.send(mensagem, ephemeral=True)
            return
        if requester is None:
            raise MinecraftAutomationError(
                "Nao foi possivel identificar quem solicitou o convite."
            )
        try:
            await requester.send(mensagem)
        except discord.Forbidden as exc:
            raise MinecraftAutomationError(
                "Ative mensagens diretas do servidor para receber o andamento do convite."
            ) from exc

    async def convidar(
        self,
        nome: str,
        interaction: Optional[discord.Interaction] = None,
        requester: Optional[discord.abc.User] = None,
    ) -> str:
        async def aguardando() -> None:
            await self._notificar_solicitante(
                "Aguardando resposta do Mestre...",
                interaction,
                requester,
            )

        async def confirmado() -> None:
            await self._notificar_solicitante(
                f"Confirmação recebida, convidando {nome}...",
                interaction,
                requester,
            )

        return await self._executar_exclusivo(
            lambda: server_actions.invite_server(
                nome,
                on_waiting=aguardando,
                on_confirmed=confirmado,
            )
        )

    async def desligar(self) -> str:
        return await self._executar_exclusivo(server_actions.delete_server)

    async def status(self) -> str:
        return await self._executar(server_actions.status_server)

    # Comandos: funcionam com "/" (menu do Discord) e com "!"

    @commands.hybrid_command(
        name="start_server",
        description="Inicia o servidor e convida o jogador informado",
    )
    @app_commands.describe(nome="Nome de usuário do jogador que será convidado")
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def start_server(self, ctx: commands.Context, *, nome: str) -> None:
        async with ctx.typing():
            resultado = await self.iniciar(nome)
        await ctx.send(resultado)

    @commands.hybrid_command(
        name="invite_server",
        description="Convida um jogador pelo painel Social já aberto",
    )
    @app_commands.describe(nome="Nome de usuário do jogador que será convidado")
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def invite_server(self, ctx: commands.Context, *, nome: str) -> None:
        if ctx.interaction is not None:
            await ctx.interaction.response.defer(thinking=True, ephemeral=True)
            resultado = await self.convidar(nome, interaction=ctx.interaction)
            await ctx.interaction.followup.send(resultado, ephemeral=True)
            return

        resultado = await self.convidar(nome, requester=ctx.author)
        try:
            await ctx.author.send(resultado)
        except discord.Forbidden:
            log.warning(
                "Nao foi possivel enviar o resultado do convite por DM ao usuario %s",
                ctx.author.id,
            )

    @commands.hybrid_command(
        name="dell_server",
        description="Desliga o servidor",
    )
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    async def dell_server(self, ctx: commands.Context) -> None:
        async with ctx.typing():
            resultado = await self.desligar()
        await ctx.send(resultado)

    @commands.hybrid_command(
        name="status_server",
        description="Mostra o status do servidor",
    )
    async def status_server(self, ctx: commands.Context) -> None:
        async with ctx.typing():
            resultado = await self.status()
        await ctx.send(resultado)

    @commands.hybrid_command(
        name="painel",
        description="Abre o painel de controle do servidor",
    )
    async def painel(self, ctx: commands.Context) -> None:
        await ctx.send(embed=criar_embed_painel(), view=PainelView(self))

    # Tratamento de erro
    
    async def cog_command_error(self, ctx: commands.Context, error) -> None:
        if isinstance(error, commands.MissingPermissions):
            await ctx.send(MSG_SEM_PERMISSAO, ephemeral=True)
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"Uso correto: !{ctx.command.name} <nome>")
        else:
            raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Servidor(bot))