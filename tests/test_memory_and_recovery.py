"""Integration coverage for startup recovery, live prompts, and cross-session memory."""

import asyncio
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.harness.models.assessment_report import ProposedMasteryUpdate
from src.harness.models.session import CanonicalMessage, JobRecord, UsageRecord
from src.harness.projection import format_learner_memory_compact
from src.harness.providers.base import LLMResult, ModelSlot
from src.harness.providers.registry import HarnessSettings, ProviderRegistry
from src.harness.runtime import LearningHarnessRuntime
from src.harness.storage.sqlite_store import SQLiteStore


def test_startup_recovers_unfinished_jobs(tmp_path: Path) -> None:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True)
    previous = LearningHarnessRuntime(settings=settings)
    session, _ = asyncio.run(previous.create_session(topic="Attention"))
    sid = session.session_id
    for job_id, kind, status in (
        ("assess_queued", "assess", "queued"),
        ("memory_running", "consolidate_memory", "running"),
        ("index_queued", "grounding_index", "queued"),
        ("assess_completed", "assess", "completed"),
    ):
        previous.sqlite_store.save_job(
            JobRecord(job_id=job_id, session_id=sid, job_type=kind, status=status)
        )

    restarted = LearningHarnessRuntime(settings=settings)
    with TestClient(create_app(runtime=restarted)) as client:
        assert client.portal is not None
        assess = client.portal.call(restarted.jobs.await_job, "assess_queued")
        memory = client.portal.call(restarted.jobs.await_job, "memory_running")

    assert assess is not None and assess.status == "completed" and assess.delivered
    assert memory is not None and memory.status == "completed" and memory.delivered
    assert assess.result is not None
    reports = restarted.sqlite_store.list_assessment_reports(sid)
    assert [report.report_id for report in reports] == [assess.result["report_id"]]
    assert [job.job_id for job in restarted.sqlite_store.list_incomplete_jobs()] == ["index_queued"]


async def test_teacher_prompt_override_is_live_and_usage_uses_model_prices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LH_DATA_DIR", str(data_dir))
    monkeypatch.delenv("LH_MODEL_PRICES_USD_PER_MTOK", raising=False)
    runtime = LearningHarnessRuntime(settings=HarnessSettings(fake_provider=True, _env_file=None))
    session, _ = await runtime.create_session(topic="Attention")
    provider = runtime.registry._fake
    fake_stream = provider.stream
    system_prompts: list[str] = []

    async def capture_stream(**kwargs):
        system_prompts.append(kwargs["messages"][0].content)
        async for delta in fake_stream(**kwargs):
            yield delta

    monkeypatch.setattr(provider, "stream", capture_stream)
    monkeypatch.setattr(runtime.registry, "get_provider", lambda slot: (provider, "gpt-4o-mini"))
    prompt_file = data_dir / "prompts" / "teacher.md"
    prompt_file.parent.mkdir()
    turn_ids = []
    for prompt_text in ("先做直觉预测", "换一个具体例子"):
        prompt_file.write_text(prompt_text, encoding="utf-8")
        turn_ids.append(await runtime.submit_turn(session.session_id, "请继续"))
        await runtime.wait_for_turn(session.session_id)

    assert [prompt.split("\n", 1)[0] for prompt in system_prompts] == ["先做直觉预测", "换一个具体例子"]
    with sqlite3.connect(runtime.sqlite_store.db_path) as conn:
        records = [
            UsageRecord.model_validate_json(row[0])
            for row in conn.execute("SELECT data_json FROM usage_ledger")
        ]
    teacher_records = {record.turn_id: record for record in records if record.agent_name == "teacher"}
    assert set(teacher_records) == set(turn_ids)
    for record in teacher_records.values():
        assert (record.prompt_tokens, record.completion_tokens) == (200, 95)
        assert record.estimated_cost_usd == pytest.approx(0.000087)

    env_file = tmp_path / "pricing.env"
    env_file.write_text('LH_MODEL_PRICES_USD_PER_MTOK={"gpt-4o-mini":[1.0,2.0]}\n', encoding="utf-8")
    registry = ProviderRegistry(HarnessSettings(_env_file=env_file))
    assert registry.estimate_cost_usd("gpt-4o-mini", 200, 95) == pytest.approx(0.00039)
    assert registry.estimate_cost_usd("unlisted-model", 200, 95) == 0.0


