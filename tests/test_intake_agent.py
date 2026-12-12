"""Offline course-interview and designer handoff integration tests."""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from src.agents.designer import BlueprintCompilationError
from src.agents.intake import IntakeAgent, IntakeDecision, IntakeDecisionError
from src.harness.models.assessment_report import ProposedMasteryUpdate
from src.harness.providers.base import LLMProvider, LLMResult, ModelSlot
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


@pytest.fixture
def runtime(tmp_path: Path) -> LearningHarnessRuntime:
    return LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True)


async def test_interview_and_design_use_full_dialogue_real_excerpts_and_topic_memory(runtime, monkeypatch):
    learner_id = "student"
    course_id = "sess_new_course"
    runtime.sqlite_store.get_or_create_learner(learner_id)
    runtime.sqlite_store.apply_gated_mastery_update(
        learner_id,
        ProposedMasteryUpdate(
            concept_id="pca_covariance",
            concept_name="PCA covariance",
            proposed_status="mastered",
            evidence_type="explain_in_own_words",
            evidence_quote="Covariance tracks whether two centered variables vary together.",
            solo_level=4,
        ),
        session_id="sess_earlier",
    )
    runtime.sqlite_store.upsert_proposition(
        learner_id, statement="The Moon is tidally locked.", domain_tag="astronomy"
    )
    source_text = "PCA chooses the direction of maximum variance in centered data."
    doc = runtime.grounding.ingest_text(title="PCA 教程", text=source_text)
    history = [
        {"role": "user", "content": "我想学 PCA，已经会算协方差。"},
        {"role": "assistant", "content": "学完后你要在哪类数据上自己使用 PCA？"},
        {"role": "user", "content": "我想在二维样本上自己选主成分，并说明为什么先中心化。"},
    ]
    decision_payload = {
        "ready": True,
        "reply": "从已验证的协方差开始，基于 PCA 教程做二维样本。确认后开始备课。",
        "topic": "PCA",
        "goal": "独立选择二维样本主成分，解释为什么先中心化",
        "goal_evidence": "想在二维样本上自己选主成分，并说明为什么先中心化",
        "materials": "PCA 教程",
        "level": "已用自己的话解释协方差；从中心化和主成分选择开始",
        "target_depth": "apply",
        "scenario": "skill",
    }
    draft_calls = 0

    async def simulated_model(*, messages, **_kwargs):
        nonlocal draft_calls
        prompt = messages[0].content
        context = json.loads(messages[-1].content)
        assert f"[{doc.chunks[0].anchor_id}] {source_text}" in context["source_excerpts"]
        assert "- Verified mastered: PCA covariance" in context["learner_memory"]
        assert "astronomy" not in context["learner_memory"]
        assert "tidally locked" not in context["learner_memory"]
        if "OUTPUT_ROLE: COURSE_INTAKE" in prompt:
            draft_calls += 1
            assert context["history"] == (history[:1] if draft_calls == 1 else history)
            output = decision_payload
            if draft_calls == 1:
                output = dict(decision_payload, ready=False, reply=history[1]["content"], goal="", goal_evidence="")
        else:
            assert "## Confirmed intake handoff" in prompt
            assert decision_payload["goal"] in context["intake_brief"]
            assert decision_payload["level"] in context["intake_brief"]
            output = {
                "blueprint_id": "model_may_reuse_this_id",
                "contract": {"verification_rule": "自行估计主方向，并说明各维为何先减均值"},
                "stages": [
                    {
                        "stage_id": "center_samples",
                        "title": "用协方差理解样本中心化",
                        "objective": "用二维散点对照原点偏移和主方向不变性",
                        "bound_card_ids": ["MS_003"],
                        "exit_criteria": "能解释中心化排除平移对求主方向的影响",
                    }
                ],
            }
        return LLMResult(content=json.dumps(output, ensure_ascii=False), prompt_tokens=100, completion_tokens=50)

    monkeypatch.setattr(runtime.registry._fake, "complete", simulated_model)
    first = await runtime.interview_course(
        learner_id=learner_id, history=history[:1], source_doc_ids=[doc.doc_id], course_id=course_id
    )
    assert not first.ready
    assert first.reply == history[1]["content"]
    decision = await runtime.interview_course(
        learner_id=learner_id, history=history, source_doc_ids=[doc.doc_id], topic_hint=first.topic, course_id=course_id
    )
    assert decision.ready
    assert runtime.sqlite_store.list_sessions() == []
    session, blueprint = await runtime.create_session(
        topic=decision.topic,
        learner_id=learner_id,
        scenario=decision.scenario,
        target_depth=decision.target_depth,
        source_doc_ids=[doc.doc_id],
        intake_brief=f"{decision.goal}\n{decision.level}",
        session_id=course_id,
    )
    assert session.session_id == course_id
    assert blueprint.blueprint_id != "model_may_reuse_this_id"
    assert blueprint.scenario == "skill"
    assert blueprint.source_doc_ids == [doc.doc_id]
    assert blueprint.stages[0].stage_id == "center_samples"
    assert runtime.sqlite_store.get_session_usage_summary(course_id)["total_tokens"] == 450


