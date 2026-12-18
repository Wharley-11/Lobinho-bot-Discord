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

# voice.py
GERAL_CALL_ID = 1583501033877807168
IDLE_TIMEOUT_SECONDS:float = 90 # segundos
TTS_BACKEND = os.getenv("TTS_BACKEND", "piper").strip().lower()
PIPER_MODEL_PATH = os.getenv(
    "PIPER_MODEL_PATH",
    os.path.join("models", "pt_BR-faber-medium.onnx"),
).strip()
PIPER_CONFIG_PATH = (
    os.getenv("PIPER_CONFIG_PATH", "").strip()
    or f"{PIPER_MODEL_PATH}.json"
)