"""Practice protocol: one hidden-rubric problem, one comments-only round, then revision."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..harness.gates import EvidenceGate, is_non_attempt
from ..harness.models.assessment_report import ProposedMasteryUpdate
from ..harness.models.learner_state import EvidenceType
from ..harness.models.lesson_blueprint import LessonBlueprint, PracticePreference
from ..harness.models.session import PracticeOutcome, PracticePhase, PracticeProblem, SessionState, UsageRecord
from ..harness.models.ui_events import EvidenceLoggedPayload
from ..harness.output_filter import sanitize_user_text
from ..harness.providers.base import LLMProvider, ModelSlot, ProviderMessage, ToolDefinition
from ..harness.providers.registry import ProviderRegistry
from ..harness.storage.sqlite_store import SQLiteStore
from ._prompts import load_skill_prompt


class PracticeProtocolError(ValueError):
    """The proposed action does not satisfy the practice protocol."""


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Proposal(_Arguments):
    concept_id: str = Field(min_length=1)
    concept_name: str = Field(min_length=1, max_length=120)
    variant_axis: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=1, max_length=1600)
    hidden_solution: str = Field(min_length=1, max_length=3000)
    hidden_rubric: str = Field(min_length=1, max_length=1800)


# Only a grounded learner quote and a bounded revision action leave the grading context.
_NEXT_STEP_TEXT = {
    "justify_link": "请挑出你最关键的一步，用一句话补上它如何推出结论。",
    "compare_conditions": "请分别写出变化前后的预测，再解释它们为什么相同或不同。",
    "check_consistency": "请把理由代回你写的结论，检查两者是否一致，再提交修订。",
    "build_example": "请补一个满足题设的具体例子，用它检验你的判断。",
    "try_boundary": "请补一个边界例子，说出你原来的理由是否仍成立。",
}


class _Comments(_Arguments):
    problem_id: str
    comment: str = Field(
        min_length=1, max_length=72,
        description="Copy the exact fragment of the learner's first answer that the proposed revision should address.",
    )
    next_step: Literal[
        "justify_link", "compare_conditions", "check_consistency", "build_example", "try_boundary"
    ] = Field(description="Select one actionable revision instruction without revealing the solution.")


class _Conclusion(_Arguments):
    problem_id: str
    outcome: PracticeOutcome
    evidence_type: EvidenceType
    evidence_quote: str = Field(max_length=2000)
    solo_level: int = Field(ge=1, le=5)


PRACTITIONER_TOOLS = [
    ToolDefinition(
        name="propose_problem",
        description="Create one single-axis practice item; only prompt is learner-facing.",
        parameters=_Proposal.model_json_schema(),
    ),
    ToolDefinition(
        name="give_comments_only_feedback",
        description="Give one diagnostic observation and a revision action, without a grade or solution.",
        parameters=_Comments.model_json_schema(),
    ),
    ToolDefinition(
        name="conclude_problem",
        description="Assess an independent revision against the rubric using a verbatim quote from it.",
        parameters=_Conclusion.model_json_schema(),
    ),
]


@dataclass
class PracticeReply:
    text: str
    phase: PracticePhase
    problem: dict[str, str] | None = None
    evidence: EvidenceLoggedPayload | None = None


def _public_problem(problem: PracticeProblem) -> dict[str, str]:
    return {"problem_id": problem.problem_id, "prompt": problem.prompt}


def _compact(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


class PractitionerAgent:
    def __init__(
        self,
        sqlite_store: SQLiteStore,
        *,
        skills_dir: Path | None = None,
        data_dir: Path | None = None,
        registry: ProviderRegistry | None = None,
    ) -> None:
        self.store = sqlite_store
        self.skills_dir = skills_dir
        self.data_dir = data_dir
        self.registry = registry if registry is not None else ProviderRegistry()

    def _active_record(self, session: SessionState) -> PracticeProblem | None:
        current = self.store.get_session(session.session_id)
        if current is None or current.kind != "practice" or current.learner_id != session.learner_id:
            raise PracticeProtocolError("找不到属于当前学习者的练习会话。")
        if current.active_problem_id is None:
            return None
        problem = self.store.get_practice_problem(current.active_problem_id)
        if (
            problem is None
            or problem.session_id != current.session_id
            or problem.learner_id != current.learner_id
            or problem.phase == "closed"
        ):
            raise PracticeProtocolError("当前练习题不属于此会话。")
        return problem

    def active_problem(self, session: SessionState) -> dict[str, str] | None:
        problem = self._active_record(session)
        return _public_problem(problem) if problem else None

    async def _call(
        self,
        session: SessionState,
        provider: LLMProvider,
        model: str,
        *,
        tool: ToolDefinition,
        arguments: type[_Arguments],
        payload: dict,
        turn_id: str | None = None,
    ) -> _Arguments:
        skill = load_skill_prompt(
            "practitioner.md",
            data_dir=self.data_dir,
            skills_dir=self.skills_dir,
            fallback="OUTPUT_ROLE: PRACTITIONER\n只调用当前提供的练习工具，不输出自由正文。",
        )
        result = await provider.complete(
            model=model,
            slot=ModelSlot.STRONG,
            temperature=0.2,
            tools=[tool],
            messages=[
                ProviderMessage(role="system", content=f"{skill}\n本轮只调用一次 {tool.name}。"),
                ProviderMessage(role="user", content=json.dumps(payload, ensure_ascii=False)),
            ],
        )
        self.store.record_usage(
            UsageRecord(
                usage_id=f"use_{uuid.uuid4().hex[:12]}",
                session_id=session.session_id,
                turn_id=turn_id,
                agent_name="practitioner",
                provider_name=provider.provider_name,
                model_name=model,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.prompt_tokens + result.completion_tokens,
                estimated_cost_usd=self.registry.estimate_cost_usd(
                    model, result.prompt_tokens, result.completion_tokens
                ),
            )
        )
        if len(result.tool_calls) != 1 or result.tool_calls[0].get("name") != tool.name:
            raise PracticeProtocolError("本轮没有收到允许的练习动作。")
        try:
            return arguments.model_validate_json(result.tool_calls[0]["arguments"])
        except (KeyError, ValidationError, TypeError):
            raise PracticeProtocolError("练习动作的参数不符合本轮要求。") from None

    async def _propose(
        self,
        session: SessionState,
        blueprint: LessonBlueprint,
        *,
        provider: LLMProvider,
        model: str,
        turn_id: str | None = None,
    ) -> PracticeProblem:
        if session.blueprint_id != blueprint.blueprint_id:
            raise PracticeProtocolError("练习不能使用其他课程的蓝图。")
        policy_blueprint = blueprint
        if session.practice_source_session_id:
            source = self.store.get_session(session.practice_source_session_id)
            if source is None or source.kind != "teaching" or source.learner_id != session.learner_id:
                raise PracticeProtocolError("练习来源不属于当前学习者的课堂。")
            source_blueprint = self.store.get_blueprint(source.blueprint_id)
            if source_blueprint is None:
                raise PracticeProtocolError("找不到练习来源的课程蓝图。")
            policy_blueprint = source_blueprint
        stages = [
            {"objective": stage.objective, "target_concepts": stage.target_concepts}
            for stage in policy_blueprint.stages
        ]
        concept_ids = list(dict.fromkeys(
            concept for stage in policy_blueprint.stages for concept in stage.target_concepts
        )) or [f"topic:{_compact(session.topic)}"]
        # A standalone practice with an assigned concept uses the stored concept name as its topic.
        assigned_name = (
            blueprint.topic if session.kind == "practice" and not session.practice_source_session_id
            and blueprint.stages[0].target_concepts else None
        )
        concluded = [
            problem for problem in self.store.list_practice_problems(session.session_id)
            if problem.status == "concluded"
        ] if session.kind == "practice" else []
        if concluded:
            # A variation is anchored to the concept of the immediately preceding problem.
            concept_ids = [concluded[-1].concept_id]
        proposal = await self._call(
            session, provider, model,
            tool=PRACTITIONER_TOOLS[0], arguments=_Proposal, turn_id=turn_id,
            payload={
                "topic": session.topic,
                "stages": stages,
                "allowed_concept_ids": concept_ids,
                "previous_problems": [
                    {"prompt": problem.prompt, "variant_axis": problem.variant_axis, "outcome": problem.outcome}
                    for problem in concluded[-3:]
                ],
                "completed_problem_count": len(concluded),
            },
        )
        if proposal.concept_id not in concept_ids:
            raise PracticeProtocolError("新题考点不在本课蓝图内。")
        prompt = sanitize_user_text(proposal.prompt).strip()
        normalized_prompt = _compact(prompt)
        concept_markers = [_compact(proposal.concept_name), _compact(proposal.concept_id), _compact(assigned_name or "")]
        solution_markers = [_compact(proposal.hidden_solution), _compact(proposal.hidden_rubric)]
        # A short answer such as x=4 may share a given value or symbol with the problem.
        private_markers = concept_markers + [marker for marker in solution_markers if len(marker) >= 8]
        if not normalized_prompt or any(secret and secret in normalized_prompt for secret in private_markers):
            raise PracticeProtocolError("题干包含考点或解析，未发布。")
        if any(normalized_prompt == _compact(problem.prompt) for problem in concluded):
            raise PracticeProtocolError("这道题已经练过，未发布重复题干。")
        return PracticeProblem(
            problem_id=f"problem_{uuid.uuid4().hex[:12]}",
            session_id=session.session_id,
            source_session_id=session.practice_source_session_id,
            learner_id=session.learner_id,
            **{**proposal.model_dump(), "prompt": prompt, "concept_name": assigned_name or proposal.concept_name},
        )

    async def start(
        self,
        session: SessionState,
        blueprint: LessonBlueprint,
        *,
        provider: LLMProvider,
        model: str,
        turn_id: str | None = None,
        new_session: bool = False,
    ) -> dict[str, str]:
        if not new_session and self._active_record(session):
            raise PracticeProtocolError("请先结题，再开新题。")
        problem = await self._propose(session, blueprint, provider=provider, model=model, turn_id=turn_id)
        if new_session:
            self.store.create_practice_session(session, blueprint, problem)
        elif not self.store.open_practice_problem(problem):
            raise PracticeProtocolError("请先结题，再开新题。")
        return _public_problem(problem)

    async def turn(
        self,
        session: SessionState,
        *,
        user_text: str,
        turn_id: str,
        provider: LLMProvider,
        model: str,
    ) -> PracticeReply:
        problem = self._active_record(session)
        if problem is None:
            blueprint = self.store.get_blueprint(session.blueprint_id)
            if blueprint is None:
                raise PracticeProtocolError("找不到练习所属的课程蓝图。")
            public_problem = await self.start(session, blueprint, provider=provider, model=model, turn_id=turn_id)
            return PracticeReply("下一题，请先写出你的判断和理由。", "awaiting_attempt", problem=public_problem)

        answer = user_text.strip()
        normalized_answer = _compact(answer)
        if is_non_attempt(answer):
            return PracticeReply("请写出你的判断，并说明一步理由。", problem.phase)
        if problem.phase == "awaiting_revision" and (
            turn_id == problem.attempt_turn_id or normalized_answer == _compact(problem.first_attempt or "")
        ):
            return PracticeReply("请按刚才的评语补一步，再提交修改后的作答。", problem.phase)

        first_attempt = problem.phase == "awaiting_attempt"
        action = await self._call(
            session, provider, model,
            tool=PRACTITIONER_TOOLS[1 if first_attempt else 2],
            arguments=_Comments if first_attempt else _Conclusion,
            turn_id=turn_id,
            payload={
                "problem_id": problem.problem_id,
                "prompt": problem.prompt,
                "hidden_rubric": problem.hidden_rubric,
                "hidden_solution": problem.hidden_solution,
                "phase": problem.phase,
                "answer": answer,
                "first_attempt": problem.first_attempt,
                "feedback": problem.feedback,
            },
        )
        if action.problem_id != problem.problem_id:
            raise PracticeProtocolError("练习动作不是针对本会话的当前题。")
        if first_attempt:
            if action.comment not in answer:
                raise PracticeProtocolError("评语应定位到你这次作答的原话。")
            anchor = sanitize_user_text(action.comment).strip()
            if any(
                secret and secret in _compact(anchor)
                for secret in map(_compact, (problem.concept_name, problem.hidden_solution, problem.hidden_rubric))
            ):
                anchor = ""
            feedback = (f"先看你写的「{anchor}」。" if anchor else "") + _NEXT_STEP_TEXT[action.next_step]
            self.store.save_practice_problem(problem.model_copy(update={
                "attempt_count": 1,
                "revision_requested": True,
                "attempt_turn_id": turn_id,
                "first_attempt": answer,
                "feedback": feedback,
            }))
            return PracticeReply(feedback, "awaiting_revision")

        quote = action.evidence_quote
        if not quote or quote not in answer:
            raise PracticeProtocolError("结题证据必须逐字来自本次修订。")
        normalized_quote = _compact(quote)
        if action.outcome == "passed" and (
            is_non_attempt(quote)
            or any(
                normalized_quote in _compact(previous)
                for previous in (problem.prompt, problem.first_attempt or "", problem.feedback or "")
            )
        ):
            return PracticeReply("请用自己的话补上修订后的推理。", problem.phase)

        update = ProposedMasteryUpdate(
            concept_id=problem.concept_id,
            concept_name=problem.concept_name,
            proposed_status="mastered" if action.outcome == "passed" else "tentative",
            evidence_type=action.evidence_type,
            evidence_quote=quote,
            solo_level=action.solo_level,
        )
        if not EvidenceGate.evaluate_update(update).gate_passed:
            return PracticeReply("请提交一段能展示你推理的修订，不能只报告会不会。", problem.phase)
        closed = problem.model_copy(update={"status": "concluded", "attempt_count": 2, "outcome": action.outcome})
        result = self.store.close_practice_problem(closed, update, turn_id=turn_id)
        if result is None:
            raise PracticeProtocolError("此题已结题，或不再是会话的当前题。")
        decision, _ = result
        evidence = EvidenceLoggedPayload(
            concept_id=update.concept_id,
            concept_name=update.concept_name,
            requested_status=update.proposed_status,
            final_status=decision.final_status,
            evidence_type=update.evidence_type,
            evidence_quote=update.evidence_quote,
            gate_passed=decision.gate_passed,
            gate_reason=decision.reason,
        )
        verdict = "这次修订通过。" if action.outcome == "passed" else "这次尝试还有缺口。"
        return PracticeReply(
            f"{verdict} 参考解法：\n\n{sanitize_user_text(problem.hidden_solution)}",
            "closed",
            evidence=evidence,
        )

    async def homework(
        self,
        session: SessionState,
        blueprint: LessonBlueprint,
        *,
        practice_preference: PracticePreference = "dual_track",
    ) -> dict:
        result = {"preference": practice_preference, "quick": None, "deep": None, "oral": None}
        if practice_preference in {"none", "practice_session"}:
            return result
        if practice_preference == "oral_teachback":
            result["oral"] = {
                "duration_minutes": 3,
                "prompt": (
                    f"录一段 3 分钟的口头复述，把「{session.topic}」的一条关键原理讲给完全不懂的人。"
                    "用自己的话说明它如何起作用，举两个自己的例子，其中一个说明它在什么条件下不成立。"
                ),
                "feynman_card": [
                    {"label": "大白话定义", "prompt": "不用术语套定义，一句话说清它是什么。"},
                    {"label": "生活类比", "prompt": "举一个自己的例子，并说明类比的对应关系。"},
                    {"label": "反例", "prompt": "说明一种不能照搬它的情况以及原因。"},
                ],
            }
            return result

        provider, model = self.registry.get_provider(ModelSlot.STRONG)
        anchor = _public_problem(await self._propose(session, blueprint, provider=provider, model=model))
        questions = [
            anchor,
            {"prompt": "基于第 1 题，只改变一个关键条件，写出新的判断和理由，说明哪一步推理仍然成立。"},
            {"prompt": "把第 1 题改用另一种表征（表格、图示或口头例子），给出可复核的对照结果。"},
            {"prompt": "构造一个原方法不适用的反例，再给出一个适用例。解释二者的分界，检查是否存在例外。"},
        ]
        result["quick"] = {"duration_minutes": 15, "problems": questions[:2]}
        result["deep"] = {"duration_minutes": 60, "problems": questions}
        return result
