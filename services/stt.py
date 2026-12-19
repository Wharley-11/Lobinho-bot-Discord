from __future__ import annotations

import audioop
import io
import logging
import wave
from typing import Optional

from groq import AsyncGroq

from core.config import GROQ_API_KEY, LLM_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)
_client: Optional[AsyncGroq] = None
PCM_FRAME_BYTES = 4
STT_SAMPLE_RATE = 16000


def _get_client() -> AsyncGroq:
    global _client
    if _client is None:
        if not GROQ_API_KEY:
            raise ValueError("GROQ_API_KEY não configurada no ambiente.")
        _client = AsyncGroq(
            api_key=GROQ_API_KEY,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=1,
        )
    return _client


def _align_pcm_frames(pcm_48k_stereo: bytes) -> bytes:
    incomplete_bytes = len(pcm_48k_stereo) % PCM_FRAME_BYTES
    if incomplete_bytes:
        logger.debug("Descartando bytes PCM incompletos no limite do áudio.")
        return pcm_48k_stereo[:-incomplete_bytes]
    return pcm_48k_stereo


def pcm_rms(pcm_48k_stereo: bytes) -> int:
    """Calcula RMS aproximado em PCM 16-bit para descartar silêncio/ruído leve."""
    pcm_48k_stereo = _align_pcm_frames(pcm_48k_stereo)
    if len(pcm_48k_stereo) < 4:
        return 0
    return audioop.rms(pcm_48k_stereo, 2)


def _pcm_to_wav_bytes(pcm_48k_stereo: bytes) -> bytes:
    pcm_48k_stereo = _align_pcm_frames(pcm_48k_stereo)
    if not pcm_48k_stereo:
        raise ValueError("Não há quadros PCM completos para transcrever.")

    mono_pcm = audioop.tomono(pcm_48k_stereo, 2, 0.5, 0.5)
    stt_pcm, _ = audioop.ratecv(
        mono_pcm,
        2,
        1,
        48000,
        STT_SAMPLE_RATE,
        None,
    )

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # int16
        wf.setframerate(STT_SAMPLE_RATE)
        wf.writeframes(stt_pcm)
    return buf.getvalue()


async def transcribe_pcm(pcm_48k_stereo: bytes) -> str:
    if not pcm_48k_stereo:
        return ""
    pcm_48k_stereo = _align_pcm_frames(pcm_48k_stereo)
    if not pcm_48k_stereo:
        return ""
    wav_bytes = _pcm_to_wav_bytes(pcm_48k_stereo)

    try:
        client = _get_client()
        resp = await client.audio.transcriptions.create(
            file=("turn.wav", wav_bytes, "audio/wav"),
            model="whisper-large-v3-turbo",
            language="pt",
            response_format="text",
        )
        text = resp if isinstance(resp, str) else getattr(resp, "text", "")
        return text.strip()
    except Exception:
        logger.exception("Falha ao transcrever áudio na Groq.")
        return ""