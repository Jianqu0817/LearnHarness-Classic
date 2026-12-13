"""Input budgets and reversible, model-only excerpts of classroom tool output."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models.session import CanonicalMessage
    from .providers.base import LLMProvider, ProviderMessage, ToolDefinition

AUTO_COMPACT_TOKENS = 500_000


def input_budget(model: str, provider: LLMProvider, configured_window: int = 0) -> int:
    """An explicit deployment window wins; the history trigger is a separate limit."""
    name = model.lower()
    if configured_window:
        window = configured_window
    elif name.startswith(("gpt-4o", "glm-4.5")):
        window = 128_000
    elif name.startswith(("glm-4.7", "claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-5")):
        window = 200_000
    elif name.startswith(("glm-5.3", "gpt-4.1", "claude-sonnet-4-6", "claude-opus-4-6")):
        window = 1_000_000
    else:
        window = AUTO_COMPACT_TOKENS
    # Anthropic reserves its configured maximum; compatible chat endpoints may not
    # declare one. Leave a response margin without imposing a new output cap.
    reserve = getattr(provider, "max_tokens", None) or min(4096, window // 8)
    return max(0, window - reserve)


def text_tokens(text: str) -> int:
    # Approximate, not billable usage. A Han character occupies three UTF-8 bytes.
    return (len(text.encode("utf-8")) + 2) // 3


def estimate_tokens(messages: Sequence[CanonicalMessage | ProviderMessage]) -> int:
    total = 0
    for message in messages:
        total += 6 + text_tokens(message.content)
        if message.tool_calls:
            calls = [c if isinstance(c, dict) else c.model_dump() for c in message.tool_calls]
            total += text_tokens(json.dumps(calls, ensure_ascii=False, separators=(",", ":")))
        if message.tool_call_id:
            total += text_tokens(message.tool_call_id) + 5
    return max(1, total)


def tool_tokens(tools: list[ToolDefinition] | None) -> int:
    return sum(12 + text_tokens(tool.model_dump_json()) for tool in tools or [])


def tool_excerpt(content: str, *, limit: int = 900) -> str:
    """Shorten a consumed result without changing the raw log or its tool-call pair."""
    if len(content) <= limit:
        return content
    try:
        value = json.loads(content)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        return content[:limit - 15] + "…（历史工具摘录）"

    # Preserve stable source locators, not a fragment of invalid serialized JSON.
    keys = ("doc_id", "anchor_id", "page", "offset", "title", "tier", "source_kind", "source_form",
            "material", "returned_pages", "total_pages", "error", "result", "status")
    excerpt = {k: value[k] for k in keys if k in value and isinstance(value[k], (int, str, list))}
    for key in ("chunks", "sources"):
        if isinstance(value.get(key), list):
            excerpt[key] = [
                {k: item[k] for k in ("doc_id", "anchor_id", "page", "offset") if k in item}
                for item in value[key][:8] if isinstance(item, dict)
            ]
    if value.get("continuation"):
        excerpt["continuation"] = value["continuation"]
    excerpt["truncated"] = True
    if value.get("doc_id") or value.get("sources"):
        excerpt["note"] = "历史摘录，逐字核对请按 doc_id、anchor_id 与 offset 用 read_course_document 重读。"
    for key in ("quote", "text", "overview_markdown"):
        if isinstance(value.get(key), str):
            excerpt[key] = value[key][:limit // 3]
    if excerpt.get("chunks"):
        text = value["chunks"][0].get("text", "") if isinstance(value["chunks"][0], dict) else ""
        if isinstance(text, str):
            excerpt["chunks"][0]["text"] = text[:limit // 3]
    if len(excerpt) == 1:
        excerpt["excerpt"] = content[:limit // 2]
    short = json.dumps(excerpt, ensure_ascii=False, separators=(",", ":"))
    if len(short) > limit:
        # Oversized catalogs and long names must not defeat the bound.
        ref = {k: value[k] for k in ("doc_id", "anchor_id", "page") if k in value}
        if excerpt.get("chunks"):
            ref.update({k: v for k, v in excerpt["chunks"][0].items() if k != "text"})
        short = json.dumps({**ref, "truncated": True, "excerpt": content[:limit // 3]}, ensure_ascii=False)
    return short if len(short) <= limit else '{"truncated":true,"note":"历史工具返回过长，请按需重读。"}'
