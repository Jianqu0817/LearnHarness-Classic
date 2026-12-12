"""First-run learner onboarding: a detailed self-description turned into an L1 profile patch.

The answers are self-reports. They shape tone, examples and pacing, but they never write
`knowledge_states` and so can never count as mastery (CONFLICT_PRIORITY P2).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models.learner_state import LearnerProfile, SelfReportedDomain, utc_now
from .models.lesson_blueprint import PracticePreference

MAX_LIST_ITEMS = 12
MAX_ITEM_CHARS = 80
MAX_KNOWLEDGE_ITEMS = 20


class OnboardingLimitError(ValueError):
    """An onboarding edit exceeds the limits for new entries."""


def _clean_list(values: list[str], *, label: str, keep: list[str]) -> list[str]:
    cleaned: list[str] = []
    stored = set(keep)
    for value in values:
        # Previously saved notes also appear as chips. Keep their text verbatim.
        text = value if value in stored else " ".join(value.split())
        if len(text) > MAX_ITEM_CHARS and text not in stored:
            raise OnboardingLimitError(f"「{label}」每条新标签最多 {MAX_ITEM_CHARS} 字。")
        if text.strip() and text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > MAX_LIST_ITEMS and any(text not in stored for text in cleaned):
        raise OnboardingLimitError(f"「{label}」最多选择 {MAX_LIST_ITEMS} 项。新增前请先移除一些已选项。")
    return cleaned


class OnboardingAnswers(BaseModel):
    """Everything the first-run questionnaire collects. Every field is optional."""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(default="", max_length=40)
    background: str = Field(default="", max_length=600)
    learning_goals: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    personality_tags: list[str] = Field(default_factory=list)
    personality_note: str = Field(default="", max_length=400)
    teaching_styles: list[str] = Field(default_factory=list)
    teaching_note: str = Field(default="", max_length=400)
    habit_tags: list[str] = Field(default_factory=list)
    habit_note: str = Field(default="", max_length=400)
    friction_points: list[str] = Field(default_factory=list)
    knowledge: list[SelfReportedDomain] = Field(default_factory=list)
    target_depth: Literal["overview", "apply", "mastery"] | None = None
    pace_preference: Literal["gentle", "balanced", "fast"] | None = None
    preferred_control_mode: Literal["guided", "self_directed", "hybrid"] | None = None
    practice_preference: PracticePreference | None = None

    @field_validator("knowledge", mode="after")
    @classmethod
    def _tidy_knowledge(cls, value: list[SelfReportedDomain]) -> list[SelfReportedDomain]:
        seen: set[str] = set()
        result: list[SelfReportedDomain] = []
        for item in value:
            key = item.domain.strip().casefold()
            if key and key not in seen:
                seen.add(key)
                result.append(item.model_copy(update={"domain": item.domain.strip(), "note": item.note.strip()}))
        return result


def _join(tags: list[str], note: str) -> list[str]:
    note = note.strip()
    return [*tags, note] if note and note not in tags else tags


def profile_patch(answers: OnboardingAnswers, current: LearnerProfile, *, now: datetime | None = None) -> dict[str, Any]:
    """Build a partial profile update. An answered group can also be cleared."""
    patch: dict[str, Any] = {"onboarding_completed_at": now or utc_now(), "onboarding_skipped_at": None}
    provided = answers.model_fields_set
    for key in ("display_name", "background"):
        if key in provided:
            patch[key] = getattr(answers, key).strip()
    for key, label in (("learning_goals", "学习目的"), ("interests", "兴趣爱好"), ("friction_points", "学习卡点")):
        if key in provided:
            patch[key] = _clean_list(getattr(answers, key), label=label, keep=getattr(current, key))
    old_personality = current.personality_notes.split("；") if current.personality_notes else []
    if provided & {"personality_tags", "personality_note"}:
        personality = _join(
            _clean_list(answers.personality_tags, label="性格", keep=old_personality), answers.personality_note,
        )
        patch["personality_notes"] = "；".join(personality)
    if provided & {"teaching_styles", "teaching_note"}:
        patch["teaching_style_preferences"] = _join(
            _clean_list(answers.teaching_styles, label="偏好教法", keep=current.teaching_style_preferences),
            answers.teaching_note,
        )
    if provided & {"habit_tags", "habit_note"}:
        patch["learning_habits"] = _join(
            _clean_list(answers.habit_tags, label="学习习惯", keep=current.learning_habits), answers.habit_note,
        )
    if "knowledge" in provided:
        stored_domains = {item.domain.strip().casefold() for item in current.self_reported_knowledge}
        if len(answers.knowledge) > MAX_KNOWLEDGE_ITEMS and any(
            item.domain.casefold() not in stored_domains for item in answers.knowledge
        ):
            raise OnboardingLimitError(f"「已有的知识」最多填写 {MAX_KNOWLEDGE_ITEMS} 项。")
        patch["self_reported_knowledge"] = [item.model_dump() for item in answers.knowledge]

    depth = answers.target_depth or current.target_depth
    if answers.target_depth:
        patch["target_depth"] = answers.target_depth
    if answers.pace_preference:
        patch["pace_preference"] = answers.pace_preference
    if answers.preferred_control_mode:
        patch["preferred_control_mode"] = answers.preferred_control_mode
    practice = answers.practice_preference or current.practice_preference
    if depth != "overview" and practice == "none":
        practice = "dual_track"  # Applying or mastering needs at least one kind of practice.
    if answers.practice_preference or practice != current.practice_preference:
        patch["practice_preference"] = practice

    # Only remove the exact summary generated by older questionnaires; retain classroom observations.
    if provided & {"personality_tags", "personality_note", "teaching_styles", "teaching_note"}:
        seeded_parts = []
        if old_personality:
            seeded_parts.append("自述性格：" + "、".join(old_personality[:4]))
        if current.teaching_style_preferences:
            seeded_parts.append("偏好的教法：" + "、".join(current.teaching_style_preferences[:4]))
        if seeded_parts and current.cognitive_style_summary == "；".join(seeded_parts):
            patch["cognitive_style_summary"] = ""
    return patch


LEVEL_LABELS = {"heard_of": "听说过", "basic": "入门", "working": "能独立使用", "advanced": "熟练"}


def onboarding_lines(profile: LearnerProfile) -> list[str]:
    """Compact prompt lines for the onboarding portrait (kept short for the memory budget)."""
    lines: list[str] = []
    if profile.interests:
        lines.append("- Interests (use for examples): " + "、".join(profile.interests[:6]))
    if profile.personality_notes:
        lines.append("- Self-described personality: " + profile.personality_notes)
    if profile.teaching_style_preferences:
        lines.append("- Preferred teaching style: " + "、".join(profile.teaching_style_preferences[:5]))
    if profile.learning_habits:
        lines.append("- Learning habits: " + "、".join(profile.learning_habits[:5]))
    if profile.friction_points:
        lines.append("- Known friction (avoid): " + "、".join(profile.friction_points[:4]))
    if profile.self_reported_knowledge:
        known = "、".join(
            f"{item.domain}({LEVEL_LABELS[item.level]})" + (f"：{' '.join(item.note.split())[:80]}" if item.note else "")
            for item in profile.self_reported_knowledge[:8]
        )
        lines.append(
            "- Self-reported knowledge (UNVERIFIED self-report; check with a short task before relying on it; "
            "never record as mastered): " + known
        )
    return lines
