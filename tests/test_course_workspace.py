"""A course remains one conversation through intake, preparation, restart and teaching."""

import pytest

from src.agents.intake import IntakeDecision, IntakeDecisionError
from src.harness.course_workspace import CourseStateError, CourseWorkspace
from src.harness.models.course_intake import IntakeConfirmation
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


def workspace(path):
    settings = HarnessSettings(lh_data_dir=str(path), fake_provider=True)
    return CourseWorkspace(LearningHarnessRuntime(settings=settings))


@pytest.mark.asyncio
async def test_open_resume_and_prepare_only_after_confirmation(tmp_path, monkeypatch):
    desk = workspace(tmp_path)
    existing, _ = await desk.runtime.create_session(topic="原来的课")
    another, _ = await desk.runtime.create_session(topic="原来的课")
    assert {row["id"] for row in desk.list_courses()} == {existing.session_id, another.session_id}
    assert desk.view(existing.session_id)["phase"] == "lesson"

    cid = desk.new_course()
    state = desk.view(cid)
    assert state["phase"] == "intake"
    assert desk.store.get_session(cid) is None
    assert desk.store.get_session_usage_summary(cid)["call_count"] == 0
    with pytest.raises(ValueError, match="目标"):
        await desk.prepare(cid)

    async def interview(*, history, source_doc_ids, course_id, **kwargs):
        assert course_id == cid
        assert len(source_doc_ids) == 1
        answers = [m["content"] for m in history if m["role"] == "user"]
        ready = len(answers) >= 2
        return IntakeDecision(
            topic="特征值", scenario="skill", target_depth="apply",
            goal="能判断矩阵会沿哪个方向拉伸", materials="矩阵讲义", level="会矩阵乘法，还不会解特征方程",
            reply="按讲义从伸缩方向入手。" if ready else "试着算一下矩阵乘以这个向量会怎样？",
            ready=ready,
        )

    material = tmp_path / "矩阵讲义.md"
    material.write_text("对角矩阵乘以基向量后，方向不变。", encoding="utf-8")
    desk.attach(cid, material)
    monkeypatch.setattr(desk.runtime, "interview_course", interview)
    await desk.send(cid, "想读讲义学特征值")
    assert desk.view(cid)["materials"] == ["矩阵讲义.md"]
    assert desk.store.get_session(cid) is None

    # A new runtime opens the same interview; nothing compiles on resume.
    desk = workspace(tmp_path)
    monkeypatch.setattr(desk.runtime, "interview_course", interview)
    assert "这个向量" in desk.view(cid)["messages"][-1]["content"]
    await desk.send(cid, "变为两倍，方向不变。")
    assert desk.view(cid)["phase"] == "ready"
    assert desk.store.get_session(cid) is None

    compile_session = desk.runtime.create_session
    received = []
    async def capture_plan(**kwargs):
        assert desk.view(cid)["preparation"] == "compiling"
        received.append(kwargs)
        return await compile_session(**kwargs)
    monkeypatch.setattr(desk.runtime, "create_session", capture_plan)
    assert await desk.prepare(cid) == cid
    assert await desk.prepare(cid) == cid
    assert desk.view(cid)["preparation"] is None
    assert len(received) == 1
    assert "还不会解特征方程" in received[0]["intake_brief"]
    assert received[0]["source_doc_ids"]
    assert sum(row["id"] == cid for row in desk.list_courses()) == 1
    assert desk.view(cid)["stages"]
    assert not desk.runtime.jsonl_store.read_messages(cid)  # intake isn't assessment evidence

    deltas = []
    await desk.send(cid, "请开始", on_delta=deltas.append)
    restored = workspace(tmp_path).view(cid)
    assert restored["phase"] == "lesson" and deltas
    assert any(m["content"] == "变为两倍，方向不变。" for m in restored["messages"])
    assert any(m["content"] == "".join(deltas) for m in restored["messages"])


@pytest.mark.asyncio
async def test_new_information_invalidates_readiness_even_when_interview_fails(tmp_path, monkeypatch):
    desk = workspace(tmp_path)
    cid = desk.new_course()
    draft = desk.store.get_intake(cid)
    draft.decision = {"ready": True}
    desk.store.save_intake(draft)
    p = tmp_path / "new.txt"
    p.write_text("新的练习材料", encoding="utf-8")
    desk.attach(cid, p)
    assert desk.view(cid)["phase"] == "intake"

    async def unavailable(**kwargs):
        raise ConnectionError("模拟连接中断")
    monkeypatch.setattr(desk.runtime, "interview_course", unavailable)
    with pytest.raises(ConnectionError):
        await desk.send(cid, "改成考试复习")
    restored = workspace(tmp_path)
    assert restored.view(cid)["messages"][-1]["content"] == "改成考试复习"
    with pytest.raises(ValueError):
        await restored.prepare(cid)


