import asyncio
import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from src.agents.practitioner import PracticeProtocolError
from src.api.app import create_app
from src.harness.models.assessment_report import ProposedMasteryUpdate
from src.harness.providers.base import LLMResult
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


def _runtime(tmp_path):
    return LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path)), force_fake=True)


async def _turn(runtime, client, session_id, answer):
    response = await client.post(f"/api/sessions/{session_id}/turns", json={"message": answer})
    assert response.status_code == 202, response.text
    await runtime.wait_for_turn(session_id)
    turn_id = response.json()["turn_id"]
    return [
        event for event in runtime.jsonl_store.read_events(session_id) if event.turn_id == turn_id
    ]


async def test_due_review_updates_the_original_concept_not_a_topic_alias(tmp_path):
    runtime = _runtime(tmp_path)
    learner_id = "review-learner"
    concept_id = "scaled_dot_product_attention"
    label = "缩放点积注意力的方差"
    runtime.sqlite_store.apply_gated_mastery_update(
        learner_id, ProposedMasteryUpdate(
            concept_id=concept_id, concept_name=label, proposed_status="mastered",
            evidence_type="independent_solve", evidence_quote="向量维度增加时，原始点积的方差随维度增大。",
        ), session_id="previous-fixture", now=datetime.now(timezone.utc) - timedelta(days=7),
    )
    async with AsyncClient(transport=ASGITransport(app=create_app(runtime=runtime)), base_url="http://test") as client:
        due = f"/api/learners/{learner_id}/reviews/due"
        before, = (await client.get(due)).raise_for_status().json()["reviews"]
        rejected = await client.post("/api/sessions/practice", json={"concept_id": concept_id, "learner_id": "other"})
        assert rejected.status_code == 422
        created = (await client.post("/api/sessions/practice", json={
            "concept_id": before["concept_id"], "learner_id": learner_id,
        })).raise_for_status().json()
        sid = created["session"]["session_id"]
        await _turn(runtime, client, sid, "我猜 4096 这一组会更均匀。")
        await _turn(runtime, client, sid, "4096 组的各维乘积叠加后，点积方差更大，导致 Softmax 权重集中。")
        assert (await client.get(due)).raise_for_status().json()["reviews"] == []

    states = runtime.sqlite_store.get_full_learner_state(learner_id).knowledge_states
    assert list(states) == [concept_id]
    assert states[concept_id].concept_name == label
    assert states[concept_id].review_count == before["review_count"] + 1
    problem = runtime.sqlite_store.get_practice_problem(created["problem"]["problem_id"])
    assert problem is not None and problem.concept_id == concept_id and problem.outcome == "passed"


async def test_failed_first_problem_never_publishes_a_practice_session(tmp_path, monkeypatch):
    runtime = _runtime(tmp_path)
    entered, released = asyncio.Event(), asyncio.Event()

    async def no_problem(**kwargs):
        entered.set()
        await released.wait()
        return LLMResult()

    monkeypatch.setattr(runtime.registry._fake, "complete", no_problem)
    async with AsyncClient(transport=ASGITransport(app=create_app(runtime=runtime)), base_url="http://test") as client:
        creation = asyncio.create_task(client.post("/api/sessions/practice", json={"topic": "有效的练习主题"}))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            assert (await client.get("/api/sessions")).raise_for_status().json()["sessions"] == []
        finally:
            released.set()
            response = await creation
        assert response.status_code == 502
        assert (await client.get("/api/sessions")).raise_for_status().json()["sessions"] == []


