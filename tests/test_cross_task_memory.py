"""Offline behavior checks for memory reuse across independent courses."""

import asyncio
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from src.harness.models.learner_state import (
    KnowledgeConceptState,
    LearnerProfile,
    LearnerState,
    PropositionGraph,
    PropositionNode,
    UserInsight,
)
from src.harness.models.session import CanonicalMessage
from src.harness.projection import format_learner_memory_compact
from src.harness.providers.base import LLMResult
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


def _runtime(tmp_path: Path) -> LearningHarnessRuntime:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None)
    return LearningHarnessRuntime(settings=settings, force_fake=True)


def _append_message(
    runtime: LearningHarnessRuntime,
    session_id: str,
    content: str,
    *,
    role: Literal["user", "assistant"] = "user",
    visibility: Literal["user", "internal"] = "user",
) -> None:
    runtime.jsonl_store.append_message(CanonicalMessage(
        message_id=uuid4().hex,
        session_id=session_id,
        role=role,
        content=content,
        visibility=visibility,
    ))


def test_cross_subject_recall_prioritizes_profile_without_carrying_old_goals() -> None:
    profile = LearnerProfile(
        learner_id="student",
        background="做过数据分析",
        cognitive_style_summary="先用直觉预测再核验",
        style_notes=["每次只改一个变量"],
        learning_goals=["复现 Transformer 实验"],
        target_depth="mastery",
    )
    learner = LearnerState(
        profile=profile,
        knowledge_states={
            "attention": KnowledgeConceptState(concept_id="attention", concept_name="缩放点积注意力"),
            "optics": KnowledgeConceptState(concept_id="optics", concept_name="光学折射定律"),
        },
        proposition_graph=PropositionGraph(propositions=[
            PropositionNode(prop_id="attention_prop", statement="查询和键的相似度决定注意权重", domain_tag="transformer"),
            PropositionNode(prop_id="optics_prop", statement="光学介质改变光的传播速度"),
        ]),
        user_insights=[
            UserInsight(
                insight_id="preference", category="preference",
                summary="先看反例再下定义", evidence_quote="我喜欢从反例入手。",
            ),
            UserInsight(
                insight_id="interest", category="interest_topic",
                summary="想研究 Transformer 注意力可视化", evidence_quote="我对注意力可视化感兴趣。",
            ),
        ],
    )

    memory = format_learner_memory_compact(
        learner,
        topic="几何光学",
        max_chars=350,
        include_profile_target_depth=False,
        recent_topics=["Transformer", "概率论", "数据库", "操作系统", "数学史"],
    )

    for value in (
        profile.background, profile.cognitive_style_summary, profile.style_notes[0],
        "先看反例再下定义", "Transformer、概率论、数据库、操作系统",
        "光学折射定律", "光学介质改变光的传播速度",
    ):
        assert value in memory
    for value in (
        "target_depth=", profile.learning_goals[0], "数学史",
        "缩放点积注意力", "查询和键的相似度决定注意权重", "想研究 Transformer 注意力可视化",
    ):
        assert value not in memory
    assert memory.index("先看反例再下定义") < memory.index("光学折射定律")
    assert len(memory) <= 350


