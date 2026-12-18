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
        intents.message_content = True  # ative também no Developer Portal
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        for extensao in EXTENSOES:
            await self.load_extension(extensao)
            log.info("Extensão carregada: %s", extensao)

    async def on_ready(self) -> None:
        log.info("Conectado como %s (id: %s)", self.user, self.user.id)


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("Defina DISCORD_TOKEN no arquivo .env")
    ServerBot().run(token)


if __name__ == "__main__":
    main()
