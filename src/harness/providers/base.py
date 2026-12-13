"""Provider-agnostic LLM interfaces and streaming delta types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, AsyncIterator

from pydantic import BaseModel, Field

from ..context_window import estimate_tokens, input_budget, tool_tokens
from ..output_filter import StreamChannelSplitter


class ProviderConfigError(RuntimeError):
    """Raised when required model/key configuration is missing (no silent fallback)."""


class ModelSlot(str, Enum):
    """Logical model routing slots."""

    STRONG = "strong"
    CHEAP = "cheap"
    VISION = "vision"


class ProviderMessage(BaseModel):
    """Unified chat message passed to LLMProvider."""

    role: str
    content: str = ""
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None


class ToolDefinition(BaseModel):
    """OpenAI-style JSON-schema function tool definition."""

    name: str
    description: str
    parameters: dict[str, Any]


class StreamDelta(BaseModel):
    """Single streaming chunk or completed tool-call / usage signal."""

    text_delta: str = ""
    thinking_delta: str = ""
    tool_call_index: int | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_args_delta: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    stop_reason: str | None = None
    done: bool = False


class LLMResult(BaseModel):
    """Completion body with reasoning separated; structured body fields remain intact."""

    content: str = ""
    raw_content: str | None = None
    internal_thought: str = ""
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_name: str = ""
    stop_reason: str | None = None


class LLMProvider(ABC):
    """Abstract async LLM provider supporting both streaming and one-shot calls."""

    provider_name: str = "base"
    context_window: int = 0

    @abstractmethod
    async def stream(
        self,
        *,
        messages: list[ProviderMessage],
        model: str,
        slot: ModelSlot = ModelSlot.STRONG,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.4,
    ) -> AsyncIterator[StreamDelta]:
        """Yield StreamDelta events for text and tool calls."""
        raise NotImplementedError
        yield  # pragma: no cover

    async def complete(
        self,
        *,
        messages: list[ProviderMessage],
        model: str,
        slot: ModelSlot = ModelSlot.STRONG,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.3,
    ) -> LLMResult:
        """Collect streaming output into a single LLMResult."""
        # The teacher stream has a compaction path. Other roles, in particular
        # the independent assessor, must never drop evidence to make a call fit.
        budget = input_budget(model, self, self.context_window)
        if estimate_tokens(messages) + tool_tokens(tools) > budget:
            raise ProviderConfigError("本次请求超出模型可用窗口，未截断资料或作答。请核对模型总窗口和输出上限。")
        chunks: list[str] = []
        channels = StreamChannelSplitter()
        tc_map: dict[int, dict[str, Any]] = {}
        prompt_tokens = 0
        completion_tokens = 0
        stop_reason = None

        async for delta in self.stream(
            messages=messages,
            model=model,
            slot=slot,
            tools=tools,
            temperature=temperature,
        ):
            if delta.stop_reason:
                stop_reason = delta.stop_reason
            if delta.thinking_delta:
                channels.feed_thinking(delta.thinking_delta)
            if delta.text_delta:
                chunks.append(delta.text_delta)
            if delta.tool_call_index is not None:
                entry = tc_map.setdefault(
                    delta.tool_call_index,
                    {"id": delta.tool_call_id or f"call_{delta.tool_call_index}", "name": "", "arguments": ""},
                )
                if delta.tool_call_id:
                    entry["id"] = delta.tool_call_id
                if delta.tool_name:
                    entry["name"] = delta.tool_name
                if delta.tool_args_delta:
                    entry["arguments"] += delta.tool_args_delta
            if delta.prompt_tokens:
                prompt_tokens = delta.prompt_tokens
            if delta.completion_tokens:
                completion_tokens = delta.completion_tokens

        tool_calls = [tc_map[idx] for idx in sorted(tc_map)]
        raw_text = "".join(chunks)
        content, _ = channels.feed(raw_text, protect_json=True)
        tail, _ = channels.flush()
        content += tail
        return LLMResult(
            content=content,
            raw_content=raw_text if raw_text != content else None,
            internal_thought=channels.internal_thought,
            tool_calls=tool_calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model_name=model,
            stop_reason=stop_reason,
        )
