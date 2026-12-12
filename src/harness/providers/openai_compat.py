"""OpenAI-compatible async provider (OpenAI, DeepSeek, OpenRouter, Gemini OpenAI endpoint, Ollama, vLLM)."""

from __future__ import annotations

import logging
from contextlib import suppress
from typing import Any, AsyncIterator

from openai import APIStatusError, AsyncOpenAI

from .base import LLMProvider, ModelSlot, ProviderMessage, StreamDelta, ToolDefinition

logger = logging.getLogger(__name__)


class OpenAICompatProvider(LLMProvider):
    """Thin streaming wrapper over openai.AsyncOpenAI."""

    provider_name = "openai_compat"

    def __init__(self, *, api_key: str, base_url: str | None = None) -> None:
        kwargs: dict[str, Any] = {"api_key": api_key}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = AsyncOpenAI(**kwargs)

    async def aclose(self) -> None:
        with suppress(AttributeError, RuntimeError, TypeError):
            await self._client.close()

    @staticmethod
    def _to_openai_messages(messages: list[ProviderMessage]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in messages:
            msg: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_calls:
                msg["tool_calls"] = m.tool_calls
            if m.tool_call_id:
                msg["tool_call_id"] = m.tool_call_id
            if m.name:
                msg["name"] = m.name
            out.append(msg)
        return out

    async def stream(
        self,
        *,
        messages: list[ProviderMessage],
        model: str,
        slot: ModelSlot = ModelSlot.STRONG,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": self._to_openai_messages(messages),
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]

        try:
            response = await self._client.chat.completions.create(**kwargs)
        except APIStatusError as exc:
            if exc.status_code != 400:
                raise
            logger.warning("Model endpoint returned HTTP 400 before streaming; retrying without stream_options.")
            del kwargs["stream_options"]
            response = await self._client.chat.completions.create(**kwargs)
        async for chunk in response:
            usage = getattr(chunk, "usage", None)
            if usage is not None:
                yield StreamDelta(
                    prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                    completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                )
            if not getattr(chunk, "choices", None):
                continue
            if chunk.choices[0].finish_reason:
                yield StreamDelta(stop_reason=chunk.choices[0].finish_reason)
            delta = chunk.choices[0].delta
            # Compatible APIs use either key for native reasoning in Chat Completions.
            thinking = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
            if isinstance(thinking, str) and thinking:
                yield StreamDelta(thinking_delta=thinking)
            if getattr(delta, "content", None):
                yield StreamDelta(text_delta=delta.content)
            for tc in getattr(delta, "tool_calls", None) or []:
                fn = getattr(tc, "function", None)
                yield StreamDelta(
                    tool_call_index=tc.index,
                    tool_call_id=getattr(tc, "id", None),
                    tool_name=getattr(fn, "name", None) if fn else None,
                    tool_args_delta=(getattr(fn, "arguments", None) or "") if fn else "",
                )
        yield StreamDelta(done=True)