async def test_consolidation_updates_the_existing_profile_incrementally(tmp_path, monkeypatch) -> None:
    runtime = _runtime(tmp_path)
    old, _ = await runtime.create_session(topic="数据库索引", learner_id="student")
    store = runtime.sqlite_store
    original_background = "学过离散数学"
    original_style = "先观察例子"
    old_notes = ["先测起点", "少用缩写", "术语给中文", "练习分段", "保留试算", "画出步骤", "不要跳步"]
    store.update_profile(old.learner_id, {
        "background": original_background,
        "cognitive_style_summary": original_style,
        "style_notes": old_notes,
    })
    visible_statement = "我做过数据库运维，希望先图后算，最后自己复述一下。"
    _append_message(runtime, old.session_id, visible_statement)
    _append_message(runtime, old.session_id, "内部备课备注", role="assistant", visibility="internal")

    provider, _ = runtime.registry.get_provider()
    reference_prompts: list[str] = []
    transcripts: list[tuple[str, str]] = []
    additions = {
        "background_addition": "做过数据库运维",
        "style_notes_add": ["不要跳步", "先图后算", "最后复述", "先图后算"],
    }
    new_style = "先观察例子，再从图推到计算"
    responses = iter([dict(additions, cognitive_style_summary=new_style), additions])

    async def answer_memory(*, messages, **_):
        reference_prompts.append("\n".join(message.content for message in messages[:-1]))
        transcripts.append((messages[-1].role, messages[-1].content))
        return LLMResult(content=json.dumps(next(responses), ensure_ascii=False))

    monkeypatch.setattr(provider, "complete", answer_memory)
    for _ in range(2):
        job = runtime.jobs.submit_memory_consolidation(old.session_id)
        finished = await runtime.jobs.await_job(job.job_id)
        assert finished is not None and finished.status == "completed", finished
        merged = store.get_or_create_learner(old.learner_id)
        assert merged.background == "学过离散数学；做过数据库运维"
        assert merged.style_notes == old_notes[1:] + ["先图后算", "最后复述"]
        assert merged.cognitive_style_summary == new_style

    assert transcripts == [("user", f"USER: {visible_statement}")] * 2
    assert all(value in reference_prompts[0] for value in (original_background, original_style, old_notes[-1]))
    assert "内部备课备注" not in reference_prompts[0]
    assert new_style in reference_prompts[1]


async def test_new_course_silently_queues_one_eligible_prior_lesson(tmp_path, monkeypatch) -> None:
    runtime = _runtime(tmp_path)
    old, _ = await runtime.create_session(topic="数据库索引", learner_id="student")
    store = runtime.sqlite_store
    new_course_id = "optics_course"
    for text in ("B 树节点可以保存多个键。", "这样查找需要更少磁盘读取。"):
        _append_message(runtime, old.session_id, text)
    _append_message(runtime, old.session_id, "内部记录不能算学生发言。", visibility="internal")
    _append_message(runtime, old.session_id, "请继续。", role="assistant")

    async def interview(course_id: str, topic: str):
        return await runtime.interview_course(
            learner_id=old.learner_id,
            course_id=course_id,
            topic_hint=topic,
            history=[{"role": "user", "content": f"我想学{topic}。"}],
            source_doc_ids=[],
        )

    await interview(new_course_id, "几何光学")
    assert store.list_jobs(old.session_id) == []

    provider, _ = runtime.registry.get_provider()
    normal_complete = provider.complete
    memory_started = asyncio.Event()
    release_memory = asyncio.Event()

    async def pause_consolidation(*, messages, **kwargs):
        if any("OUTPUT_ROLE: MEMORY_CONSOLIDATOR" in message.content for message in messages if message.role == "system"):
            memory_started.set()
            await release_memory.wait()
        return await normal_complete(messages=messages, **kwargs)

    monkeypatch.setattr(provider, "complete", pause_consolidation)
    _append_message(runtime, old.session_id, "索引也会增加写入时的维护成本。")
    try:
        new, _ = await asyncio.wait_for(runtime.create_session(
            topic="几何光学", learner_id=old.learner_id, session_id=new_course_id,
        ), timeout=10)
        job, = store.list_jobs(old.session_id)
        assert job.job_type == "consolidate_memory"
        await asyncio.wait_for(memory_started.wait(), timeout=10)
        assert store.get_job(job.job_id).status == "running"
        await asyncio.wait_for(interview(new.session_id, new.topic), timeout=10)
        assert [item.job_id for item in store.list_jobs(old.session_id)] == [job.job_id]
        assert store.list_jobs(new.session_id) == []
    finally:
        release_memory.set()
        for pending in store.list_jobs(old.session_id):
            await runtime.jobs.await_job(pending.job_id)

    assert store.get_job(job.job_id).status == "completed"
    await interview(new.session_id, new.topic)
    assert [item.job_id for item in store.list_jobs(old.session_id)] == [job.job_id]

    for text in ("玻璃和空气的折射率不同。", "射线在边界改变传播方向。", "我能用入射角来做一个计算。"):
        _append_message(runtime, new.session_id, text)
    await interview("astronomy_course", "恒星光谱")
    interview_job, = store.list_jobs(new.session_id)
    assert interview_job.job_type == "consolidate_memory"
    assert (await runtime.jobs.await_job(interview_job.job_id)).status == "completed"


