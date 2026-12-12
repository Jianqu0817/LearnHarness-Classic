"""First-run onboarding portrait and the user-data reset."""

from __future__ import annotations

import shutil
import stat
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.harness.models.learner_state import LearnerProfile, LearnerState
from src.harness.models.session import CanonicalMessage
from src.harness.onboarding import OnboardingAnswers, onboarding_lines, profile_patch
from src.harness.projection import format_learner_memory_compact
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


def _client(tmp_path: Path) -> TestClient:
    app = create_app(settings=HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True), force_fake=True)
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


ANSWERS = {
    "display_name": "小林",
    "background": "大三软件工程，学过线性代数",
    "learning_goals": ["读懂论文", "读懂论文", "  "],
    "interests": ["游戏", "音乐"],
    "personality_tags": ["内向", "追求严谨"],
    "personality_note": "遇到不会的题容易烦躁",
    "teaching_styles": ["先讲例子再讲原理"],
    "habit_tags": ["晚上效率高"],
    "friction_points": ["被问「听懂了吗」"],
    "knowledge": [
        {"domain": "线性代数", "level": "working", "note": ""},
        {"domain": "线性代数", "level": "basic", "note": "重复项应被去重"},
    ],
    "target_depth": "mastery",
    "practice_preference": "none",
}


def test_patch_cleans_input_and_leaves_omitted_fields_alone() -> None:
    answers = OnboardingAnswers.model_validate(ANSWERS)
    current = LearnerProfile(learner_id="x", background="旧背景", cognitive_style_summary="已有总结")
    patch = profile_patch(answers, current)

    assert patch["learning_goals"] == ["读懂论文"]
    assert patch["personality_notes"] == "内向；追求严谨；遇到不会的题容易烦躁"
    assert [item["domain"] for item in patch["self_reported_knowledge"]] == ["线性代数"]
    # Applying/mastering cannot go without practice, so the contradictory "none" is repaired.
    assert patch["practice_preference"] == "dual_track"
    # The consolidator-owned summary is never overwritten.
    assert "cognitive_style_summary" not in patch

    blank = profile_patch(OnboardingAnswers(), current)
    assert set(blank) == {"onboarding_completed_at", "onboarding_skipped_at"}


def test_self_reported_knowledge_is_flagged_unverified_in_prompt() -> None:
    profile = LearnerProfile(learner_id="x", **{
        "interests": ["游戏"], "self_reported_knowledge": [{"domain": "线性代数", "level": "advanced", "note": "需要复习矩阵乘法"}],
    })
    text = "\n".join(onboarding_lines(profile))
    assert "UNVERIFIED" in text and "never record as mastered" in text
    snapshot = format_learner_memory_compact(LearnerState(profile=profile))
    assert "线性代数(熟练)" in snapshot and "游戏" in snapshot
    assert "需要复习矩阵乘法" in snapshot