@pytest.mark.parametrize(("incomplete_body", "stop_reason", "repair_hint"), [
    ('{"stages":[{"stage_id":"center_samples"', "length", "模型输出上限"),
    ("", None, "未返回课程蓝图正文"),
    (None, "end_turn", "course_plan"),
])
async def test_confirmed_preparation_repairs_an_incomplete_blueprint_once(
    runtime, monkeypatch, incomplete_body, stop_reason, repair_hint,
):
    calls = []
    source = runtime.grounding.ingest_text(
        title="PCA 教程", text="对样本各维减去均值，以免平移影响估计的主方向。"
    )
    goal = "能从二维样本估计主方向，并解释为什么先中心化"
    complete_blueprint = {
        "contract": {"verification_rule": "独立指出一组新散点的主方向并说明中心化的作用"},
        "stages": [{
            "stage_id": "center_samples",
            "title": "从二维散点估计主方向",
            "objective": goal,
            "target_concepts": ["pca_centering"],
            "bound_card_ids": ["MS_003"],
            "fallback_card_ids": ["MS_008"],
            "exit_criteria": "对新散点指出主方向并解释平移为何不应改变结果",
            "task_class": "center_samples",
        }],
    }

    if incomplete_body is None:
        incomplete_body = json.dumps({**complete_blueprint, "course_plan": {"milestones": []}})

    async def simulated_model(*, messages, **_kwargs):
        calls.append([message.model_dump() for message in messages])
        if len(calls) == 1:
            return LLMResult(
                content=incomplete_body, internal_thought="不应放入修复请求的上一轮内部内容" * 1600,
                prompt_tokens=20, completion_tokens=40, stop_reason=stop_reason,
            )
        return LLMResult(content=json.dumps(complete_blueprint, ensure_ascii=False), prompt_tokens=30, completion_tokens=10)

    monkeypatch.setattr(runtime.registry._fake, "complete", simulated_model)
    session, blueprint = await runtime.create_session(
        topic="PCA", scenario="skill", learner_id="student", intake_brief=goal, source_doc_ids=[source.doc_id],
    )

    first, repaired = calls
    assert repaired[1:] == first[1:]
    assert "只输出" in repaired[0]["content"] and "完整" in repaired[0]["content"]
    assert repair_hint in repaired[0]["content"]
    assert "不应放入修复请求的上一轮内部内容" not in json.dumps(repaired, ensure_ascii=False)
    assert len(runtime.sqlite_store.list_sessions()) == 1
    assert blueprint.source_doc_ids == [source.doc_id]
    assert blueprint.stages[0].objective == goal
    assert blueprint.stages[0].bound_card_ids == ["MS_003"]
    assert blueprint.contract.verification_rule == complete_blueprint["contract"]["verification_rule"]
    usage = runtime.sqlite_store.get_session_usage_summary(session.session_id)
    assert (usage["call_count"], usage["total_tokens"]) == (2, 100)
    recorded_attempts = [
        event.payload for event in runtime.jsonl_store.read_events(session.session_id)
        if event.payload.get("agent") == "designer"
    ]
    assert len(recorded_attempts) == 2
    assert recorded_attempts[0]["content"] == incomplete_body


