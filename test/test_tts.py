import sys
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import services.tts as tts


@pytest.fixture(autouse=True)
def reset_piper_cache(monkeypatch):
    monkeypatch.setattr(tts, "_PIPER_VOICE", None)
    monkeypatch.setattr(tts, "_PIPER_CACHE_KEY", None)


def test_piper_synthesizes_wav_without_network(monkeypatch):
    spoken_text = []

    class FakeVoice:
        def synthesize_wav(self, text, wav_file):
            spoken_text.append(text)
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(22050)
            wav_file.writeframes(b"\x00\x00" * 20)

    monkeypatch.setattr(tts, "TTS_BACKEND", "piper")
    monkeypatch.setattr(tts, "_get_piper_voice", lambda: FakeVoice())

    audio_path = tts.synthesize_to_temp("  Olá mundo  ")
    try:
        assert audio_path.suffix == ".wav"
        with wave.open(str(audio_path), "rb") as wav_file:
            assert wav_file.getnchannels() == 1
            assert wav_file.getframerate() == 22050
            assert wav_file.getnframes() == 20
        assert spoken_text == ["Olá mundo"]
    finally:
        audio_path.unlink()


def test_piper_voice_is_loaded_once_and_cached_by_paths(tmp_path: Path, monkeypatch):
    model_path = tmp_path / "voice.onnx"
    config_path = tmp_path / "voice.onnx.json"
    model_path.write_bytes(b"model")
    config_path.write_text("{}", encoding="utf-8")
    voice = object()
    load = Mock(return_value=voice)
    fake_piper = SimpleNamespace(PiperVoice=SimpleNamespace(load=load))

    monkeypatch.setattr(tts, "PIPER_MODEL_PATH", str(model_path))
    monkeypatch.setattr(tts, "PIPER_CONFIG_PATH", str(config_path))
    monkeypatch.setitem(sys.modules, "piper_tts", fake_piper)

    assert tts._get_piper_voice() is voice
    assert tts._get_piper_voice() is voice
    load.assert_called_once_with(
        str(model_path.resolve()),
        config_path=str(config_path.resolve()),
    )


def test_piper_warm_up_loads_the_cached_model(monkeypatch):
    get_voice = Mock(return_value=object())
    monkeypatch.setattr(tts, "TTS_BACKEND", "piper")
    monkeypatch.setattr(tts, "_get_piper_voice", get_voice)

    tts.warm_up()

    get_voice.assert_called_once_with()


def test_missing_piper_model_has_clear_error(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(tts, "PIPER_MODEL_PATH", str(tmp_path / "missing.onnx"))
    monkeypatch.setattr(
        tts,
        "PIPER_CONFIG_PATH",
        str(tmp_path / "missing.onnx.json"),
    )

    with pytest.raises(FileNotFoundError, match="Modelo Piper não encontrado"):
        tts._get_piper_voice()


def test_corrupt_piper_model_has_clear_error(tmp_path: Path, monkeypatch):
    model_path = tmp_path / "voice.onnx"
    config_path = tmp_path / "voice.onnx.json"
    model_path.write_bytes(b"invalid model")
    config_path.write_text("{}", encoding="utf-8")
    fake_piper = SimpleNamespace(
        PiperVoice=SimpleNamespace(
            load=Mock(side_effect=ValueError("Invalid ONNX model"))
        )
    )
    monkeypatch.setattr(tts, "PIPER_MODEL_PATH", str(model_path))
    monkeypatch.setattr(tts, "PIPER_CONFIG_PATH", str(config_path))
    monkeypatch.setitem(sys.modules, "piper_tts", fake_piper)

    with pytest.raises(RuntimeError, match="Piper"):
        tts._get_piper_voice()


def test_gtts_backend_is_explicit_offline_fallback(monkeypatch):
    class FakeGTTS:
        def __init__(self, text, lang):
            self.text = text
            self.lang = lang

        def save(self, output_path):
            Path(output_path).write_bytes(b"fake mp3")

    monkeypatch.setattr(tts, "TTS_BACKEND", "gtts")
    monkeypatch.setitem(sys.modules, "gtts", SimpleNamespace(gTTS=FakeGTTS))

    audio_path = tts.synthesize_to_temp("  Olá  ", lang="pt-br")
    try:
        assert audio_path.suffix == ".mp3"
        assert audio_path.read_bytes() == b"fake mp3"
    finally:
        audio_path.unlink()