def test_onboarding_api_roundtrip_skip_and_old_profiles(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/api/learners/u1/onboarding").json()["status"] == "pending"

    assert client.post("/api/learners/u1/onboarding/skip").json()["status"] == "skipped"
    assert client.get("/api/learners/u1/onboarding").json()["status"] == "skipped"

    saved = client.post("/api/learners/u1/onboarding", json=ANSWERS)
    assert saved.status_code == 200
    assert saved.json()["status"] == "completed"
    profile = client.get("/api/learners/u1/memory").json()["profile"]
    assert profile["display_name"] == "小林"
    assert profile["interests"] == ["游戏", "音乐"]
    assert profile["onboarding_skipped_at"] is None

    # Skipping after completion must not undo it, and later edits stay possible.
    assert client.post("/api/learners/u1/onboarding/skip").json()["status"] == "completed"
    edited = client.patch("/api/learners/u1/memory/profile", json={"interests": ["摄影与设计"]})
    assert edited.json()["profile"]["interests"] == ["摄影与设计"]

    assert client.post("/api/learners/u1/onboarding", json={"unknown": 1}).status_code == 422


def test_onboarding_partial_updates_clear_explicitly_and_keep_unedited_full_notes(tmp_path: Path) -> None:
    client = _client(tmp_path)
    url = "/api/learners/student/onboarding"
    long_note = "我喜欢从一个实际案例切入。" * 20
    profile = client.post(url, json={**ANSWERS, "teaching_note": long_note}).json()["profile"]
    assert profile["cognitive_style_summary"] == ""
    assert profile["teaching_style_preferences"][-1] == long_note

    cleared = client.post(url, json={"interests": [], "background": "", "knowledge": []}).json()["profile"]
    assert cleared["interests"] == [] and cleared["background"] == "" and cleared["self_reported_knowledge"] == []
    assert cleared["learning_goals"] == ["读懂论文"] and cleared["teaching_style_preferences"][-1] == long_note
    edited = client.post(url, json={"teaching_styles": [long_note, "多画图"], "teaching_note": ""}).json()["profile"]
    assert edited["teaching_style_preferences"] == [long_note, "多画图"]
    empty_group = client.post(url, json={"teaching_styles": [], "teaching_note": ""}).json()["profile"]
    assert empty_group["teaching_style_preferences"] == []


def test_onboarding_rejects_excess_new_entries_instead_of_saving_a_partial_edit(tmp_path: Path) -> None:
    client = _client(tmp_path)
    url = "/api/learners/student/onboarding"
    tags = [f"标签{index}" for index in range(12)]
    note = "我喜欢先比较两组实际数据再学推导。" * 8
    saved = client.post(url, json={
        "display_name": "原姓名", "learning_goals": ["🎨" * 80], "teaching_styles": tags, "teaching_note": note,
    }).json()
    assert saved["profile"]["learning_goals"] == ["🎨" * 80]
    assert saved["profile"]["teaching_style_preferences"] == [*tags, note]

    for answers, detail in (
        ({"interests": [*tags, "第十三项"]}, "12"),
        ({"learning_goals": ["🎨" * 81]}, "80"),
        ({"teaching_styles": [*tags, note, "新标签"]}, "12"),
        ({"teaching_styles": ["新标签" * 27]}, "80"),
        ({"knowledge": [{"domain": f"领域{i}"} for i in range(21)]}, "20"),
    ):
        rejected = client.post(url, json={"display_name": "不应保存", **answers})
        assert rejected.status_code == 422, rejected.text
        assert detail in rejected.json()["detail"]
        assert client.get(url).json() == saved

    legacy = client.post(url, json={"teaching_styles": [note, *tags]}).json()
    assert legacy["profile"]["teaching_style_preferences"] == [note, *tags]
    edited = client.post(url, json={"teaching_styles": [note, *tags[:10], "新标签"]}).json()
    assert edited["profile"]["teaching_style_preferences"] == [note, *tags[:10], "新标签"]


def test_edit_clears_exact_legacy_questionnaire_summary_without_deleting_classroom_observations():
    old = LearnerProfile(learner_id="student", teaching_style_preferences=["先看图"],
                         cognitive_style_summary="偏好的教法：先看图")
    answers = OnboardingAnswers(teaching_styles=[], teaching_note="")
    assert profile_patch(answers, old)["cognitive_style_summary"] == ""
    observed = old.model_copy(update={"cognitive_style_summary": "用多组数据检验自己的猜想"})
    assert "cognitive_style_summary" not in profile_patch(answers, observed)


def test_courses_use_profile_defaults_and_validate_only_explicitly_incompatible_practice(tmp_path):
    client = _client(tmp_path)
    learner_path = "/api/learners/default_learner/onboarding"
    client.post(learner_path, json={"target_depth": "overview", "preferred_control_mode": "self_directed",
                                   "practice_preference": "none", "learning_goals": ["看懂其他课程"]})
    configured = client.post("/api/sessions", json={"topic": "正态分布"}).json()
    assert configured["session"]["control_mode"] == "self_directed"
    assert configured["blueprint"]["contract"]["target_depth"] == "overview"
    assert configured["blueprint"]["contract"]["practice_preference"] == "none"

    override = client.post("/api/sessions", json={"topic": "正态分布", "target_depth": "apply", "control_mode": "hybrid"})
    assert override.status_code == 200, override.text
    assert override.json()["session"]["control_mode"] == "hybrid"
    assert override.json()["blueprint"]["contract"]["practice_preference"] == "dual_track"
    profile = client.get(learner_path).json()["profile"]
    assert (profile["target_depth"], profile["preferred_control_mode"], profile["practice_preference"]) == (
        "overview", "self_directed", "none",
    )
    rejected = client.post("/api/sessions", json={"topic": "正态分布", "target_depth": "apply", "practice_preference": "none"})
    assert rejected.status_code == 422

    create_draft = client.post("/api/courses/intake").json()
    intake = f"/api/courses/intake/{create_draft['course_id']}"
    first = client.post(intake + "/messages", json={"message": "傅里叶变换"})
    assert first.status_code == 200 and not first.json()["decision"]["ready"]
    ready = client.post(intake + "/messages", json={"message": "我想知道为什么要分解成频率"})
    assert ready.status_code == 200 and ready.json()["decision"]["ready"]
    assert "看懂其他课程" not in ready.json()["decision"]["goal"]
    prepared = client.post(intake + "/prepare")
    assert prepared.status_code == 200, prepared.text
    assert prepared.json()["session"]["control_mode"] == "self_directed"
    assert prepared.json()["blueprint"]["contract"]["target_depth"] == "overview"


def _populate(client: TestClient) -> str:
    client.post("/api/learners/default_learner/onboarding", json=ANSWERS)
    client.post("/api/learners/default_learner/memory/insights", json={"summary": "喜欢图示", "category": "preference"})
    created = client.post("/api/sessions", json={"topic": "测试课程", "learner_id": "default_learner"})
    assert created.status_code == 200
    return created.json()["session"]["session_id"]


def test_reset_memory_keeps_courses_and_requires_confirmation(tmp_path: Path) -> None:
    client = _client(tmp_path)
    session_id = _populate(client)

    assert client.post("/api/learners/default_learner/reset-data", json={"scope": "memory"}).status_code == 400
    assert client.post("/api/learners/default_learner/reset-data", json={"scope": "memory", "confirm": True}).status_code == 200

    assert client.get("/api/learners/default_learner/onboarding").json()["status"] == "pending"
    assert client.get("/api/learners/default_learner/memory").json()["user_insights"] == []
    assert client.get(f"/api/sessions/{session_id}").status_code == 200


def test_reset_all_removes_courses_files_and_keeps_settings(tmp_path: Path) -> None:
    client = _client(tmp_path)
    session_id = _populate(client)
    (tmp_path / "settings.json").write_text("{}", encoding="utf-8")
    assert (tmp_path / "sessions" / session_id).is_dir()
    readonly = tmp_path / "grounding" / "readonly.txt"
    readonly.write_text("old material", encoding="utf-8")
    readonly.chmod(stat.S_IREAD)

    result = client.post("/api/learners/default_learner/reset-data", json={"scope": "all", "confirm": True})
    assert result.status_code == 200

    assert client.get(f"/api/sessions/{session_id}").status_code == 404
    assert client.get("/api/sessions").json()["sessions"] == []
    assert not (tmp_path / "sessions" / session_id).exists()
    assert (tmp_path / "settings.json").exists()
    assert client.get("/api/learners/default_learner/onboarding").json()["status"] == "pending"
    # The cleaned environment still works.
    assert client.post("/api/sessions", json={"topic": "重新开始"}).status_code == 200
    assert not readonly.exists()
    uploaded = client.post("/api/grounding/upload", files={"file": ("lecture.txt", "恢复后导入资料。", "text/plain")})
    assert uploaded.status_code == 200, uploaded.text
    assert client.get(f"/api/grounding/{uploaded.json()['doc_id']}").status_code == 200


def test_reset_all_reports_a_directory_it_cannot_clear(tmp_path, monkeypatch):
    client = _client(tmp_path)
    _populate(client)
    blocked = tmp_path / "grounding" / "in-use.txt"
    blocked.write_text("fixture", encoding="utf-8")
    original_rmtree = shutil.rmtree

    def fail_grounding(path, *args, **kwargs):
        if path == blocked.parent:
            raise PermissionError("simulated sharing violation")
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", fail_grounding)
    response = client.post("/api/learners/default_learner/reset-data", json={"scope": "all", "confirm": True})
    assert response.status_code == 500 and "grounding" in response.json()["detail"]
    assert blocked.exists()
    monkeypatch.setattr(shutil, "rmtree", original_rmtree)
    assert client.post("/api/learners/default_learner/reset-data", json={"scope": "all", "confirm": True}).status_code == 200
    assert not blocked.exists()


async def test_memory_reset_does_not_reconsolidate_preserved_course_transcripts(tmp_path):
    settings = HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    old, _ = await runtime.create_session(topic="保留的旧课")
    for index in range(3):
        runtime.jsonl_store.append_message(CanonicalMessage(
            message_id=f"old-{index}", session_id=old.session_id, role="user", content=f"重置之前的作答 {index}",
        ))
    assert runtime.sqlite_store.find_unconsolidated_session(old.learner_id) == old.session_id
    runtime.reset_user_data("memory", old.learner_id)
    await runtime.aclose()

    reopened = LearningHarnessRuntime(settings=settings, force_fake=True)
    try:
        await reopened.create_session(topic="新课程")
        assert len(reopened.jsonl_store.read_messages(old.session_id)) == 3
        assert reopened.sqlite_store.list_jobs(old.session_id) == []
        assert "保留的旧课" not in reopened.sqlite_store.list_recent_learner_topics(old.learner_id)
        job = reopened.jobs.submit_memory_consolidation(old.session_id)
        finished = await reopened.jobs.await_job(job.job_id)
        assert finished.status == "completed" and finished.result == {"propositions_added": 0, "insights_added": 0}
        assert reopened.sqlite_store.get_session_usage_summary(old.session_id)["call_count"] == 1
    finally:
        await reopened.aclose()


def test_reset_is_refused_while_a_lesson_is_generating(tmp_path: Path, monkeypatch) -> None:
    client = _client(tmp_path)
    client.post("/api/learners/default_learner/onboarding", json=ANSWERS)
    monkeypatch.setattr(LearningHarnessRuntime, "generation_busy", property(lambda self: True))
    refused = client.post("/api/learners/default_learner/reset-data", json={"scope": "all", "confirm": True})
    assert refused.status_code == 409
    assert client.get("/api/learners/default_learner/onboarding").json()["status"] == "completed"


def test_reset_rejects_non_local_requests(tmp_path: Path) -> None:
    app = create_app(settings=HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True), force_fake=True)
    remote = TestClient(app, base_url="http://127.0.0.1", client=("203.0.113.9", 50000))
    response = remote.post("/api/learners/default_learner/reset-data", json={"scope": "all", "confirm": True})
    assert response.status_code == 403
