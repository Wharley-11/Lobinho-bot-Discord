import importlib
import tempfile
import threading
import wave
from pathlib import Path
from typing import Optional, Protocol

from core.config import PIPER_CONFIG_PATH, PIPER_MODEL_PATH, TTS_BACKEND


class _PiperSynthesizer(Protocol):
    def synthesize_wav(self, text: str, wav_file: wave.Wave_write) -> None: ...


_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PIPER_VOICE: Optional[_PiperSynthesizer] = None
_PIPER_CACHE_KEY: Optional[tuple[Path, Path]] = None
_PIPER_LOAD_LOCK = threading.Lock()
_PIPER_SYNTHESIS_LOCK = threading.Lock()


def _resolve_configured_path(configured_path: str) -> Path:
    path = Path(configured_path).expanduser()
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    return path.resolve()


def _get_piper_voice() -> _PiperSynthesizer:
    global _PIPER_VOICE, _PIPER_CACHE_KEY

    model_path = _resolve_configured_path(PIPER_MODEL_PATH)
    config_path = _resolve_configured_path(PIPER_CONFIG_PATH)
    if not model_path.is_file():
        raise FileNotFoundError(
            f"Modelo Piper não encontrado: {model_path}. "
            "Configure PIPER_MODEL_PATH no .env."
        )
    if not config_path.is_file():
        raise FileNotFoundError(
            f"Configuração Piper não encontrada: {config_path}. "
            "Configure PIPER_CONFIG_PATH ou coloque o .onnx.json ao lado do modelo."
        )

    cache_key = (model_path, config_path)
    with _PIPER_LOAD_LOCK:
        if _PIPER_VOICE is not None and _PIPER_CACHE_KEY == cache_key:
            return _PIPER_VOICE

        try:
            piper_module = importlib.import_module("piper_tts")
            piper_voice_class = piper_module.PiperVoice
        except (ImportError, AttributeError) as exc:
            raise RuntimeError(
                "Backend Piper selecionado, mas piper-tts não está instalado. "
                "Instale as dependências do projeto."
            ) from exc

        try:
            voice = piper_voice_class.load(
                str(model_path),
                config_path=str(config_path),
            )
        except Exception as exc:
            raise RuntimeError(
                f"Não foi possível carregar o modelo/configuração Piper "
                f"({model_path}, {config_path}). Verifique se os arquivos "
                f"correspondem e não estão corrompidos: {exc}"
            ) from exc

        _PIPER_VOICE = voice
        _PIPER_CACHE_KEY = cache_key
        return voice


def _create_temp_path(suffix: str) -> Path:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp_file:
        return Path(temp_file.name)


def _remove_temp_file(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _synthesize_with_piper(text: str) -> Path:
    voice = _get_piper_voice()
    output_path = _create_temp_path(".wav")
    try:
        with _PIPER_SYNTHESIS_LOCK:
            with wave.open(str(output_path), "wb") as wav_file:
                voice.synthesize_wav(text, wav_file)
        with wave.open(str(output_path), "rb") as wav_file:
            if wav_file.getnframes() == 0:
                raise RuntimeError("Piper gerou um WAV sem quadros de áudio.")
    except Exception as exc:
        _remove_temp_file(output_path)
        raise RuntimeError(f"Falha ao sintetizar o áudio com Piper: {exc}") from exc
    return output_path


def _synthesize_with_gtts(text: str, lang: str) -> Path:
    try:
        from gtts import gTTS
    except ImportError as exc:
        raise RuntimeError(
            "Backend gTTS selecionado, mas gTTS não está instalado."
        ) from exc

    output_path = _create_temp_path(".mp3")
    try:
        gTTS(text=text, lang=lang).save(str(output_path))
        if output_path.stat().st_size == 0:
            raise RuntimeError("gTTS gerou um MP3 vazio.")
    except Exception:
        _remove_temp_file(output_path)
        raise
    return output_path


def synthesize_to_temp(text: str, lang: str = "pt") -> Path:
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Texto vazio para TTS.")

    backend = TTS_BACKEND.strip().lower()
    if backend == "piper":
        return _synthesize_with_piper(clean_text)
    if backend == "gtts":
        return _synthesize_with_gtts(clean_text, lang)
    raise ValueError(
        f"TTS_BACKEND inválido: {backend!r}. Use 'piper' ou 'gtts'."
    )


def warm_up() -> None:
    if TTS_BACKEND.strip().lower() == "piper":
        _get_piper_voice()
