"""Runner centralizado para testes do VoiceCog e smoke test do serviço TTS."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def run_voice_cog_tests(test_dir: Path) -> int:
    cmd = [sys.executable, "-m", "pytest", str(test_dir), "-v"]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    print(f"\n[1/2] Executando pytest: {' '.join(cmd)}")
    completed = subprocess.run(cmd, cwd=PROJECT_ROOT, env=env)
    return completed.returncode


def run_tts_check(text: str, lang: str, check_ffmpeg: bool) -> int:
    print("\n[2/2] Executando smoke test local do Piper")
    os.environ["TTS_BACKEND"] = "piper"
    try:
        from core.config import PIPER_CONFIG_PATH, PIPER_MODEL_PATH
        from services.tts import synthesize_to_temp
    except ImportError as exc:
        print(f"Falha ao importar services.tts: {exc}")
        return 1

    model_path = Path(PIPER_MODEL_PATH).expanduser()
    if not model_path.is_absolute():
        model_path = PROJECT_ROOT / model_path
    config_path = Path(PIPER_CONFIG_PATH).expanduser()
    if not config_path.is_absolute():
        config_path = PROJECT_ROOT / config_path

    if not model_path.is_file():
        print(
            f"Modelo Piper ausente ({model_path}); smoke test local ignorado. "
            "Os testes unitários usam uma voz simulada, sem rede."
        )
        return 0
    if not config_path.is_file():
        print(f"Configuração Piper não encontrada: {config_path}")
        return 1

    audio_path: Path | None = None
    try:
        audio_path = synthesize_to_temp(text, lang=lang)
        if not audio_path.exists() or audio_path.stat().st_size == 0:
            print("O Piper não gerou um WAV válido.")
            return 1
        with wave.open(str(audio_path), "rb") as wav_file:
            if wav_file.getnframes() == 0:
                print("O Piper gerou um WAV sem quadros de áudio.")
                return 1
        print(
            f"WAV Piper gerado: {audio_path} "
            f"({audio_path.stat().st_size} bytes)"
        )

        if check_ffmpeg:
            ffmpeg_bin = shutil.which("ffmpeg")
            if not ffmpeg_bin:
                print("ffmpeg não encontrado no PATH.")
                return 1
            check = subprocess.run(
                [ffmpeg_bin, "-v", "error", "-i", str(audio_path), "-f", "null", "-"],
                cwd=PROJECT_ROOT,
            )
            if check.returncode != 0:
                print("ffmpeg falhou ao validar o WAV do Piper.")
                return check.returncode
            print("Validação do WAV com ffmpeg: OK")

        return 0
    except (OSError, RuntimeError, ValueError, wave.Error) as exc:
        print(f"Erro no smoke test do Piper: {exc}")
        return 1
    finally:
        if audio_path and audio_path.exists():
            try:
                audio_path.unlink()
            except FileNotFoundError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa testes de voz e TTS.")
    parser.add_argument(
        "--text",
        default="Servidor ATCRAFT online.",
        help="Frase usada no smoke test do TTS.",
    )
    parser.add_argument("--lang", default="pt", help="Idioma do TTS.")
    parser.add_argument(
        "--skip-tts-smoke",
        "--skip-tts-network",
        dest="skip_tts_smoke",
        action="store_true",
        help="Pula o smoke test local do Piper.",
    )
    parser.add_argument(
        "--no-ffmpeg",
        action="store_true",
        help="Não valida o MP3 gerado com ffmpeg.",
    )
    args = parser.parse_args()

    test_dir = PROJECT_ROOT / "test"
    if not test_dir.is_dir():
        print(f"Diretório de testes não encontrado: {test_dir}")
        return 1

    cog_code = run_voice_cog_tests(test_dir)
    if cog_code != 0:
        return cog_code

    if args.skip_tts_smoke:
        print("\n[2/2] Smoke test do Piper ignorado.")
        return 0

    return run_tts_check(
        text=args.text,
        lang=args.lang,
        check_ffmpeg=not args.no_ffmpeg,
    )


if __name__ == "__main__":
    raise SystemExit(main())