async def test_bad_model_results_do_not_create_a_draft_lesson_but_legacy_fallback_remains(runtime, monkeypatch):
    designer_calls = 0

    async def invalid_output(*, messages, **_kwargs):
        nonlocal designer_calls
        if "OUTPUT_ROLE: DESIGNER_BLUEPRINT" in messages[0].content:
            designer_calls += 1
        return LLMResult(content="{}")

    monkeypatch.setattr(runtime.registry._fake, "complete", invalid_output)
    with pytest.raises(IntakeDecisionError):
        await runtime.interview_course(
            learner_id="student",
            history=[{"role": "user", "content": "我想从零学 PCA"}],
            source_doc_ids=[],
        )
    with pytest.raises(BlueprintCompilationError, match="蓝图未达到课程结构要求"):
        await runtime.create_session(topic="PCA", intake_brief="零基础，独立选主成分")
    assert designer_calls == 2
    assert runtime.sqlite_store.list_sessions() == []

    _, blueprint = await runtime.create_session(topic="PCA")
    assert designer_calls == 3
    assert blueprint.stages[0].stage_id == "stage_probe"


async def test_offline_interview_fixture_keeps_topic_in_new_blueprint(runtime):
    history = [{"role": "user", "content": "贝叶斯定理"}]
    draft = await runtime.interview_course(learner_id="student", history=history, source_doc_ids=[])
    assert not draft.ready
    history += [
        {"role": "assistant", "content": draft.reply},
        {"role": "user", "content": "能用医疗阳性率更新概率"},
    ]
    ready = await runtime.interview_course(learner_id="student", history=history, source_doc_ids=[])
    assert ready.ready and ready.materials == "无指定材料"
    _, blueprint = await runtime.create_session(
        topic=ready.topic,
        learner_id="student",
        display_name="新同学",
        scenario=ready.scenario,
        target_depth=ready.target_depth,
        intake_brief=ready.goal,
    )
    assert "贝叶斯定理" in blueprint.stages[0].objective
    assert runtime.sqlite_store.get_full_learner_state("student").profile.display_name == "新同学"

async def test_topic_and_attached_material_alone_cannot_support_ready_decision(runtime, monkeypatch):
    learner_id = "reader"
    runtime.sqlite_store.get_or_create_learner(learner_id)
    runtime.sqlite_store.apply_gated_mastery_update(
        learner_id,
        ProposedMasteryUpdate(
            concept_id="eigenvector_prerequisite",
            concept_name="特征向量先备：矩阵乘向量",
            proposed_status="mastered",
            evidence_type="explain_in_own_words",
            evidence_quote="矩阵乘向量可以看作把各列按向量坐标加权求和。",
            solo_level=4,
        ),
        session_id="sess_earlier",
    )
    doc = runtime.grounding.ingest_text(title="特征向量讲义", text="课后练习要求独立判断给定向量是否为特征向量。")
    first_message = "想学特征向量，材料就是这份讲义。"
    history = [{"role": "user", "content": first_message}]
    decision_payload = {
        "ready": True,
        "reply": "按你档案里一贯的理解后能应用，目标练到独立判断。",
        "topic": "特征向量",
        "goal": "独立判断给定向量是否为特征向量",
        "materials": doc.title,
        "level": "会用矩阵乘向量",
        "target_depth": "apply",
        "scenario": "exam",
        "goal_evidence": first_message,
    }

    async def simulated_model(*, messages, **_kwargs):
        context = json.loads(messages[-1].content)
        assert "target_depth=" not in context["learner_memory"]
        assert "Verified mastered: 特征向量先备：矩阵乘向量" in context["learner_memory"]
        return LLMResult(content=json.dumps(decision_payload, ensure_ascii=False))

    monkeypatch.setattr(runtime.registry._fake, "complete", simulated_model)
    pending = await runtime.interview_course(
        learner_id=learner_id, history=history, source_doc_ids=[doc.doc_id]
    )
    assert not pending.ready
    assert not pending.goal and not pending.goal_evidence
    assert "希望自己能做到什么" in pending.reply
    assert "档案" not in pending.reply

    expressed_goal = "能独立判断给定向量是否为特征向量"
    history += [{"role": "assistant", "content": pending.reply}, {"role": "user", "content": expressed_goal}]
    decision_payload["goal_evidence"] = expressed_goal
    ready = await runtime.interview_course(
        learner_id=learner_id, history=history, source_doc_ids=[doc.doc_id], topic_hint=pending.topic
    )
    assert ready.ready and ready.goal_evidence == expressed_goal


@pytest.fixture
def intake_context():
    return {
        "model_name": "offline-intake",
        "history": [{"role": "user", "content": "我想从零学 PCA，用二维样本独立选主成分。"}],
        "topic_hint": "PCA",
        "learner_background": "零基础",
        "learner_memory": "旧目标：推导 PCA 的证明",
        "source_excerpts": "PCA 讲义：先中心化，再比较投影方差。",
    }