async def test_memory_reset_recall_distinguishes_learner_turns_from_mode_changes(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    old, _ = await runtime.create_session(topic="几何光学", learner_id="student")
    _append_message(runtime, old.session_id, "这是清除前保留在课堂里的作答。")
    runtime.reset_user_data("memory", old.learner_id)
    await runtime.aclose()

    reopened = _runtime(tmp_path)
    try:
        updated = reopened.update_control_mode(old.session_id, "self_directed")
        assert updated.control_mode == "self_directed"
        _append_message(reopened, old.session_id, "这是助教发言。", role="assistant")
        _append_message(reopened, old.session_id, "这是内部记录。", visibility="internal")
        fresh, _ = await reopened.create_session(topic="恒星光谱", learner_id=old.learner_id)
        assert reopened.sqlite_store.list_recent_learner_topics(old.learner_id) == [fresh.topic]
        assert len(reopened.jsonl_store.read_messages(old.session_id)) == 3

        await reopened.submit_turn(old.session_id, "通过画光路图，我理解了为什么光线会偏转。")
        await reopened.wait_for_turn(old.session_id)
        assert reopened.sqlite_store.list_recent_learner_topics(old.learner_id) == [old.topic, fresh.topic]
    finally:
        await reopened.aclose()


async def test_memory_reset_consolidates_only_new_turns_from_eligible_prior_lesson(tmp_path, monkeypatch) -> None:
    runtime = _runtime(tmp_path)
    old, _ = await runtime.create_session(topic="数据库索引", learner_id="student")
    _append_message(runtime, old.session_id, "清除前：学过计算机网络。")
    before_reset = runtime.jobs.submit_memory_consolidation(old.session_id)
    assert (await runtime.jobs.await_job(before_reset.job_id)).status == "completed"
    runtime.reset_user_data("memory", old.learner_id)
    await runtime.aclose()

    reopened = _runtime(tmp_path)
    provider, _ = reopened.registry.get_provider()
    original_complete = provider.complete
    transcripts: list[str] = []

    async def capture_memory(*, messages, **kwargs):
        if "OUTPUT_ROLE: MEMORY_CONSOLIDATOR" not in messages[0].content:
            return await original_complete(messages=messages, **kwargs)
        transcripts.append(messages[-1].content)
        return LLMResult(content='{"background_addition":"维护过数据库索引"}')

    async def interview(course_id: str):
        return await reopened.interview_course(
            learner_id=old.learner_id, course_id=course_id, topic_hint="恒星光谱",
            history=[{"role": "user", "content": "我想学恒星光谱。"}], source_doc_ids=[],
        )

    monkeypatch.setattr(provider, "complete", capture_memory)
    try:
        no_new_turns = reopened.jobs.submit_memory_consolidation(old.session_id)
        assert (await reopened.jobs.await_job(no_new_turns.job_id)).status == "completed"
        assert transcripts == []
        placeholder, _ = await reopened.create_session(topic="几何光学", learner_id=old.learner_id)

        new_answers = ["我维护过数据库索引。", "这是因为查询要少读磁盘。", "但索引也会占用空间。"]
        for answer in new_answers:
            _append_message(reopened, old.session_id, answer)
        await interview("astronomy_course")
        jobs = reopened.sqlite_store.list_jobs(old.session_id)
        new_job, = [job for job in jobs if job.job_id not in (before_reset.job_id, no_new_turns.job_id)]
        assert (await reopened.jobs.await_job(new_job.job_id)).status == "completed"
        assert transcripts == ["\n".join(f"USER: {answer}" for answer in new_answers)]
        assert reopened.sqlite_store.get_or_create_learner(old.learner_id).background == "维护过数据库索引"
        assert reopened.sqlite_store.list_jobs(placeholder.session_id) == []

        await interview("astronomy_course")
        assert {job.job_id for job in reopened.sqlite_store.list_jobs(old.session_id)} == {job.job_id for job in jobs}
        _append_message(reopened, old.session_id, "我还想试试哈希索引。")
        await interview("astronomy_course")
        assert {job.job_id for job in reopened.sqlite_store.list_jobs(old.session_id)} == {job.job_id for job in jobs}
    finally:
        await reopened.aclose()
