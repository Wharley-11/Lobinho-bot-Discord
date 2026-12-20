import logging

import discord
from discord.ext import commands

from core.config import DISCORD_TOKEN, GUILD_ID

log = logging.getLogger("bot")

# Módulos (cogs) carregados na inicialização
EXTENSOES = [
    "cogs.servidor",
    "cogs.welcome",
    "cogs.voice",
    "cogs.voice_chat",
    "cogs.voice_listen",
    "cogs.curios_pokemon",
    "cogs.truco",
    "cogs.seed_finder",
    "cogs.minecraft",
]


class ServerBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        for extensao in EXTENSOES:
            await self.load_extension(extensao)
            log.info("Extensão carregada: %s", extensao)
        await self._sincronizar_comandos()

    async def _sincronizar_comandos(self) -> None:
        """Registra os comandos de barra (/) no Discord.

        Com GUILD_ID definido no .env, a sincronização vale só para esse
        servidor e aparece na hora. Sem ele, é global e pode demorar.
        """
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            comandos = await self.tree.sync(guild=guild)
            log.info("%d comandos sincronizados no servidor %s", len(comandos), GUILD_ID)
        else:
            comandos = await self.tree.sync()
            log.info("%d comandos sincronizados globalmente", len(comandos))

    async def on_ready(self) -> None:
        log.info("Conectado como %s (id: %s)", self.user, self.user.id)


def main() -> None:
    if not DISCORD_TOKEN:
        raise RuntimeError("Defina DISCORD_TOKEN no arquivo .env")
    ServerBot().run(DISCORD_TOKEN)


if __name__ == "__main__":
    main()