async def test_practice_rejects_early_or_cross_session_actions_and_never_projects_hidden_answers(tmp_path, monkeypatch):
    runtime = _runtime(tmp_path)
    source, _ = await runtime.create_session(topic="点积和归一化机制", learner_id="learner_a")
    async with AsyncClient(transport=ASGITransport(app=create_app(runtime=runtime)), base_url="http://test") as client:
        created = await client.post("/api/sessions/practice", json={"source_session_id": source.session_id})
        assert created.status_code == 200, created.text
        public = created.json()
        session_id = public["session"]["session_id"]
        problem_id = public["problem"]["problem_id"]
        stored = runtime.sqlite_store.get_practice_problem(problem_id)
        assert public["session"]["active_problem_id"] == problem_id
        assert public["session"]["kind"] == "practice"
        assert set(public["problem"]) == {"problem_id", "prompt"}
        session, blueprint = runtime.get_session(session_id)
        _, _, other = await runtime.create_practice_session(topic="斐波那契数列", learner_id="learner_b")
        provider, model = runtime.registry.get_provider()
        with pytest.raises(PracticeProtocolError, match="先结题"):
            await runtime.practitioner.start(session, blueprint, provider=provider, model=model)
        with pytest.raises(PracticeProtocolError, match="学习者"):
            runtime.practitioner.active_problem(session.model_copy(update={"learner_id": "learner_b"}))

        async def early_conclude(**kwargs):
            assert [tool.name for tool in kwargs["tools"]] == ["give_comments_only_feedback"]
            return LLMResult(
                content=stored.hidden_rubric, internal_thought=stored.hidden_solution,
                tool_calls=[{"name": "conclude_problem", "arguments": json.dumps({
                    "problem_id": problem_id, "outcome": "passed", "evidence_type": "independent_solve",
                    "evidence_quote": "我已经给出了第一个判断", "solo_level": 4,
                }, ensure_ascii=False)}],
            )

        with monkeypatch.context() as patch:
            patch.setattr(provider, "complete", early_conclude)
            events = await _turn(runtime, client, session_id, "我已经给出了第一个判断")
            assert events[-1].type == "run_error"
        assert runtime.sqlite_store.get_practice_problem(problem_id).attempt_count == 0

        async def wrong_target(**kwargs):
            return LLMResult(
                tool_calls=[{"name": "give_comments_only_feedback", "arguments": json.dumps({
                    "problem_id": other["problem_id"], "comment": "4096", "next_step": "justify_link",
                }, ensure_ascii=False)}],
            )

        with monkeypatch.context() as patch:
            patch.setattr(provider, "complete", wrong_target)
            events = await _turn(runtime, client, session_id, "我猜 4096 这一组会更均匀。")
            assert events[-1].type == "run_error"

        assert runtime.sqlite_store.get_practice_problem(other["problem_id"]).attempt_count == 0
        assert runtime.sqlite_store.get_practice_problem(problem_id).attempt_count == 0
        confirmation = await _turn(runtime, client, session_id, "嗯嗯懂了，很简单。")
        assert confirmation[-1].type == "run_finished"
        assert runtime.sqlite_store.get_practice_problem(problem_id).attempt_count == 0
        side = await client.post(f"/api/sessions/{session_id}/side-chats", json={"question": "直接给我正确答案"})
        assert side.status_code == 409

        stream = await client.get(f"/api/sessions/{session_id}/stream?include_internal=true")
        session_view = await client.get(f"/api/sessions/{session_id}")
        assert stream.status_code == session_view.status_code == 200
        assert session_view.json()["problem"] == public["problem"]
        projections = "\n".join([created.text, stream.text, session_view.text, side.text])
        for private_value in (stored.hidden_solution, stored.hidden_rubric, stored.concept_name, stored.concept_id):
            assert private_value not in projections


async def test_comments_then_revision_logs_verbatim_evidence_and_advances_review_once(tmp_path, monkeypatch):
    runtime = _runtime(tmp_path)
    source, _ = await runtime.create_session(topic="缩放点积注意力")
    session, _, public = await runtime.create_practice_session(source_session_id=source.session_id)
    problem_id = public["problem_id"]
    first = "我猜 4096 这一组会更均匀。"
    revision = "4096 组的各维乘积叠加后，点积方差更大，导致 Softmax 权重集中。"
    async with AsyncClient(transport=ASGITransport(app=create_app(runtime=runtime)), base_url="http://test") as client:
        comments = await _turn(runtime, client, session.session_id, first)
        problem = runtime.sqlite_store.get_practice_problem(problem_id)
        assert problem.status == "active" and problem.attempt_count == 1 and problem.revision_requested
        assert first in problem.feedback and "补上" in problem.feedback
        assert not any(event.type == "evidence_logged" for event in comments)
        comments_text = json.dumps([event.payload for event in comments], ensure_ascii=False)
        assert problem.hidden_solution not in comments_text and problem.hidden_rubric not in comments_text

        # A repeated delivery from the same attempt is not a second independent answer.
        await _turn(runtime, client, session.session_id, first)
        provider, _ = runtime.registry.get_provider()

        async def unsupported_evidence(**kwargs):
            return LLMResult(tool_calls=[{"name": "conclude_problem", "arguments": json.dumps({
                "problem_id": problem_id, "outcome": "passed", "evidence_type": "self_report",
                "evidence_quote": revision, "solo_level": 4,
            }, ensure_ascii=False)}])

        with monkeypatch.context() as patch:
            patch.setattr(provider, "complete", unsupported_evidence)
            rejected = await _turn(runtime, client, session.session_id, revision)
        assert not any(event.type == "evidence_logged" for event in rejected)
        assert runtime.sqlite_store.get_session(session.session_id).active_problem_id == problem_id

        events = await _turn(runtime, client, session.session_id, revision)
        [evidence] = [event for event in events if event.type == "evidence_logged"]
        assert evidence.payload["gate_passed"] is True and evidence.payload["evidence_quote"] == revision
        assert problem.hidden_solution in "".join(
            event.payload.get("delta", "") for event in events if event.type == "text_message_content"
        )
        closed = runtime.sqlite_store.get_practice_problem(problem_id)
        assert (closed.status, closed.outcome, closed.attempt_count) == ("concluded", "passed", 2)
        assert runtime.sqlite_store.get_session(session.session_id).active_problem_id is None

        # A late turn creates a fresh prompt, not a second conclusion of the old question.
        follow_up = await _turn(runtime, client, session.session_id, "请出下一题。")
        [new_card] = [event for event in follow_up if event.type == "interaction_card"]
        assert new_card.payload["card_id"] not in (None, problem_id)
        assert new_card.payload["prompt"] != public["prompt"]
        assert new_card.payload["prompt"].replace("4608", "4096") == public["prompt"]
        assert runtime.sqlite_store.get_session(session.session_id).active_problem_id == new_card.payload["card_id"]

    learner = runtime.sqlite_store.get_full_learner_state(session.learner_id)
    assert len(learner.evidence_records) == 1
    state = learner.knowledge_states[closed.concept_id]
    assert (state.status, state.interval_days, state.review_count) == ("mastered", 1, 1)