@pytest.mark.parametrize("warmup_reviewed", [False, True])
async def test_later_independent_answer_resolves_a_misconception_without_rewriting_its_quote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, warmup_reviewed: bool,
) -> None:
    runtime = LearningHarnessRuntime(
        settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True,
    )
    wrong = "那方差是18，标准差是6"
    correct = "换成米到厘米，标准差乘100，方差乘一万"
    repair = "因为 Y-E(Y)=3(X-E(X))，50被均值里的50抵消了，换成a倍再加b，方差就乘a²"
    unsupported = "平移会改变方差"
    first, _ = await runtime.create_session(topic="方差缩放")
    provider = runtime.registry._fake
    complete = provider.complete
    updates = []

    async def respond(**kwargs):
        if "OUTPUT_ROLE: ISOLATED_ASSESSOR" not in kwargs["messages"][0].content:
            return await complete(**kwargs)
        return LLMResult(content=json.dumps({
            "tone_score": 4, "structure_score": 4, "proposed_mastery_updates": updates,
            "directive": {"action": "让学生解释平方因子", "trigger_condition": "下次应用前", "acceptance_check": "独立解释"},
        }))

    async def assess(session, *answers, reviewed=False):
        for turn_id, answer in enumerate(answers):
            runtime.jsonl_store.append_message(CanonicalMessage(
                message_id=f"message-{turn_id}", session_id=session.session_id, turn_id=f"turn-{turn_id}",
                role="user" if answer != unsupported else "assistant", content=answer,
            ))
        if reviewed:
            runtime.sqlite_store.record_review_outcome(session.learner_id, "variance_scaling", True)
            runtime._append_event(session.session_id, "turn-0", "internal_thought", {
                "kind": "review_outcome", "concept_id": "variance_scaling", "answer_quote": repair, "passed": True,
            })
        job = runtime.jobs.submit_assessment(session.session_id)
        finished = await runtime.jobs.await_job(job.job_id)
        assert finished is not None and finished.status == "completed", finished
        return runtime.sqlite_store.get_full_learner_state(first.learner_id)

    monkeypatch.setattr(provider, "complete", respond)
    scaling = {"concept_id": "variance_scaling", "concept_name": "缩放平方律", "evidence_type": "transfer_task"}
    updates = [
        {**scaling, "proposed_status": "tentative", "evidence_quote": correct,
         "misconception_detected": f"只把方差翻倍：『{wrong}』"},
        {**scaling, "concept_id": "variance_shift", "concept_name": "方差平移", "proposed_status": "tentative",
         "evidence_quote": correct, "misconception_detected": f"错误地认为“{unsupported}”"},
    ]
    before = await assess(first, f"{wrong}，对吗？", f"{correct}。", unsupported)
    mistakes = {item.concept_id: item for item in before.misconceptions}
    scaling_mistake = mistakes["variance_scaling"]
    assert not scaling_mistake.resolved and scaling_mistake.evidence_quote == wrong
    assert mistakes["variance_shift"].evidence_quote == ""  # The tutor's words are not the student's evidence.
    assert before.knowledge_states["variance_scaling"].status == "tentative"
    assert any(item.evidence_quote == correct for item in before.evidence_records)

    second, _ = await runtime.create_session(topic="方差缩放练习")
    updates = [{**scaling, "proposed_status": "mastered", "evidence_quote": repair, "solo_level": 5}]
    after = await assess(second, f"{repair}。", reviewed=warmup_reviewed)
    repaired = next(item for item in after.misconceptions if item.misconception_id == scaling_mistake.misconception_id)
    assert repaired.resolved and repaired.resolved_at is not None
    assert (repaired.evidence_quote, repaired.description) == (wrong, scaling_mistake.description)
    assert next(item for item in after.misconceptions if item.concept_id == "variance_shift") == mistakes["variance_shift"]
    state = after.knowledge_states["variance_scaling"]
    assert (state.status, state.solo_level, state.interval_days) == ("mastered", 5, 3)


