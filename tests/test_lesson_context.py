"""Classroom context boundaries; no external models or personal libraries."""

import json

import pytest

from src.harness.lesson_recall import recall_lessons
from src.harness.models import CanonicalMessage, CompactionMarker, ToolCallItem
from src.harness.projection import CompactionManager, to_llm_messages
from src.harness.providers.base import LLMResult
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


def test_empty_legacy_cutoff_and_consumed_document_are_reversible():
    history = [
        CanonicalMessage(session_id="s", message_id="q", role="user", content="核对论文的表 2"),
        CanonicalMessage(session_id="s", message_id="a", role="assistant", tool_calls=[
            ToolCallItem(name="read_course_document", tool_call_id="read"),
        ]),
        CanonicalMessage(session_id="s", message_id="r", role="tool", tool_call_id="read",
                         content=json.dumps({"doc_id": "paper", "chunks": [
                             {"page": 4, "anchor_id": "p4", "offset": 30, "text": "一" * 3000},
                         ]}, ensure_ascii=False)),
        CanonicalMessage(session_id="s", message_id="q2", role="user", content="接着看。"),
    ]
    bad = CompactionMarker(session_id="s", compaction_id="bad", cutoff_message_id="r",
                           cutoff_index=2, summary_text="   ")
    messages = to_llm_messages(system_prompt="sys", history=history, compactions=[bad], undelivered_side_chats=[])
    assert messages[1].content == history[0].content
    short = json.loads(messages[3].content)
    assert messages[3].tool_call_id == "read" and short["doc_id"] == "paper" and short["truncated"]
    assert short["chunks"][0]["anchor_id"] == "p4" and short["chunks"][0]["offset"] == 30
    assert len(messages[3].content) <= 900 and "一" * 3000 in history[2].content
    manager = CompactionManager()
    assert not manager.needs_compaction(history, [bad], projected_tokens=500_000)
    assert manager.needs_compaction(history, [bad], projected_tokens=500_001)


@pytest.mark.asyncio
async def test_smaller_window_and_incomplete_summary_never_advance_a_bad_cutoff(tmp_path, monkeypatch):
    rt = LearningHarnessRuntime(settings=HarnessSettings(
        _env_file=None, lh_data_dir=str(tmp_path), llm_context_window=32_768,
    ), force_fake=True)
    session, _ = await rt.create_session(topic="数列", learner_id="a")
    sid = session.session_id
    for i in range(8):
        rt.jsonl_store.append_message(CanonicalMessage(
            session_id=sid, message_id=f"m{i}", turn_id=f"t{i // 2}",
            role="assistant" if i % 2 else "user", content="公差" * 2400,
        ))
    outputs = iter([("", "stop"), ("尚未写完", "max_tokens"), ("已讲公差，下一步验证项数。", "stop")])

    async def summarize(**kwargs):
        assert kwargs["slot"].value == "cheap"
        value, reason = next(outputs)
        return LLMResult(content=value, stop_reason=reason, prompt_tokens=100, completion_tokens=5)

    monkeypatch.setattr(rt.registry._fake, "complete", summarize)
    assert await rt.force_compact(sid) is None
    assert await rt.force_compact(sid) is None
    assert not rt.jsonl_store.read_compactions(sid)
    await rt.submit_turn(sid, "那第九项呢？")
    await rt.wait_for_turn(sid)
    assert rt.jsonl_store.read_events(sid)[-1].type == "run_finished"
    marker, = rt.jsonl_store.read_compactions(sid)
    assert marker.cutoff_message_id in {"m1", "m3", "m5", "m7"}
    assert rt.sqlite_store.get_session_usage_summary(sid)["compaction"]["total_tokens"] == 315
    assert len(rt.jsonl_store.read_messages(sid)[0].content) == 4800
    await rt.aclose()


@pytest.mark.asyncio
async def test_recall_follows_learning_links_without_crossing_a_reset_or_another_learner(tmp_path):
    rt = LearningHarnessRuntime(settings=HarnessSettings(_env_file=None, lh_data_dir=str(tmp_path)), force_fake=True)
    session, blueprint = await rt.create_session(topic="汽车运动", learner_id="a")
    assert {"recall_lesson", "math_check"} <= {tool.name for tool in rt._teacher_tools(session, blueprint)}
    answer = "我会先画切线，再看斜率。"
    rt.jsonl_store.append_message(CanonicalMessage(
        session_id=session.session_id, message_id="m1", role="user", content=answer,
    ))
    rt.sqlite_store.add_user_insight(
        "a", category="effective_analogy", summary="能把瞬时变化率联系到图像。",
        evidence_quote=answer, source_session_id=session.session_id,
    )
    query = {"query": "瞬时变化率"}
    assert recall_lessons(rt.sqlite_store, rt.jsonl_store, "a", query)[0]["excerpt"] == answer
    assert not recall_lessons(rt.sqlite_store, rt.jsonl_store, "b", query)
    rt.reset_user_data("memory", "a")
    assert not recall_lessons(rt.sqlite_store, rt.jsonl_store, "a", {"query": "切线"})
    await rt.aclose()
