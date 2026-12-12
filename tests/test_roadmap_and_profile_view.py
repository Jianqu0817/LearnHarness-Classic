"""Read-only, learner-facing projections for the course roadmap and profile."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.harness.kb_loader import CardIndexEntry, PedagogyKBLoader
from src.harness.models.assessment_report import ProposedMasteryUpdate, RevisionDirective
from src.harness.models.learner_state import (
    EvidenceRecord, KnowledgeConceptState, LearnerProfile, LearnerState, MisconceptionRecord, UserInsight,
)
from src.harness.models.lesson_blueprint import LessonBlueprint, StageSpec
from src.harness.models.session import SessionState
from src.harness.projection import active_profile_factors, teaching_roadmap_telemetry
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime
from src.harness.state_machine import HINT_LADDER_NAMES


def test_roadmap_telemetry_uses_only_current_stage_card_index_metadata(monkeypatch):
    loader = PedagogyKBLoader()
    entries = [
        CardIndexEntry(card_id="MS_001", path="never-read", title="检验前提", category="micro_skills"),
        CardIndexEntry(card_id="MS_002", path="never-read", title="降低认知负荷", category="micro_skills"),
    ]
    monkeypatch.setattr(loader, "get_index", lambda: entries)

    def forbid_card_reads(*args, **kwargs):
        raise AssertionError("the roadmap must not read pedagogy card bodies")

    monkeypatch.setattr(loader, "load_cards", forbid_card_reads)
    blueprint = LessonBlueprint(blueprint_id="test-blueprint", topic="缩放点积注意力", stages=[
        StageSpec(stage_id="first", title="第一环节", objective="提出问题", exit_criteria="复述问题"),
        StageSpec(stage_id="current", title="当前环节", objective="解释缩放", exit_criteria="比较变化",
                  bound_card_ids=["MS_001"], fallback_card_ids=["MS_002"]),
    ])
    session = SessionState(session_id="test", blueprint_id=blueprint.blueprint_id, learner_id="test",
                           topic=blueprint.topic, current_stage_index=1, hint_level=4, using_fallback_card=True,
                           needs_macro_replan=True, macro_replan_reason="换个例子<think>private-macro</think>")
    directive = {
        "target_role": "teacher", "action": "比较一个反例（MS_002）",
        "trigger_condition": "<internal>private-trigger</internal>比较时",
        "acceptance_check": "解释差别", "session_id": "must-not-project",
    }
    view = teaching_roadmap_telemetry(session, blueprint, loader, directive)
    assert view == {
        "hint_level": 4, "hint_level_name": HINT_LADDER_NAMES[4],
        "using_fallback_card": True, "needs_macro_replan": True, "macro_replan_reason": "换个例子",
        "active_directive": {"target_role": "teacher", "action": "比较一个反例",
                             "trigger_condition": "比较时", "acceptance_check": "解释差别"},
        "active_strategies": [{"title": "降低认知负荷", "category": "micro_skills"}],
    }
    normal = teaching_roadmap_telemetry(session.model_copy(update={"using_fallback_card": False}), blueprint, loader)
    assert normal["active_strategies"] == [{"title": "检验前提", "category": "micro_skills"}]


def test_active_profile_prioritizes_topic_matches_fills_recent_and_excludes_self_reports():
    now = datetime.now(timezone.utc)
    concept_states = {
        "dot_attention": KnowledgeConceptState(concept_id="dot_attention", concept_name="注意力<internal>private-name</internal>",
                                               status="tentative", solo_level=2, evidence_ids=["ev_dot_attention"],
                                               last_assessed_at=now - timedelta(days=10)),
        "unseen": KnowledgeConceptState(concept_id="unseen", concept_name="注意力", last_assessed_at=now),
        **{str(i): KnowledgeConceptState(concept_id=str(i), concept_name=f"Recency concept {i}", status="mastered",
                                        solo_level=4, evidence_ids=[f"ev_{i}"],
                                        last_assessed_at=now - timedelta(days=i)) for i in range(6)},
    }
    misconceptions = [
        MisconceptionRecord(misconception_id="other", concept_id="3", description="没有除以基数", evidence_quote="不相关"),
        MisconceptionRecord(misconception_id="active", concept_id="dot_attention", description="混淆查询与键<think>private</think>",
                            evidence_quote="私有摘录", first_seen_at=now - timedelta(days=2)),
        MisconceptionRecord(misconception_id="fixed", concept_id="dot_attention", description="已经解决",
                            evidence_quote="修复记录", resolved=True),
    ]
    learner = LearnerState(
        profile=LearnerProfile(learner_id="test", display_name="小林<think>private-name</think>",
                               interests=["摄影（MS_001）"], self_reported_knowledge=[{"domain": "我自述会全部"}]),
        knowledge_states=concept_states, misconceptions=misconceptions,
        evidence_records=[
            EvidenceRecord(evidence_id=f"ev_{concept_id}", concept_id=concept_id, evidence_type="explain_in_own_words",
                           evidence_quote="比较两个输出才能看出变化。", session_id="older")
            for concept_id in ("dot_attention", *map(str, range(6)))
        ],
        user_insights=[
            UserInsight(insight_id="pin", category="preference", summary="先看图<think>private-pin</think>",
                        evidence_quote="重复提过", pinned=True),
            UserInsight(insight_id="deleted", category="preference", summary="已删除",
                        evidence_quote="旧摘录", pinned=True, deleted=True),
        ],
    )
    result = active_profile_factors(learner, "注意力教程")
    assert result["display_name"] == "小林" and result["interests"] == ["摄影"]
    assert [item["concept_id"] for item in result["matched_concepts"]] == ["dot_attention", "0", "1", "2", "3"]
    assert result["matched_concepts"][0] == {"concept_id": "dot_attention", "concept_name": "注意力",
                                             "status": "tentative", "solo_level": 2}
    assert result["active_misconceptions"] == [
        {"misconception_id": "active", "description": "混淆查询与键"},
        {"misconception_id": "other", "description": "没有除以基数"},
    ]
    assert result["pinned_insights"] == [{"insight_id": "pin", "category": "preference", "summary": "先看图"}]
    assert "我自述会全部" not in str(result)


def test_roadmap_and_memory_agree_on_classroom_evidence_and_keep_live_mode_separate(tmp_path):
    runtime = LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True)
    with TestClient(create_app(runtime=runtime)) as client:
        learner_id = "test"
        created = client.post("/api/sessions", json={"topic": "注意力", "learner_id": learner_id})
        assert created.status_code == 200
        session_id = created.json()["session"]["session_id"]
        runtime.sqlite_store.update_profile(learner_id, {"target_depth": "overview", "preferred_control_mode": "self_directed"})
        updated = client.patch(f"/api/sessions/{session_id}/mode", json={"control_mode": "hybrid"})
        assert updated.status_code == 200

        for concept_id, evidence_type, quote, expected in (
            ("self_only", "self_report", "这部分注意力我已经完全弄懂了。", False),
            ("missing_quote", "recall", "", False),
            ("hidden_quote", "explain_in_own_words", "<think>不应显示的摘录</think>", False),
            ("non_answer", "recall", "我懂了。", False),
            ("actual_recall", "recall", "键和值来自同一个输入。", True),
        ):
            decision, _ = runtime.sqlite_store.apply_gated_mastery_update(learner_id, ProposedMasteryUpdate(
                concept_id=concept_id, concept_name=f"注意力-{concept_id}", proposed_status="tentative" if evidence_type != "self_report" else "mastered",
                evidence_type=evidence_type, evidence_quote=quote,
            ), session_id=session_id)
            assert decision.final_status == "tentative"
            memory = client.get(f"/api/learners/{learner_id}/memory").json()
            record = next(record for record in memory["evidence_records"] if record["concept_id"] == concept_id)
            assert record["is_classroom_evidence"] is expected

        view = client.get(f"/api/sessions/{session_id}").json()
        assert view["blueprint"]["contract"]["target_depth"] == "apply"
        assert view["session"]["control_mode"] == "hybrid"
        assert view["active_profile"]["target_depth"] == "overview"
        assert view["active_profile"]["preferred_control_mode"] == "self_directed"
        assert [item["concept_id"] for item in view["active_profile"]["matched_concepts"]] == ["actual_recall"]


def test_session_roadmap_and_memory_endpoints_keep_internal_and_practice_text_private(tmp_path):
    runtime = LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True)
    with TestClient(create_app(runtime=runtime)) as client:
        created = client.post("/api/sessions", json={"topic": "注意力", "learner_id": "test"}).json()
        session_id = created["session"]["session_id"]
        session, blueprint = runtime.get_session(session_id)
        session.macro_replan_reason = "需要调整<think>secret-macro</think>"
        runtime.sqlite_store.save_session(session)
        blueprint.override_reason = "换顺序<think>secret-blueprint</think>"
        blueprint.stages[0].target_concepts = ["目标（MS_001）"]
        runtime.sqlite_store.save_blueprint(blueprint, session_id=session_id)
        plan = runtime.sqlite_store.get_course_plan(blueprint.plan_id)
        plan.rationale = "按课后表现规划<internal>secret-plan</internal>"
        runtime.sqlite_store.save_course_plan(plan)
        runtime.sqlite_store.set_active_directive(blueprint.plan_id, "previous", RevisionDirective(
            target_role="teacher", action="先画图<think>secret-directive</think>",
            trigger_condition="举例时", acceptance_check="自己指出差别",
        ))
        runtime.sqlite_store.update_profile("test", {"interests": ["摄影"], "style_notes": ["短句<internal>secret-portrait</internal>"]})
        teaching = client.get(f"/api/sessions/{session_id}")
        assert teaching.status_code == 200
        view = teaching.json()
        assert view["active_profile"]["interests"] == ["摄影"]
        assert view["teaching_telemetry"]["active_directive"]["action"] == "先画图"
        assert view["teaching_telemetry"]["active_strategies"]
        assert view["session"]["macro_replan_reason"] == "需要调整"
        assert view["blueprint"]["override_reason"] == "换顺序"
        assert view["blueprint"]["stages"][0]["target_concepts"] == ["目标"]
        assert view["course_plan"]["rationale"] == "按课后表现规划"
        assert "secret-" not in teaching.text and "bound_card_ids" not in teaching.text
        assert runtime.sqlite_store.get_blueprint(blueprint.blueprint_id).override_reason == blueprint.override_reason

        memory = client.get("/api/learners/test/memory").json()
        assert memory["profile"]["style_notes"] == ["短句"]
        editable = client.get("/api/learners/test/onboarding").json()
        assert editable["profile"]["style_notes"] == ["短句<internal>secret-portrait</internal>"]

        opened = client.post("/api/sessions/practice", json={"source_session_id": session_id})
        assert opened.status_code == 200, opened.text
        practice_id = opened.json()["session"]["session_id"]
        practice = client.get(f"/api/sessions/{practice_id}")
        assert practice.status_code == 200
        result = practice.json()
        assert result["active_profile"]["interests"] == ["摄影"]
        assert result["teaching_telemetry"]["active_directive"] is None
        assert result["teaching_telemetry"]["active_strategies"] == []
        assert set(result["problem"]) == {"problem_id", "prompt"}
        assert "hidden_solution" not in practice.text and "hidden_rubric" not in practice.text

        bare = session.model_copy(update={"session_id": "no-journal", "learner_id": "no-profile"})
        runtime.sqlite_store.save_session(bare)
        assert client.get("/api/sessions/no-journal").json()["active_profile"]["interests"] == []
        assert not (runtime.jsonl_store.sessions_root / bare.session_id).exists()
        with runtime.sqlite_store._conn() as database:
            assert database.execute("SELECT 1 FROM learners WHERE learner_id = 'no-profile'").fetchone() is None