async def test_consolidation_merges_then_supersedes_and_ranks_by_decayed_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True))
    learner_id = "learner"
    store = runtime.sqlite_store
    original = store.add_user_insight(
        learner_id, category="preference", summary="Likes examples", evidence_quote="I like examples", confidence=0.7,
    )
    deleted = store.add_user_insight(
        learner_id, category="preference", summary="Unrelated deleted preference", evidence_quote="Old quote",
    )
    store.delete_user_insight(learner_id, deleted.insight_id)

    merge_quote = "I still prefer worked examples before the formula."
    change_quote = "For this topic, I now prefer the formula before examples."
    merged_summary = "Prefers worked examples before formulas"
    operations = [
        [
            dict(op="merge", insight_id=original.insight_id, category="preference",
                 summary=merged_summary, evidence_quote=merge_quote, confidence=0.65),
            dict(op="add", category="cognitive_style", summary=merged_summary.upper(), evidence_quote=merge_quote),
        ],
        [
            dict(op="supersede", insight_id=original.insight_id, category="preference",
                 summary="Now prefers formulas before examples", evidence_quote=change_quote),
        ],
    ]
    calls = 0

    async def respond(*, messages, **kwargs):
        nonlocal calls
        assert "OUTPUT_ROLE: MEMORY_CONSOLIDATOR" in messages[0].content
        insights = next(m.content for m in messages if m.content.startswith("Current L4 insights: "))
        snapshot = json.loads(insights.removeprefix("Current L4 insights: "))
        transcript = next(m.content for m in messages if m.role == "user" and m.content.startswith("USER: "))
        expected_summary, evidence = [(original.summary, merge_quote), (merged_summary, change_quote)][calls]
        assert snapshot == [{"insight_id": original.insight_id, "summary": expected_summary}]
        assert f"USER: {evidence}" in transcript
        result = LLMResult(content=json.dumps({"insights": operations[calls]}))
        calls += 1
        return result

    normal_provider = runtime.registry.get_provider
    memory_provider = SimpleNamespace(provider_name="fake", complete=respond)
    monkeypatch.setattr(
        runtime.registry, "get_provider",
        lambda slot: (memory_provider, "fake-cheap") if slot == ModelSlot.CHEAP else normal_provider(slot),
    )

    for index, quote in enumerate((merge_quote, change_quote)):
        session, _ = await runtime.create_session(topic="Attention", learner_id=learner_id)
        await runtime.submit_turn(session.session_id, quote)
        await runtime.wait_for_turn(session.session_id)
        job = runtime.jobs.submit_memory_consolidation(session.session_id)
        finished = await runtime.jobs.await_job(job.job_id)
        assert finished is not None
        assert finished.status == "completed", finished.error
        assert finished.result is not None
        active = store.list_user_insights(learner_id)
        assert len(active) == 1
        if index == 0:
            assert active[0].insight_id == original.insight_id and active[0].summary == merged_summary
            assert active[0].confidence > original.confidence
            assert finished.result["insights_added"] == 0
        else:
            assert active[0].insight_id != original.insight_id
            assert active[0].summary == "Now prefers formulas before examples"
            assert finished.result["insights_added"] == 1
            archived = {item.insight_id: item for item in store.list_user_insights(learner_id, include_deleted=True)}
            assert archived[original.insight_id].deleted

    def rank_fixture(summary: str, confidence: float, *, pinned: bool = False):
        return store.add_user_insight(
            learner_id, category="preference", summary=summary, evidence_quote=summary,
            confidence=confidence, pinned=pinned,
        )

    old_pin = rank_fixture("Old pin", 0.6, pinned=True)
    new_pin = rank_fixture("New pin", 0.2, pinned=True)
    old_unpinned = rank_fixture("Old insight", 0.95)
    new_unpinned = rank_fixture("New insight", 0.4)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE user_insights SET updated_at = '2000-01-01T00:00:00+00:00' WHERE insight_id IN (?, ?)",
            (old_pin.insight_id, old_unpinned.insight_id),
        )
    ranked = store.get_full_learner_state(learner_id).user_insights
    assert [item.insight_id for item in ranked[:2]] == [old_pin.insight_id, new_pin.insight_id]
    positions = {item.insight_id: index for index, item in enumerate(ranked)}
    assert positions[new_unpinned.insight_id] < positions[old_unpinned.insight_id]
    assert ranked[positions[old_unpinned.insight_id]].confidence == 0.95


