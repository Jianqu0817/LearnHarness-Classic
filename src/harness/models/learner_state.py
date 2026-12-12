"""L1-L4 LearnerState schema models (Profile, Knowledge State, Proposition Graph, User Insights)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .lesson_blueprint import PracticePreference

MasteryStatus = Literal["unseen", "tentative", "mastered"]
EvidenceType = Literal[
    "self_report",
    "recall",
    "explain_in_own_words",
    "counterexample",
    "transfer_task",
    "independent_solve",
    "teach_back",
    "solo_relational_plus",
]
InsightCategory = Literal[
    "cognitive_style",
    "effective_analogy",
    "interest_topic",
    "friction_trigger",
    "goal_context",
    "preference",
]


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class EvidenceRecord(BaseModel):
    """Atomic performance evidence backing a knowledge state update (P2 Evidence Gate)."""

    evidence_id: str
    concept_id: str
    evidence_type: EvidenceType
    evidence_quote: str = Field(..., min_length=1)
    solo_level: int | None = Field(default=None, ge=1, le=5)
    session_id: str
    turn_id: str | None = None
    verified_at: datetime = Field(default_factory=utc_now)


class KnowledgeConceptState(BaseModel):
    """L2 per-concept mastery status and spaced-repetition tracking."""

    concept_id: str
    concept_name: str
    status: MasteryStatus = "unseen"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    solo_level: int = Field(default=1, ge=1, le=5)
    evidence_ids: list[str] = Field(default_factory=list)
    misconception_ids: list[str] = Field(default_factory=list)
    next_review_at: datetime | None = None
    interval_days: int = Field(default=0, ge=0)
    review_count: int = Field(default=0, ge=0)
    last_assessed_at: datetime | None = None


class MisconceptionRecord(BaseModel):
    """L2 misconception ledger entry tracking wrong mental models and repairs."""

    misconception_id: str
    concept_id: str
    description: str
    repair_strategy: str | None = None
    resolved: bool = False
    recurrence_count: int = Field(default=0, ge=0)
    evidence_quote: str
    first_seen_at: datetime = Field(default_factory=utc_now)
    resolved_at: datetime | None = None


class PropositionNode(BaseModel):
    """L3 objective proposition learned across sessions (LearnHarness-inspired)."""

    prop_id: str
    statement: str
    domain_tag: str = "general"
    source_session_id: str | None = None
    source_anchor: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ReasoningChain(BaseModel):
    """L3 directed entailment link from premise propositions to a conclusion proposition."""

    chain_id: str
    premise_prop_ids: list[str] = Field(default_factory=list)
    conclusion_prop_id: str
    justification: str = ""
    source_session_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class PropositionGraph(BaseModel):
    """L3 persistent cross-session proposition and reasoning chain graph."""

    propositions: list[PropositionNode] = Field(default_factory=list)
    chains: list[ReasoningChain] = Field(default_factory=list)


class UserInsight(BaseModel):
    """L4 transparent, evidence-backed user-understanding insight (user-inspectable/editable)."""

    insight_id: str
    category: InsightCategory
    summary: str
    evidence_quote: str = Field(..., min_length=1)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    pinned: bool = False
    user_edited: bool = False
    deleted: bool = False
    source_session_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


KnowledgeLevel = Literal["heard_of", "basic", "working", "advanced"]


class SelfReportedDomain(BaseModel):
    """A domain the learner says they know. It is a self-report: never evidence of mastery (P2)."""

    domain: str = Field(..., min_length=1, max_length=60)
    level: KnowledgeLevel = "basic"
    note: str = Field(default="", max_length=200)


class LearnerProfile(BaseModel):
    """L1 learner static & evolving cognitive profile."""
    learner_id: str
    display_name: str = "Learner"
    background: str = ""
    learning_goals: list[str] = Field(default_factory=list)
    target_depth: Literal["overview", "apply", "mastery"] = "apply"
    preferred_control_mode: Literal["guided", "self_directed", "hybrid"] = "guided"
    pace_preference: Literal["gentle", "balanced", "fast"] = "balanced"
    cognitive_style_summary: str = ""
    style_notes: list[str] = Field(default_factory=list)
    practice_preference: PracticePreference = "dual_track"
    # Detailed onboarding portrait. All optional so older stored profiles keep loading.
    interests: list[str] = Field(default_factory=list)
    personality_notes: str = ""
    teaching_style_preferences: list[str] = Field(default_factory=list)
    learning_habits: list[str] = Field(default_factory=list)
    friction_points: list[str] = Field(default_factory=list)
    self_reported_knowledge: list[SelfReportedDomain] = Field(default_factory=list)
    onboarding_completed_at: datetime | None = None
    onboarding_skipped_at: datetime | None = None

    @model_validator(mode="after")
    def _require_practice_for_depth(self) -> LearnerProfile:
        if self.target_depth != "overview" and self.practice_preference == "none":
            raise ValueError("达到应用或掌握目标时，请选择一种练习方式。")
        return self


class LearnerState(BaseModel):
    """Top-level 4-layer Learner State contract."""

    schema_version: str = "1.0"
    profile: LearnerProfile
    knowledge_states: dict[str, KnowledgeConceptState] = Field(default_factory=dict)
    misconceptions: list[MisconceptionRecord] = Field(default_factory=list)
    evidence_records: list[EvidenceRecord] = Field(default_factory=list)
    proposition_graph: PropositionGraph = Field(default_factory=PropositionGraph)
    user_insights: list[UserInsight] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)