@pytest.fixture
def intake_payload():
    return {
        "ready": True,
        "reply": "从二维样本开始，基于 PCA 讲义练习独立选主成分。确认后开始备课。",
        "topic": "PCA",
        "goal": "用二维样本独立选主成分",
        "goal_evidence": "用二维样本独立选主成分",
        "materials": "PCA 讲义",
        "level": "自述零基础，从二维投影示例开始",
        "target_depth": "apply",
        "scenario": "skill",
        "needs_web_research": False,
    }


@pytest.mark.parametrize(("bad_content", "stop_reason", "category"), [
    ("not JSON: private-output", None, "访谈输出不是完整的有效 JSON"),
    ('{"ready": true,', None, "访谈输出不是完整的有效 JSON"),
    ("", None, "访谈输出不是完整的有效 JSON"),
])
async def test_intake_repairs_json_once_with_original_context_and_accounts_for_both_results(
    intake_context, intake_payload, bad_content, stop_reason, category,
):
    first = LLMResult(
        content=bad_content, stop_reason=stop_reason, prompt_tokens=10, completion_tokens=20,
        raw_content="private-raw-output", internal_thought="private-reasoning",
    )
    second = LLMResult(
        content=json.dumps(intake_payload, ensure_ascii=False), prompt_tokens=30, completion_tokens=40,
        internal_thought="private-reasoning",
    )
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.side_effect = [first, second]
    recorded = []

    decision, pt, ct = await IntakeAgent().interview(provider=provider, on_result=recorded.append, **intake_context)

    assert decision.model_dump(mode="json") == intake_payload
    assert (pt, ct) == (40, 60)
    assert recorded == [first, second]
    assert provider.complete.await_count == 2
    original_call, repair_call = [call.kwargs for call in provider.complete.await_args_list]
    original, repaired = original_call["messages"], repair_call["messages"]
    assert repaired[1:] == original[1:]
    assert json.loads(original[1].content) == {key: value for key, value in intake_context.items() if key != "model_name"}
    assert len(repaired) == 2
    assert repaired[0].content.startswith(original[0].content)
    assert {key: value for key, value in repair_call.items() if key != "messages"} == {
        "model": "offline-intake", "slot": ModelSlot.STRONG, "temperature": 0.2,
    }
    repair_context = json.loads(repaired[0].content.rsplit("\n", 1)[1])
    assert repair_context == {
        "error_category": category, "field_paths": [], "expected_schema": IntakeDecision.model_json_schema(),
    }
    assert "private-" not in repaired[0].content
    assert "private-" not in decision.model_dump_json()


@pytest.mark.parametrize(("field", "value", "safe_path"), [
    ("ready", "true", "ready"),
    ("ready", None, "ready"),
    ("reply", None, "reply"),
    ("reply", "  ", "reply"),
    ("goal", None, "goal"),
    ("goal_evidence", None, "goal_evidence"),
    ("topic", "  ", "$"),
    ("goal", "", "$"),
    ("materials", "", "$"),
    ("level", "", "$"),
    ("target_depth", "private-invalid-value", "target_depth"),
    ("scenario", "private-invalid-value", "scenario"),
    ("needs_web_research", "false", "needs_web_research"),
    ("private-extra-field", "private-invalid-value", "$"),
])
async def test_intake_repairs_schema_without_coercing_or_echoing_invalid_values(
    intake_context, intake_payload, field, value, safe_path,
):
    invalid = {**intake_payload, field: value}
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.side_effect = [
        LLMResult(content=json.dumps(invalid)),
        LLMResult(content=json.dumps(intake_payload)),
    ]

    decision, _, _ = await IntakeAgent().interview(provider=provider, **intake_context)

    assert provider.complete.await_count == 2
    assert decision.model_dump(mode="json") == intake_payload
    repair_prompt = provider.complete.await_args_list[1].kwargs["messages"][0].content
    repair_context = json.loads(repair_prompt.rsplit("\n", 1)[1])
    assert repair_context["error_category"] == "访谈信息字段校验失败"
    assert repair_context["field_paths"] == [safe_path]
    assert "private-" not in repair_prompt


