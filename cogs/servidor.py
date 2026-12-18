import asyncio
import logging
from typing import Awaitable, Callable

from discord.ext import commands

from services import server_actions
from services.server_actions import (
    MinecraftAutomationError,
    MinecraftInviteError,
    MinecraftLaunchError,
    MinecraftScreenTimeout,
)

log = logging.getLogger("bot.servidor")


class Servidor(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Impede que start/dell rodem ao mesmo tempo
        self._lock = asyncio.Lock()

    async def _executar(
        self,
        ctx: commands.Context,
        mensagem_inicial: str,
        acao: Callable[[], Awaitable[str]],
    ) -> None:
        """Avisa o início, executa a ação e responde com o resultado."""
        await ctx.send(mensagem_inicial)
        try:
            async with ctx.typing():
                resultado = await acao()
        except MinecraftInviteError as exc:
            await ctx.send(f"Não foi possível enviar o convite: {exc}")
            return
        except MinecraftScreenTimeout as exc:
            log.warning("Timeout na automação: %s", exc)
            await ctx.send(
                "Uma tela do Minecraft não apareceu a tempo. "
                "Confira se o jogo está aberto e tente novamente."
            )
            return
        except MinecraftLaunchError as exc:
            log.warning("Falha ao iniciar o Minecraft: %s", exc)
            await ctx.send(
                "Não foi possível localizar o Minecraft aberto. "
                "Inicie o jogo e tente novamente."
            )
            return
        except MinecraftAutomationError as exc:
            await ctx.send(f"Erro na automação do Minecraft: {exc}")
            return
        except Exception:
            log.exception("Erro ao executar %s", ctx.command)
            await ctx.send("Ocorreu um erro. Veja os logs do bot.")
            return
        await ctx.send(resultado)

    async def _executar_exclusivo(self, ctx, mensagem_inicial, acao) -> None:
        if self._lock.locked():
            await ctx.send("Já existe uma operação em andamento.")
            return
        async with self._lock:
            await self._executar(ctx, mensagem_inicial, acao)

    # comandos

    @commands.command(name="start_server")
    @commands.has_permissions(administrator=True)
    async def start_server(self, ctx: commands.Context, *, nome:str) -> None:
        """Inicia o servidor e convida o usuário."""
        if self._lock.locked():
            await ctx.send("Já existe uma operação em andamento.")
            return
        async with self._lock:
            if await server_actions.minecraft_is_running():
                await ctx.send(server_actions.MINECRAFT_ALREADY_RUNNING_MESSAGE)
                return
            await self._executar(
                ctx,
                f"Iniciando o servidor para {nome}...",
                lambda: server_actions.start_server(nome),
            )

    @commands.command(name="invite_server")
    @commands.has_permissions(administrator=True)
    async def invite_server(self, ctx: commands.Context, *, nome: str) -> None:
        """Convida um usuário pelo painel Social já aberto no Minecraft."""
        await self._executar_exclusivo(
            ctx,
            f"Enviando convite para {nome}...",
            lambda: server_actions.invite_server(nome),
        )

    @commands.command(name="dell_server")
    @commands.has_permissions(administrator=True)
    async def dell_server(self, ctx: commands.Context) -> None:
        """Remove o servidor."""
        await self._executar_exclusivo(
            ctx, "Desligando o servidor...", server_actions.delete_server
        )

    @commands.command(name="status_server")
    async def status_server(self, ctx: commands.Context) -> None:
        """Mostra o status do servidor."""
        await self._executar(
            ctx, "Consultando o status...", server_actions.status_server
        )

    # tratamento de erro

    async def cog_command_error(self, ctx: commands.Context, error) -> None:
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("Você não tem permissão para usar este comando.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"Uso correto: !{ctx.command.name} <nome>")
        else:
            raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Servidor(bot))
