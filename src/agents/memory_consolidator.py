"""Background Memory Consolidator updating L1 profiles, L3 propositions, and L4 user insights."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from ..harness.models.learner_state import InsightCategory, LearnerProfile, UserInsight
from ..harness.models.session import CanonicalMessage
from ..harness.providers.base import LLMProvider, LLMResult, ModelSlot, ProviderMessage
from ._prompts import load_skill_prompt


class ExtractedProposition(BaseModel):
    statement: str
    domain_tag: str = "general"


class ExtractedInsight(BaseModel):
    op: Literal["add", "merge", "supersede"] = "add"
    insight_id: str | None = None
    category: InsightCategory = "cognitive_style"
    summary: str
    evidence_quote: str
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)


class MemoryConsolidationResult(BaseModel):
    cognitive_style_summary: str = ""
    background_addition: str = ""
    style_notes_add: list[str] = Field(default_factory=list)
    propositions: list[ExtractedProposition] = Field(default_factory=list)
    insights: list[ExtractedInsight] = Field(default_factory=list)


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


class MemoryConsolidatorAgent:
    """Runs asynchronously to deepen transparent 4-layer user understanding."""

    def __init__(self, skills_dir: Path | None = None, *, data_dir: Path | None = None) -> None:
        self.skills_dir = skills_dir
        self.data_dir = data_dir

    def _load_skill(self) -> str:
        return load_skill_prompt(
            "memory_consolidator.md",
            data_dir=self.data_dir,
            skills_dir=self.skills_dir,
            fallback=(
                "OUTPUT_ROLE: MEMORY_CONSOLIDATOR\nExtract L1/L3/L4 user understanding JSON. "
                "Only update cognitive_style_summary by merging supported new observations into the current summary. "
                "Use background_addition for newly self-reported background and style_notes_add for new stable "
                "interaction preferences. Leave L1 fields empty when there is no new evidence."
            ),
        )

    async def consolidate(
        self,
        *,
        messages: list[CanonicalMessage],
        provider: LLMProvider,
        model_name: str,
        on_result: Callable[[LLMResult], None] | None = None,
        existing_insights: list[UserInsight] | None = None,
        current_profile: LearnerProfile | None = None,
    ) -> tuple[MemoryConsolidationResult, int, int]:
        learner_msgs = [m for m in messages if m.role in ("user", "assistant")]
        transcript = "\n".join(f"{m.role.upper()}: {m.content[:350]}" for m in learner_msgs[-12:])
        current_insights = [
            {"insight_id": insight.insight_id, "summary": insight.summary,
             **({"user_edited": True} if insight.user_edited else {})}
            for insight in (existing_insights or [])
        ]
        insights_snapshot = json.dumps(current_insights, ensure_ascii=False)
        prompt_messages = [
            ProviderMessage(role="system", content=self._load_skill() + (
                "\nDo not overwrite, supersede or duplicate user_edited insights. "
                "Do not attribute an example or idea first given by the teacher to the learner. "
                "Return compact JSON only; include only new and supported changes."
            )),
            ProviderMessage(role="user", content=f"Current L4 insights: {insights_snapshot}"),
        ]
        if current_profile is not None:
            profile_snapshot = current_profile.model_dump_json(
                include={"display_name", "background", "cognitive_style_summary", "style_notes"},
            )
            prompt_messages.append(ProviderMessage(role="user", content=f"Current L1 profile: {profile_snapshot}"))
        prompt_messages.append(ProviderMessage(role="user", content=transcript or "(empty transcript)"))
        result = await provider.complete(
            messages=prompt_messages,
            model=model_name,
            slot=ModelSlot.CHEAP,
            temperature=0.2,
        )
        if on_result:
            on_result(result)
        try:
            raw = _extract_json(result.content)
            parsed = MemoryConsolidationResult.model_validate(raw)
        except (json.JSONDecodeError, ValidationError):
            if result.stop_reason in {"length", "max_tokens"}:
                raise ValueError("记忆提炼达到模型输出上限，请提高输出上限后重试。") from None
            # Job errors are persisted; never include model output or validation inputs.
            raise ValueError("Memory consolidation returned invalid JSON or schema.") from None
        return parsed, result.prompt_tokens, result.completion_tokens