@pytest.mark.parametrize(("bad_content", "stop_reason", "category"), [
    ("private-output is not JSON", None, "有效 JSON"),
    ("null", None, "字段校验失败"),
    ('{"ready": "private-invalid-value", "private-extra-field": null}', None, "字段校验失败"),
])
async def test_intake_two_invalid_outputs_fail_with_safe_diagnostics_and_no_third_call(
    intake_context, bad_content, stop_reason, category,
):
    results = [
        LLMResult(content=bad_content, stop_reason=stop_reason, prompt_tokens=10, completion_tokens=20),
        LLMResult(content=bad_content, stop_reason=stop_reason, prompt_tokens=30, completion_tokens=40),
    ]
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.side_effect = results
    recorded = []

    with pytest.raises(IntakeDecisionError, match=category) as raised:
        await IntakeAgent().interview(provider=provider, on_result=recorded.append, **intake_context)

    assert provider.complete.await_count == 2
    assert recorded == results
    assert "自动修复未成功" in str(raised.value)
    assert "private-" not in str(raised.value)
    assert raised.value.__suppress_context__
    assert "private-" not in provider.complete.await_args_list[1].kwargs["messages"][0].content


@pytest.mark.parametrize(("stop_reason", "content"), [
    ("length", '{"ready": true,'),
    ("max_tokens", ""),
    ("model_context_window_exceeded", "{}"),
])
async def test_intake_truncation_never_spends_a_format_retry(intake_context, stop_reason, content):
    provider = AsyncMock(spec=LLMProvider)
    result = LLMResult(content=content, stop_reason=stop_reason, prompt_tokens=10, completion_tokens=20)
    provider.complete.return_value = result
    recorded = []

    with pytest.raises(IntakeDecisionError) as raised:
        await IntakeAgent().interview(provider=provider, on_result=recorded.append, **intake_context)

    assert raised.value.reason == "length"
    assert provider.complete.await_count == 1
    assert recorded == [result]


async def test_intake_reuses_validated_fields_and_sends_only_bounded_context(intake_context, intake_payload):
    previous = {key: value for key, value in intake_payload.items() if key not in ("ready", "reply")}
    history = [
        {"role": "user", "content": intake_payload["goal_evidence"]},
        *[{"role": "assistant", "content": "旧轮填充" * 1000} for _ in range(12)],
        {"role": "user", "content": "起点请从必要背景讲起。"},
    ]
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.return_value = LLMResult(content=json.dumps({
        "ready": True, "reply": "从背景开始。", "level": "必要背景",
    }))
    decision, _, _ = await IntakeAgent().interview(provider=provider, **(intake_context | {
        "history": history, "previous_brief": previous, "source_excerpts": "附件摘录" * 2000,
    }))
    sent = json.loads(provider.complete.await_args.kwargs["messages"][1].content)
    assert len(sent["source_excerpts"]) == 1600
    assert sent["history"] == history[-1:]
    assert "needs_web_research" not in sent["previous_brief"]
    assert decision.ready and decision.level == "必要背景" and decision.goal == intake_payload["goal"]


async def test_valid_intake_uses_one_call_and_preserves_usage(intake_context, intake_payload):
    result = LLMResult(content=json.dumps(intake_payload), prompt_tokens=11, completion_tokens=17)
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.return_value = result
    recorded = []

    decision, pt, ct = await IntakeAgent().interview(provider=provider, on_result=recorded.append, **intake_context)

    assert provider.complete.await_count == 1
    assert decision.model_dump(mode="json") == intake_payload
    assert (pt, ct) == (11, 17)
    assert recorded == [result]


@pytest.mark.parametrize("second_turn", [False, True])
async def test_exam_intake_keeps_contiguous_student_goal_instead_of_reasking(
    intake_context, intake_payload, second_turn,
):
    first = "我想在15分钟内学会高考数学的条件概率，老是把 P(A|B) 和 P(B|A) 弄反。会算分数和集合，没学过贝叶斯。希望学完能独立做一道抽签题。"
    second = "学完我能独立解决一道不放回的抽签题，自己判断哪个事件该作分母。不需要额外资料。"
    history = [{"role": "user", "content": first}]
    stitched = "我想在15分钟内学会高考数学的条件概率……希望学完能独立做一道抽签题。"
    expected = "希望学完能独立做一道抽签题。"
    if second_turn:
        history.extend([
            {"role": "assistant", "content": "学完希望能做到什么？"},
            {"role": "user", "content": second},
        ])
        stitched += second
        expected = "学完我能独立解决一道不放回的抽签题，自己判断哪个事件该作分母。"
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.return_value = LLMResult(content=json.dumps({
        **intake_payload, "topic": "高考数学：条件概率", "goal": "独立解决抽签题", "scenario": "exam",
        "reply": "用一道抽签题练条件概率，从定义开始。确认后开始备课。", "goal_evidence": stitched,
    }))
    decision, _, _ = await IntakeAgent().interview(
        provider=provider, **(intake_context | {"history": history}),
    )

    assert decision.ready and decision.scenario == "exam"
    assert decision.goal_evidence == expected
    assert provider.complete.await_count == 1


