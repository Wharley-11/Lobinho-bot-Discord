import logging
import os

import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("bot")

# Módulos (cogs) carregados na inicialização
EXTENSOES = [
    "cogs.servidor",
]


class ServerBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True  # necessário apenas para os comandos com "!"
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
        guild_id = os.getenv("GUILD_ID")
        if guild_id:
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            comandos = await self.tree.sync(guild=guild)
            log.info("%d comandos sincronizados no servidor %s", len(comandos), guild_id)
        else:
            comandos = await self.tree.sync()
            log.info("%d comandos sincronizados globalmente", len(comandos))

    async def on_ready(self) -> None:
        log.info("Conectado como %s (id: %s)", self.user, self.user.id)


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("Defina DISCORD_TOKEN no arquivo .env")
    ServerBot().run(token)


if __name__ == "__main__":
    main()