@pytest.mark.parametrize("confirmed_goal", ["推导特征值公式", "会用特征值比较两个方向的拉伸"])
async def test_recovery_requires_an_explicit_goal_and_the_current_draft(tmp_path, monkeypatch, confirmed_goal):
    desk = workspace(tmp_path)
    cid = desk.new_course()
    draft = desk.store.get_intake(cid)
    draft.decision = {"ready": True, "goal": "推导特征值公式", "topic": "特征值"}
    desk.store.save_intake(draft)
    material = tmp_path / "矩阵讲义.md"
    material.write_text("特征向量在矩阵变换后保持在原来所在的直线上。", encoding="utf-8")
    doc = desk.attach(cid, material)

    async def incomplete(**kwargs):
        assert kwargs["previous_brief"]["goal"] == "推导特征值公式"
        raise IntakeDecisionError("模型输出达到长度上限", reason="length")

    monkeypatch.setattr(desk.runtime, "interview_course", incomplete)
    with pytest.raises(IntakeDecisionError):
        await desk.send(cid, "按刚才的目标来")
    old = desk.view(cid)
    assert not old["decision"]["ready"]
    assert old["recovery"]["goal"] == ""
    assert old["recovery"]["latest_message"] == "按刚才的目标来"
    assert old["recovery"]["previous_goal"] == "推导特征值公式"
    assert old["recovery"]["reason"] == "length"
    with pytest.raises(IntakeDecisionError):
        await desk.send(cid, "这次只需要会用，不推公式。")
    restored = workspace(tmp_path)
    latest = restored.view(cid)
    assert latest["recovery"]["goal"] == ""
    assert latest["recovery"]["latest_message"] == "这次只需要会用，不推公式。"
    with pytest.raises(CourseStateError, match="已更新"):
        restored.confirm_intake(cid, IntakeConfirmation(
            updated_at=old["updated_at"], topic="特征值", goal="推导特征值公式",
            starting_point="apply", scenario="skill", target_depth="apply",
        ))
    assert not restored.view(cid)["decision"]["ready"]
    restored.confirm_intake(cid, IntakeConfirmation(
        updated_at=latest["updated_at"], topic="特征值", goal=confirmed_goal,
        starting_point="apply", scenario="skill", target_depth="apply",
    ))
    confirmed = restored.view(cid)
    assert confirmed["decision"]["goal"] == confirmed_goal
    assert confirmed["source_doc_ids"] == [doc.doc_id]
    assert await restored.prepare(cid) == cid
    assert restored.runtime.get_session(cid)[0].source_doc_ids == [doc.doc_id]


async def test_unanswered_draft_from_an_old_build_can_be_confirmed_without_resending(tmp_path):
    desk = workspace(tmp_path)
    desk.store.update_profile(desk.learner_id, {
        "target_depth": "overview", "practice_preference": "none", "preferred_control_mode": "hybrid",
    })
    cid = desk.new_course()
    message = "想用附件的方法设计论文实验。"
    draft = desk.store.get_intake(cid)
    draft.history.append({"role": "user", "content": message})
    desk.store.save_intake(draft)

    restored = workspace(tmp_path)
    pending = restored.view(cid)
    assert pending["recovery"]["reason"] == "unanswered"
    assert pending["recovery"]["goal"] == message
    assert pending["recovery"]["target_depth"] == "overview"
    restored.confirm_intake(cid, IntakeConfirmation(
        updated_at=pending["updated_at"], topic="论文方法", goal=message,
        starting_point="background", scenario="paper", target_depth="apply",
    ))
    assert restored.view(cid)["phase"] == "ready"
    assert [m["content"] for m in restored.view(cid)["messages"]].count(message) == 1
    prepared = await restored.prepare(cid)
    session, blueprint = restored.runtime.get_session(prepared)
    assert session.control_mode == "hybrid"
    assert blueprint.contract.target_depth == "apply"
    assert blueprint.contract.practice_preference == "dual_track"
