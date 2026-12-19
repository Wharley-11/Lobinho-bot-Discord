import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import services.llm as llm


class ControlledStream:
    def __init__(self):
        self._chunks = iter(
            [
                "Primeira frase. ",
                "Segunda frase.",
            ]
        )
        self.release_second_chunk = asyncio.Event()
        self.second_chunk_requested = asyncio.Event()
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            content = next(self._chunks)
        except StopIteration:
            raise StopAsyncIteration
        if content.startswith("Segunda"):
            self.second_chunk_requested.set()
            await self.release_second_chunk.wait()
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content=content),
                    finish_reason=None,
                ),
            ]
        )


def test_stream_voice_reply_yields_sentence_before_stream_finishes(monkeypatch):
    async def run_test():
        stream = ControlledStream()
        create = AsyncMock(return_value=stream)
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create),
            )
        )
        monkeypatch.setattr(llm, "_get_client", lambda: client)

        reply = llm.stream_voice_reply("pergunta")
        first_sentence = await anext(reply)

        assert first_sentence == "Primeira frase."
        assert not stream.second_chunk_requested.is_set()

        stream.release_second_chunk.set()
        second_sentence = await anext(reply)
        assert second_sentence == "Segunda frase."
        with pytest.raises(StopAsyncIteration):
            await anext(reply)

        create.assert_awaited_once()
        assert create.await_args.kwargs["stream"] is True
        assert create.await_args.kwargs["max_completion_tokens"] == 256
        assert create.await_args.kwargs["reasoning_effort"] == "low"
        assert create.await_args.kwargs["reasoning_format"] == "hidden"
        assert stream.closed

    asyncio.run(run_test())


def test_stream_voice_reply_uses_fallback_when_client_is_unavailable(monkeypatch):
    async def run_test():
        def unavailable_client():
            raise ValueError("GROQ_API_KEY ausente")

        monkeypatch.setattr(llm, "_get_client", unavailable_client)
        result = [
            part
            async for part in llm.stream_voice_reply("pergunta")
        ]

        assert len(result) == 1
        assert result[0] in llm.FALLBACK_REPLIES
        assert isinstance(result[0], str)
        assert await llm.generate_voice_reply("pergunta") in llm.FALLBACK_REPLIES

    asyncio.run(run_test())
