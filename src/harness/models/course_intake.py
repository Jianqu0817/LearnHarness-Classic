"""Private, resumable pre-lesson conversation; never mixed into the assessor transcript."""

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .lesson_blueprint import ScenarioType, TargetDepth


IntakeRecoveryReason = Literal["length", "invalid_output"]


class IntakeConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    updated_at: AwareDatetime
    topic: str = Field(min_length=1, max_length=120)
    goal: str = Field(min_length=1, max_length=600)
    starting_point: Literal["background", "apply"]
    scenario: ScenarioType
    target_depth: TargetDepth


class CourseIntake(BaseModel):
    course_id: str
    learner_id: str
    title: str = "新课程"
    history: list[dict[str, str]] = Field(default_factory=list)
    source_doc_ids: list[str] = Field(default_factory=list)
    decision: dict[str, Any] | None = None
    previous_decision: dict[str, Any] | None = None
    recovery_reason: IntakeRecoveryReason | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def ready(self) -> bool:
        return bool(self.decision and self.decision["ready"])

    @property
    def can_confirm_manually(self) -> bool:
        # Older builds already persisted the unanswered user turn, but not a failure reason.
        return not self.ready and bool(self.history and self.history[-1]["role"] == "user")
