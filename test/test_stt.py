import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx

from groq import RateLimitError

import services.stt as stt


def _rate_limit_error() -> RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/audio/transcriptions")
    response = httpx.Response(429, request=request)
    return RateLimitError(
        "Rate limit reached",
        response=response,
        body={
            "error": {
                "message": "Please try again in 14m24s.",
                "type": "rate_limit_exceeded",
            }
        },
    )


def test_transcribe_pcm_pauses_requests_for_groq_retry_delay(monkeypatch):
    async def run_test():
        rate_limit_error = _rate_limit_error()
        assert stt._rate_limit_delay(rate_limit_error) == 14 * 60 + 24

        create = AsyncMock(side_effect=rate_limit_error)
        client = SimpleNamespace(
            audio=SimpleNamespace(
                transcriptions=SimpleNamespace(create=create),
            )
        )
        monkeypatch.setattr(stt, "_get_client", lambda: client)
        monkeypatch.setattr(stt, "_pcm_to_wav_bytes", lambda pcm: b"wav")
        monkeypatch.setattr(stt, "_rate_limit_until", 0.0)

        assert await stt.transcribe_pcm(b"\0\0\0\0") == ""
        assert stt._rate_limit_until > 0
        assert await stt.transcribe_pcm(b"\0\0\0\0") == ""

        create.assert_awaited_once()

    asyncio.run(run_test())