@pytest.mark.parametrize(("output", "expected_status"), [
    ("not valid JSON: secret-fixture-value", "failed"),
    ('{"insights": "secret-fixture-value"}', "failed"),
    ('{"background_addition": "must not be applied", "insights": [{"confidence": "secret-fixture-value"}]}', "failed"),
    ("[]", "failed"),
    ("{}", "completed"),
    ('{"background_addition": "Studied calculus"}', "completed"),
])
async def test_memory_parse_failure_is_persisted_and_retryable_without_changing_old_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog, output: str, expected_status: str,
) -> None:
    runtime = LearningHarnessRuntime(
        settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True,
    )
    session, _ = await runtime.create_session(topic="Memory integrity")
    store = runtime.sqlite_store
    store.update_profile(session.learner_id, {"background": "Existing background", "style_notes": ["Use diagrams"]})
    store.add_user_insight(
        session.learner_id, category="preference", summary="Likes diagrams", evidence_quote="Draw it first",
    )
    store.upsert_proposition(session.learner_id, statement="Existing supported proposition")
    runtime.jsonl_store.append_message(CanonicalMessage(
        message_id="memory-answer", session_id=session.session_id, turn_id="memory-turn", role="user",
        content="I have studied calculus and prefer diagrams.",
    ))
    before = store.get_full_learner_state(session.learner_id)

    async def respond(**_):
        return LLMResult(content=output)

    monkeypatch.setattr(runtime.registry._fake, "complete", respond)
    job = runtime.jobs.submit_memory_consolidation(session.session_id)
    finished = await runtime.jobs.await_job(job.job_id)
    assert finished is not None and finished.status == expected_status
    reopened = SQLiteStore(store.db_path)
    assert reopened.get_job(job.job_id) == finished
    assert reopened.list_incomplete_jobs() == []
    after = reopened.get_full_learner_state(session.learner_id)
    if expected_status == "failed":
        assert finished.error == "Memory consolidation returned invalid JSON or schema."
        assert finished.result is None and not finished.delivered
        assert reopened.find_unconsolidated_session(session.learner_id) == session.session_id
        assert after.model_dump(exclude={"updated_at"}) == before.model_dump(exclude={"updated_at"})
        assert not any(e.type == "memory_updated" for e in runtime.jsonl_store.read_events(session.session_id))
    else:
        assert finished.error is None and finished.delivered
        assert finished.result == {"propositions_added": 0, "insights_added": 0}
        assert reopened.find_unconsolidated_session(session.learner_id) is None
        if output == "{}":
            assert after.model_dump(exclude={"updated_at"}) == before.model_dump(exclude={"updated_at"})
        else:
            assert after.profile.background == "Existing background；Studied calculus"
            assert after.user_insights == before.user_insights
            assert after.proposition_graph == before.proposition_graph
    assert "secret-fixture-value" not in finished.model_dump_json()
    assert "secret-fixture-value" not in caplog.text


def test_topic_recall_filters_mixed_subjects_and_respects_char_budget(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "memory.db")
    learner_id = "learner"
    for concept_id, name in (("ancient_rome", "罗马史"), ("matrix_rank", "矩阵秩")):
        store.apply_gated_mastery_update(
            learner_id,
            ProposedMasteryUpdate(
                concept_id=concept_id, concept_name=name, proposed_status="tentative",
                evidence_type="recall", evidence_quote=name,
            ),
            session_id="prior_lesson",
        )
    store.upsert_proposition(learner_id, statement="秩等于列空间的维数", domain_tag="矩阵")
    store.upsert_proposition(learner_id, statement="元老院有长期影响", domain_tag="罗马史")
    for category, summary, pinned in (
        ("interest_topic", "Prefer maps for 罗马史", False),
        ("preference", "矩阵例题有帮助", False),
        ("preference", "先给一个例子", True),
    ):
        store.add_user_insight(
            learner_id, category=category, summary=summary, evidence_quote=summary, pinned=pinned,
        )
    learner = store.get_full_learner_state(learner_id)

    prompt_memory = format_learner_memory_compact(learner, topic="矩阵秩入门", max_chars=230)
    for wanted in ("矩阵秩", "秩等于列空间的维数", "矩阵例题有帮助", "先给一个例子"):
        assert wanted in prompt_memory
    assert "罗马史" not in prompt_memory and "元老院" not in prompt_memory
    assert len(prompt_memory) <= 230

    tight_memory = format_learner_memory_compact(learner, topic="矩阵秩入门", max_chars=120)
    assert "先给一个例子" in tight_memory
    assert len(tight_memory) <= 120
