import os

from dotenv import load_dotenv

load_dotenv()

# .env
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")

# welcome.py
WELCOME_CHANNEL_ID = 1583533648815194192
REACT_EMOJIS_WELCOME = (
    "cafune",
    "Ai_papai",
    "🐺",
    "💙"
)