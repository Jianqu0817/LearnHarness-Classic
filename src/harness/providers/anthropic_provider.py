"""Anthropic Messages API async streaming provider."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext, suppress
from typing import Any, AsyncIterator

from anthropic import AsyncAnthropic

from .base import LLMProvider, ModelSlot, ProviderMessage, StreamDelta, ToolDefinition


class AnthropicProvider(LLMProvider):
    """Thin streaming wrapper over anthropic.AsyncAnthropic."""

    provider_name = "anthropic"

    def __init__(self, *, api_key: str, max_tokens: int = 2048, base_url: str | None = None,
                 blueprint_effort: str | None = None) -> None:
        self.blueprint_effort = blueprint_effort
        self.max_tokens = max_tokens
        # The same GLM client serves live turns, lesson planning and both post-lesson jobs.
        self._slots = asyncio.Semaphore(2) if blueprint_effort == "low" else None
        self._client = AsyncAnthropic(api_key=api_key, base_url=base_url)

    async def aclose(self) -> None:
        with suppress(AttributeError, RuntimeError, TypeError):
            await self._client.close()

    async def stream(
        self,
        *,
        messages: list[ProviderMessage],
        model: str,
        slot: ModelSlot = ModelSlot.STRONG,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        system_parts: list[str] = []
        anth_msgs: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                system_parts.append(m.content)
            elif m.role == "tool":
                result = {
                    "type": "tool_result",
                    "tool_use_id": m.tool_call_id or "tool_0",
                    "content": m.content,
                }
                previous = anth_msgs[-1] if anth_msgs else None
                if previous and previous["role"] == "user" and isinstance(previous["content"], list):
                    previous["content"].append(result)
                else:
                    anth_msgs.append({"role": "user", "content": [result]})
            elif m.role == "assistant" and m.tool_calls:
                blocks: list[dict[str, Any]] = []
                if m.content:
                    blocks.append({"type": "text", "text": m.content})
                for tc in m.tool_calls:
                    fn = tc.get("function", {})
                    try:
                        parsed_input = json.loads(fn.get("arguments", "{}"))
                    except Exception:
                        parsed_input = {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.get("id", "call_0"),
                            "name": fn.get("name", "tool"),
                            "input": parsed_input,
                        }
                    )
                anth_msgs.append({"role": "assistant", "content": blocks})
            else:
                anth_msgs.append({"role": m.role, "content": m.content})

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "extra_body": {"temperature": temperature},
            "messages": anth_msgs,
        }
        if self.blueprint_effort:
            kwargs["output_config"] = {"effort": self.blueprint_effort}
        if system_parts:
            kwargs["system"] = "\n\n".join(system_parts)
        if tools:
            kwargs["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.parameters,
                }
                for t in tools
            ]

        try:
            async with self._slots or nullcontext(), self._client.messages.stream(**kwargs) as stream_ctx:
                async for event in stream_ctx:
                    etype = getattr(event, "type", "")
                    if etype == "content_block_delta":
                        delta = getattr(event, "delta", None)
                        if getattr(delta, "type", "") == "text_delta":
                            yield StreamDelta(text_delta=delta.text)
                        elif getattr(delta, "type", "") == "thinking_delta":
                            yield StreamDelta(thinking_delta=delta.thinking)
                        elif getattr(delta, "type", "") == "input_json_delta":
                            yield StreamDelta(
                                tool_call_index=getattr(event, "index", 0),
                                tool_args_delta=delta.partial_json,
                            )
                    elif etype == "content_block_start":
                        cb = getattr(event, "content_block", None)
                        if getattr(cb, "type", "") == "thinking" and cb.thinking:
                            yield StreamDelta(thinking_delta=cb.thinking)
                        elif getattr(cb, "type", "") == "tool_use":
                            yield StreamDelta(
                                tool_call_index=getattr(event, "index", 0),
                                tool_call_id=cb.id,
                                tool_name=cb.name,
                            )
                final = await stream_ctx.get_final_message()
                usage = getattr(final, "usage", None)
                if usage:
                    yield StreamDelta(
                        prompt_tokens=getattr(usage, "input_tokens", 0) or 0,
                        completion_tokens=getattr(usage, "output_tokens", 0) or 0,
                    )
            yield StreamDelta(done=True, stop_reason=final.stop_reason)
        except ValueError as exc:
            # The SDK incrementally parses input_json_delta and may abort mid-tool.
            # Never echo its exception (it contains raw arguments) or run partial tools.
            if not tools or not str(exc).startswith("Unable to parse tool parameter JSON"):
                raise
            yield StreamDelta(done=True, stop_reason="invalid_tool_json")
