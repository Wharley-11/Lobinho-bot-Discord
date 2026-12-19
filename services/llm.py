from __future__ import annotations

import logging
import random
import re
from collections.abc import AsyncIterator
from typing import Optional

from groq import APITimeoutError, AsyncGroq, RateLimitError

from core.config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    LLM_MAX_HISTORY_TURNS,
    LLM_TIMEOUT_SECONDS,
    SYSTEM_PROMPT
)

logger = logging.getLogger(__name__)

FALLBACK_REPLIES = (
    "Tive um engasgo aqui, pode repetir?",
    "Eu estava uivando para a Lua, pode dizer novamente?",
    "Sinto muito, me distraí com um barulho, repete por favor.",
    "Não tenha pressa, fale devagar e diga novamente.",
)
FALLBACK_REPLY = FALLBACK_REPLIES[0]

RATE_LIMIT_REPLY = "Estou no limite de respostas agora, tenta de novo em alguns segundos."
_SENTENCE_BOUNDARY = re.compile(r"[.!?](?=\s)")

_client: Optional[AsyncGroq] = None


def _fallback_reply() -> str:
    return random.choice(FALLBACK_REPLIES)


def _get_client() -> AsyncGroq:
    """Inicializa o cliente assíncrono da Groq em lazy singleton."""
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


def _trim_history(history: list[dict[str, str]], max_turns: int) -> list[dict[str, str]]:
    """Mantém apenas as últimas `max_turns` trocas (user + assistant)."""
    if max_turns <= 0 or not history:
        return []
    return history[-(max_turns * 2) :]


async def generate_voice_reply(
    prompt: str,
    history: Optional[list[dict[str, str]]] = None,
    *,
    model: Optional[str] = None,
    max_tokens: int = 300,
    temperature: float = 0.7,
) -> str:
    """Gera uma resposta curta em texto puro pronta para síntese no Piper."""
    clean_prompt = prompt.strip()
    if not clean_prompt:
        return ""

    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        messages.extend(_trim_history(history, LLM_MAX_HISTORY_TURNS))
    messages.append({"role": "user", "content": clean_prompt})

    try:
        client = _get_client()
        response = await client.chat.completions.create(
            model=model or GROQ_MODEL,
            messages=messages,
            max_completion_tokens=max_tokens,
            temperature=temperature,
            reasoning_effort="low",
            reasoning_format="hidden",
        )
        content = (response.choices[0].message.content or "").strip()
        return content or _fallback_reply()
    except RateLimitError:
        logger.warning("Groq rate limit atingido (429).")
        return RATE_LIMIT_REPLY
    except APITimeoutError:
        logger.warning("Timeout na chamada da Groq após %ss.", LLM_TIMEOUT_SECONDS)
        return _fallback_reply()
    except Exception:
        logger.exception("Erro ao gerar resposta na Groq.")
        return _fallback_reply()


async def stream_voice_reply(
    prompt: str,
    history: Optional[list[dict[str, str]]] = None,
    *,
    model: Optional[str] = None,
    max_tokens: int = 256,
    temperature: float = 0.7,
) -> AsyncIterator[str]:
    """Gera texto em streaming e entrega cada frase completa para fala."""
    clean_prompt = prompt.strip()
    if not clean_prompt:
        return

    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        messages.extend(_trim_history(history, LLM_MAX_HISTORY_TURNS))
    messages.append({"role": "user", "content": clean_prompt})

    pending = ""
    emitted = False
    failure_reply: Optional[str] = None
    finish_reason: Optional[str] = None

    try:
        client = _get_client()
        stream = await client.chat.completions.create(
            model=model or GROQ_MODEL,
            messages=messages,
            max_completion_tokens=max_tokens,
            temperature=temperature,
            reasoning_effort="low",
            reasoning_format="hidden",
            stream=True,
        )
        async with stream:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                finish_reason = chunk.choices[0].finish_reason
                content = chunk.choices[0].delta.content
                if not content:
                    continue

                pending += content
                while match := _SENTENCE_BOUNDARY.search(pending):
                    sentence = pending[: match.end()].strip()
                    pending = pending[match.end() :].lstrip()
                    if sentence:
                        emitted = True
                        yield sentence
    except RateLimitError:
        logger.warning("Groq rate limit atingido (429).")
        if not emitted and not pending.strip():
            failure_reply = RATE_LIMIT_REPLY
    except APITimeoutError:
        logger.warning("Timeout na chamada da Groq após %ss.", LLM_TIMEOUT_SECONDS)
        if not emitted and not pending.strip():
            failure_reply = _fallback_reply()
    except Exception:
        logger.exception("Erro no streaming da resposta Groq.")
        if not emitted and not pending.strip():
            failure_reply = _fallback_reply()

    if pending.strip():
        emitted = True
        yield pending.strip()
    if not emitted:
        if failure_reply is None:
            logger.warning(
                "Groq encerrou o streaming sem conteúdo textual (finish_reason=%s).",
                finish_reason,
            )
        yield failure_reply or _fallback_reply()