@pytest.mark.parametrize(("course_depth", "expected"), [(None, "overview"), ("mastery", "mastery")])
async def test_intake_depth_uses_profile_only_when_course_does_not_specify_depth(
    intake_context, intake_payload, course_depth, expected,
):
    output = dict(intake_payload)
    if course_depth is None:
        output.pop("target_depth")
    else:
        output["target_depth"] = course_depth
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.return_value = LLMResult(content=json.dumps(output))

    decision, _, _ = await IntakeAgent().interview(provider=provider, default_target_depth="overview", **intake_context)

    sent = json.loads(provider.complete.await_args.kwargs["messages"][-1].content)
    assert sent["default_target_depth"] == "overview"
    assert decision.ready and decision.target_depth == expected


@pytest.mark.parametrize("repair_first", [False, True])
@pytest.mark.parametrize("quote", ["", "推导 PCA 的证明", "想学 PCA，材料是这份讲义。", "希望独立选主成分吗？"])
async def test_intake_goal_evidence_gate_still_applies_after_repair(
    intake_context, intake_payload, repair_first, quote,
):
    context = {
        **intake_context,
        "history": [
            {"role": "assistant", "content": "希望独立选主成分吗？"},
            {"role": "user", "content": "想学 PCA，材料是这份讲义。"},
        ],
    }
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.side_effect = ([LLMResult(content="{}")] if repair_first else []) + [
        LLMResult(content=json.dumps({**intake_payload, "goal_evidence": quote})),
    ]

    decision, _, _ = await IntakeAgent().interview(provider=provider, **context)

    assert provider.complete.await_count == (2 if repair_first else 1)
    assert not decision.ready
    assert decision.goal == decision.goal_evidence == ""
    assert "希望自己能做到什么" in decision.reply


@pytest.mark.parametrize("repair_first", [False, True])
@pytest.mark.parametrize("error_type", [TimeoutError, ConnectionError, ValueError])
async def test_intake_does_not_retry_provider_errors(intake_context, repair_first, error_type):
    completed = [LLMResult(content="{}", prompt_tokens=10, completion_tokens=20)] if repair_first else []
    error = error_type("provider request failed")
    provider = AsyncMock(spec=LLMProvider)
    provider.complete.side_effect = [*completed, error]
    recorded = []

    with pytest.raises(error_type) as raised:
        await IntakeAgent().interview(provider=provider, on_result=recorded.append, **intake_context)

    assert raised.value is error
    assert provider.complete.await_count == (2 if repair_first else 1)
    assert recorded == completed


async def test_repaired_intake_records_both_outputs_and_total_usage_without_creating_lesson(
    runtime, monkeypatch, intake_context, intake_payload,
):
    results = [
        LLMResult(content="{}", prompt_tokens=10, completion_tokens=20),
        LLMResult(content=json.dumps(intake_payload), prompt_tokens=30, completion_tokens=40),
    ]
    complete = AsyncMock(side_effect=results)
    monkeypatch.setattr(runtime.registry._fake, "complete", complete)
    course_id = "sess_repaired_intake"

    decision = await runtime.interview_course(
        learner_id="student", history=intake_context["history"], source_doc_ids=[], course_id=course_id,
    )

    assert decision.ready
    assert complete.await_count == 2
    assert runtime.sqlite_store.list_sessions() == []
    assert runtime.sqlite_store.get_session_usage_summary(course_id)["total_tokens"] == 100
    recorded = [
        event.payload for event in runtime.jsonl_store.read_events(course_id)
        if event.payload.get("agent") == "intake"
    ]
    assert [event["content"] for event in recorded] == [result.content for result in results]