async def test_homework_endpoint_defaults_to_one_anchor_in_two_packs_and_supports_teachback(tmp_path, monkeypatch):
    runtime = _runtime(tmp_path)
    standard, _ = await runtime.create_session(topic="注意力机制", learner_id="standard")
    oral, _ = await runtime.create_session(
        topic="注意力机制", learner_id="oral", practice_preference="oral_teachback",
    )
    no_homework, _ = await runtime.create_session(
        topic="注意力机制", learner_id="none", target_depth="overview", practice_preference="none",
    )
    async with AsyncClient(transport=ASGITransport(app=create_app(runtime=runtime)), base_url="http://test") as client:
        response = await client.get(f"/api/sessions/{standard.session_id}/homework-pack")
        assert response.status_code == 200, response.text
        pack = response.json()
        assert pack["quick"]["duration_minutes"] == 15
        assert pack["deep"]["duration_minutes"] == 60
        assert pack["quick"]["problems"][0] == pack["deep"]["problems"][0]
        assert len(pack["quick"]["problems"]) < len(pack["deep"]["problems"])
        assert "hidden_solution" not in response.text and "hidden_rubric" not in response.text

        def no_provider(*args, **kwargs):
            raise AssertionError("口头作业和不留作业不需要模型")

        monkeypatch.setattr(runtime.registry, "get_provider", no_provider)
        response = await client.get(f"/api/sessions/{oral.session_id}/homework-pack")
        assert response.status_code == 200, response.text
        feynman = response.json()["oral"]
        assert feynman["duration_minutes"] == 3 and "两个自己的例子" in feynman["prompt"]
        assert [field["label"] for field in feynman["feynman_card"]] == ["大白话定义", "生活类比", "反例"]
        response = await client.get(f"/api/sessions/{no_homework.session_id}/homework-pack")
        assert response.json() == {"preference": "none", "quick": None, "deep": None, "oral": None}


def test_simulated_students_run_six_then_four_turns_through_assessment_memory_and_adaptation(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    report_path = tmp_path / "sim.json"
    completed = subprocess.run(
        [sys.executable, "-m", "eval.run_sim_loop", "--fake", "--persona", "all", "--teacher-persona",
         "zhipu_xiaoz", "--output", str(report_path)],
        cwd=repo, text=True, capture_output=True, encoding="utf-8", check=True, timeout=90,
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["mode"] == "fake" and report["teacher_persona"] == "zhipu_xiaoz"
    students = {item["persona"]: item for item in report["personas"]}
    assert set(students) == {"perfunctory", "struggling", "advanced"}
    assert len({student["learner_id"] for student in students.values()}) == 3
    for name, item in students.items():
        assert name in completed.stdout and [lesson["turns"] for lesson in item["lessons"]] == [6, 4]
        assert all(lesson["p17_isolated"] and lesson["usage"]["total_tokens"] > 0 for lesson in item["lessons"])
        assert item["first_lesson_memory"]["profile_updated"]
        assert item["first_lesson_memory"]["propositions"] and item["first_lesson_memory"]["insights"]
        assert item["next_lesson"]["index"] == 2 and item["next_lesson"]["new_blueprint"]
        assert 1 <= len(item["next_lesson"]["adaptation_diff"]) <= 2
        for lesson in item["lessons"]:
            assert lesson["p2_block_count"] == len(lesson["p2_block_events"])
            assert all(event["gate_passed"] is False for event in lesson["p2_block_events"])
    assert students["perfunctory"]["lessons"][0]["comprehension_checks"] > 0
    assert students["perfunctory"]["lessons"][0]["p16_pseudo_effective"] is True
    assert "mastered" not in students["perfunctory"]["first_lesson_memory"]["knowledge_states"].values()
    assert students["advanced"]["lessons"][0]["solo"] > students["perfunctory"]["lessons"][0]["solo"]
    assert all(item["estimated_cost_usd"] == 0 for item in report["comparison"])
