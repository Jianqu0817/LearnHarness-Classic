"""Tests for persistent turn runtime, 409 lock, disconnect/replay, abort/repair, compaction, side-chat, and P17 jobs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from src.api.app import create_app

from src.harness.models import CanonicalMessage, CompactionMarker, SideChatExchange, ToolCallItem
from src.harness.projection import CompactionManager, to_llm_messages
from src.harness.providers.base import LLMResult
from src.harness.providers.fake_provider import FakeLLMProvider
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime, SessionBusyError
from src.harness.state_machine import LessonStateMachine


@pytest.mark.asyncio
async def test_durable_turn_409_lock_disconnect_replay_and_abort(tmp_path: Path) -> None:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    # Slow fake provider slightly so we can test 409 busy lock and abort
    runtime.registry._fake.chunk_delay_sec = 0.03  # type: ignore[attr-defined]

    session, _ = await runtime.create_session(topic="Attention Mechanism", learner_id="l_rt")
    sid = session.session_id

    # 1. Submit turn -> immediate write-ahead persistence of user message
    await runtime.submit_turn(sid, "为什么论文里要除以 sqrt(d_k)？")
    saved_msgs = runtime.jsonl_store.read_messages(sid)
    assert any(m.role == "user" and "sqrt(d_k)" in m.content for m in saved_msgs)

    # 2. Competing concurrent turn raises SessionBusyError (409)
    with pytest.raises(SessionBusyError):
        await runtime.submit_turn(sid, "concurrent turn")

    # 3. Disconnect early from stream -> background turn MUST still complete!
    seen_before_disconnect = []
    async for ev in runtime.subscribe_stream(sid, after_seq=0):
        seen_before_disconnect.append(ev)
        if ev.type == "text_message_content":
            break  # simulate browser disconnect

    await runtime.wait_for_turn(sid)
    replayed = runtime.jsonl_store.read_events(sid, after_seq=seen_before_disconnect[-1].seq)
    assert any(ev.type == "run_finished" and not ev.payload.get("aborted") for ev in replayed)
    assert any(ev.type == "source_highlight" for ev in (seen_before_disconnect + replayed))

    # 4. Abort mid-turn preserves partial output
    turn2_id = await runtime.submit_turn(sid, "请展开讲一下")
    async for ev in runtime.subscribe_stream(sid, after_seq=0):
        if ev.turn_id == turn2_id and ev.type == "text_message_content":
            break
    aborted = await runtime.abort_turn(sid)
    assert aborted is True
    msgs_after_abort = runtime.jsonl_store.read_messages(sid)
    assert any(m.partial is True for m in msgs_after_abort)


@pytest.mark.asyncio
async def test_side_chat_non_blocking_watermark_and_p17_assessment_job(tmp_path: Path) -> None:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    runtime.registry._fake.chunk_delay_sec = 0.02  # type: ignore[attr-defined]

    session, _ = await runtime.create_session(topic="Attention", learner_id="l_side")
    sid = session.session_id

    # Start main turn, concurrently ask a side question -> MUST NOT block or 409
    await runtime.submit_turn(sid, "我懂了")
    side = await runtime.ask_side_question(sid, "这里的 d_k 具体指哪个维度？", selected_quote="large values of d_k")
    assert side.delivered_to_main is False
    await runtime.wait_for_turn(sid)

    # Next main turn consumes undelivered side chat and sets watermark
    await runtime.submit_turn(sid, "因为点积方差会变大导致softmax梯度消失，所以要除以根号dk。")
    await runtime.wait_for_turn(sid)
    side_after = runtime.jsonl_store.read_side_chats(sid)
    assert side_after[0].delivered_to_main is True

    # Run isolated P17 Assessor + Memory Consolidator background jobs
    j_assess, j_mem = await runtime.run_assessment_and_memory(sid)
    res_a = await runtime.jobs.await_job(j_assess.job_id)
    res_m = await runtime.jobs.await_job(j_mem.job_id)
    assert res_a is not None and res_a.status == "completed"
    assert res_m is not None and res_m.status == "completed"

    learner_state = runtime.sqlite_store.get_full_learner_state("l_side")
    assert len(learner_state.user_insights) >= 1
    assert len(learner_state.proposition_graph.propositions) >= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("active_marker", [True, False])
async def test_restart_recovers_partial_turn_once_and_allows_next_turn(tmp_path, active_marker):
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True, _env_file=None)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    session, _ = await runtime.create_session(topic="Restart recovery")
    sid, turn_id = session.session_id, "interrupted"
    runtime.jsonl_store.append_message(CanonicalMessage(
        message_id="question", session_id=sid, turn_id=turn_id, role="user", content="Explain this",
    ))
    runtime.jsonl_store.append_message(CanonicalMessage(
        message_id="saved", session_id=sid, turn_id=turn_id, role="assistant", content="Already saved",
    ))
    runtime._append_event(sid, turn_id, "run_started", {"turn_id": turn_id})
    runtime._append_event(sid, turn_id, "text_message_content", {"message_id": "saved", "delta": "Already saved"})
    runtime._append_event(sid, turn_id, "text_message_start", {"message_id": "partial", "role": "assistant"})
    for text in ("Visible ", "partial answer"):
        runtime._append_event(sid, turn_id, "text_message_content", {"message_id": "partial", "delta": text})
    runtime._append_event(sid, turn_id, "internal_thought", {"message_id": "partial", "delta": "private reasoning"})
    if active_marker:
        runtime.sqlite_store.save_session(session.model_copy(update={"active_turn_id": turn_id}))

    last_before_restart = runtime.jsonl_store.read_events(sid)[-1].seq
    restarted = LearningHarnessRuntime(settings=settings, force_fake=True)
    assert restarted.get_session(sid)[0].active_turn_id is None
    recovered = restarted.jsonl_store.read_events(sid, after_seq=last_before_restart)
    assert [(event.type, event.seq) for event in recovered] == [
        ("text_message_end", last_before_restart + 1), ("run_error", last_before_restart + 2),
    ]
    messages = restarted.jsonl_store.read_messages(sid)
    assert [message.message_id for message in messages] == ["question", "saved", "partial"]
    assert messages[-1].partial and messages[-1].content == "Visible partial answer"
    replay = [event async for event in restarted.subscribe_stream(sid)]
    assert replay[-1].type == "run_error" and replay[-1].payload["recovered"]
    assert "private reasoning" not in str([event.model_dump() for event in replay])
    replay_seq = replay[-1].seq
    repeated = LearningHarnessRuntime(settings=settings, force_fake=True)
    assert len(repeated.jsonl_store.read_messages(sid)) == 3
    assert repeated.jsonl_store.read_events(sid)[-1].seq == replay_seq
    await repeated.submit_turn(sid, "Continue")
    await repeated.wait_for_turn(sid)
    events = repeated.jsonl_store.read_events(sid)
    assert events[-1].type == "run_finished"
    assert [event.seq for event in events] == list(range(1, len(events) + 1))


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal_saved", [True, False])
async def test_restart_clears_stale_marker_without_duplicating_terminal(tmp_path, terminal_saved):
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True, _env_file=None)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    session, _ = await runtime.create_session(topic="Startup boundary")
    runtime.sqlite_store.save_session(session.model_copy(update={"active_turn_id": "pending"}))
    if terminal_saved:
        runtime._append_event(session.session_id, "pending", "run_finished", {})
    restarted = LearningHarnessRuntime(settings=settings, force_fake=True)
    assert restarted.get_session(session.session_id)[0].active_turn_id is None
    assert restarted.jsonl_store.load_meta(session.session_id).active_turn_id is None
    terminals = [event for event in restarted.jsonl_store.read_events(session.session_id)
                 if event.type in ("run_finished", "run_error")]
    assert len(terminals) == 1
    assert terminals[0].type == ("run_finished" if terminal_saved else "run_error")


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["side_question", "create_session", "intake", "practice", "homework", "assess", "memory"])
async def test_mode_change_waits_for_all_generation_operations(tmp_path, monkeypatch, operation):
    monkeypatch.chdir(tmp_path)
    settings = HarnessSettings(
        lh_data_dir=str(tmp_path / "data"), fake_provider=True, llm_api_key="offline-fixture",
        llm_base_url="https://provider.test/v1", _env_file=tmp_path / ".env",
    )
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    session, _ = await runtime.create_session(topic="Concurrent generation")
    entered, release = asyncio.Event(), asyncio.Event()
    original = runtime.registry._fake.stream

    async def no_network(*args, **kwargs):
        raise AssertionError("No real provider calls allowed")

    async def hold_stream(**kwargs):
        entered.set()
        await release.wait()
        async for delta in original(**kwargs):
            yield delta

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    monkeypatch.setattr(runtime.registry._fake, "stream", hold_stream)
    if operation == "side_question":
        work = runtime.ask_side_question(session.session_id, "Explain a detail")
    elif operation == "create_session":
        work = runtime.create_session(topic="Another lesson")
    elif operation == "intake":
        work = runtime.interview_course(learner_id=session.learner_id, source_doc_ids=[],
                                        history=[{"role": "user", "content": "Study matrix products"}])
    elif operation == "practice":
        work = runtime.create_practice_session(source_session_id=session.session_id)
    elif operation == "homework":
        work = runtime.generate_homework_pack(session.session_id)
    else:
        job = (runtime.jobs.submit_assessment(session.session_id) if operation == "assess"
               else runtime.jobs.submit_memory_consolidation(session.session_id))
        work = runtime.jobs.await_job(job.job_id)
    task = asyncio.create_task(work)
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert runtime.generation_busy
        transport = httpx.ASGITransport(app=create_app(runtime=runtime), client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            denied = await client.patch("/api/settings", json={"fake_provider": False})
            assert denied.status_code == 409
            assert runtime.registry.force_fake and not (tmp_path / ".env").exists()
            release.set()
            await asyncio.wait_for(task, 10)
            assert not runtime.generation_busy
            assert (await client.patch("/api/settings", json={"fake_provider": False})).status_code == 200
    finally:
        release.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("cancelled", [True, False])
async def test_generation_tracking_releases_after_cancellation_or_error(tmp_path, monkeypatch, cancelled):
    runtime = LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True)
    entered, release = asyncio.Event(), asyncio.Event()

    async def interrupted_stream(**kwargs):
        entered.set()
        await release.wait()
        raise RuntimeError("fixture model error")
        yield

    monkeypatch.setattr(runtime.registry._fake, "stream", interrupted_stream)
    task = asyncio.create_task(runtime.create_session(topic="Failure cleanup"))
    await asyncio.wait_for(entered.wait(), 5)
    assert runtime.generation_busy
    if cancelled:
        task.cancel()
    else:
        release.set()
    with pytest.raises(asyncio.CancelledError if cancelled else RuntimeError):
        await task
    assert not runtime.generation_busy


@pytest.mark.asyncio
async def test_queued_background_jobs_block_model_switch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runtime = LearningHarnessRuntime(settings=HarnessSettings(
        lh_data_dir=str(tmp_path / "data"), lh_worker_concurrency=1, fake_provider=True,
        llm_api_key="offline-fixture", llm_base_url="https://provider.test/v1", _env_file=None,
    ), force_fake=True)
    session, _ = await runtime.create_session(topic="Queued memory")
    await runtime.jobs._semaphore.acquire()
    job = runtime.jobs.submit_memory_consolidation(session.session_id)
    try:
        assert runtime.generation_busy
        transport = httpx.ASGITransport(app=create_app(runtime=runtime), client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            assert (await client.patch("/api/settings", json={"fake_provider": False})).status_code == 409
        assert runtime.registry.force_fake and runtime.sqlite_store.get_job(job.job_id).status == "queued"
    finally:
        runtime.jobs._semaphore.release()
        await runtime.jobs.await_job(job.job_id)
    assert not runtime.generation_busy


@pytest.mark.asyncio
@pytest.mark.parametrize("quote_mode", ["exact", "different_excerpt", "padded"])
async def test_reassessment_deduplicates_normalized_evidence_per_answer(tmp_path, monkeypatch, quote_mode):
    runtime = LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True)
    session, _ = await runtime.create_session(topic="Matrix product")
    answer = "I take row two from A and column one from B, then compute their dot product."
    runtime.jsonl_store.append_message(CanonicalMessage(
        message_id="answer", session_id=session.session_id, turn_id="one-turn", role="user", content=answer,
    ))
    quotes = (["I take row two from A", "column one from B", "compute their dot product", answer]
              if quote_mode == "different_excerpt" else [(" " + answer + " ") if quote_mode == "padded" else answer] * 4)
    pending_quotes = iter(quotes + [answer])

    async def report(**kwargs):
        return LLMResult(content=json.dumps({
            "tone_score": 4, "structure_score": 4,
            "directive": {"action": "Ask for a reason", "trigger_condition": "Next problem",
                          "acceptance_check": "Learner explains"},
            "proposed_mastery_updates": [{
                "concept_id": "matrix", "concept_name": "Matrix product", "proposed_status": "mastered",
                "evidence_type": "independent_solve", "evidence_quote": next(pending_quotes), "solo_level": 4,
            }],
        }))

    monkeypatch.setattr(runtime.registry._fake, "complete", report)
    for _ in range(4):
        job = await runtime.jobs.await_job(runtime.jobs.submit_assessment(session.session_id).job_id)
        assert job.status == "completed", job.error
        learner = runtime.sqlite_store.get_full_learner_state(session.learner_id)
        state = learner.knowledge_states["matrix"]
        assert (state.interval_days, state.review_count) == (1, 1)
        assert all(evidence.turn_id == "one-turn" for evidence in learner.evidence_records)
    runtime.jsonl_store.append_message(CanonicalMessage(
        message_id="later-answer", session_id=session.session_id, turn_id="later-turn", role="user", content=answer,
    ))
    await runtime.jobs.await_job(runtime.jobs.submit_assessment(session.session_id).job_id)
    restarted = LearningHarnessRuntime(settings=runtime.settings, force_fake=True)
    state = restarted.sqlite_store.get_full_learner_state(session.learner_id).knowledge_states["matrix"]
    assert (state.interval_days, state.review_count) == (3, 2)


def test_projection_repairs_dangling_tool_calls_and_applies_compaction() -> None:
    history = [
        CanonicalMessage(message_id="m1", session_id="s1", role="user", content="Old turn 1"),
        CanonicalMessage(message_id="m2", session_id="s1", role="assistant", content="Old reply 1"),
        CanonicalMessage(
            message_id="m3",
            session_id="s1",
            role="assistant",
            content="Calling tool...",
            tool_calls=[ToolCallItem(tool_call_id="tc_dangling", name="highlight_source", arguments_json="{}")],
        ),
        CanonicalMessage(message_id="m4", session_id="s1", role="user", content="Latest turn"),
    ]
    compactions = [
        CompactionMarker(
            compaction_id="cmp_1",
            session_id="s1",
            cutoff_message_id="m2",
            cutoff_index=1,
            summary_text="Covered intro.",
        )
    ]
    side_chats = [
        SideChatExchange(
            exchange_id="sc_1",
            session_id="s1",
            question="What is d_k?",
            answer="Key vector dimension.",
        )
    ]
    projected = to_llm_messages(
        system_prompt="SYS",
        history=history,
        compactions=compactions,
        undelivered_side_chats=side_chats,
    )
    contents = [m.content for m in projected]
    assert not any("Old turn 1" in c for c in contents)
    assert any("Covered intro." in c for c in contents)
    assert any(m.role == "tool" and m.tool_call_id == "tc_dangling" for m in projected)
    assert any("[Side Question Reference" in c for c in contents)


@pytest.mark.parametrize("cutoff_index", [2, 3])
@pytest.mark.parametrize("known_message_id", [True, False])
def test_projection_restores_tool_group_split_by_existing_compaction(cutoff_index, known_message_id) -> None:
    history = [
        CanonicalMessage(message_id="old", session_id="s1", role="user", content="Earlier lesson"),
        CanonicalMessage(message_id="question", session_id="s1", role="user", content="Explain this"),
        CanonicalMessage(message_id="calls", session_id="s1", role="assistant", visibility="internal", tool_calls=[
            ToolCallItem(tool_call_id="board", name="patch_whiteboard"),
            ToolCallItem(tool_call_id="signal", name="log_learning_signal"),
        ]),
        CanonicalMessage(message_id="r1", session_id="s1", role="tool", tool_call_id="board", content="Board saved"),
        CanonicalMessage(message_id="r2", session_id="s1", role="tool", tool_call_id="signal", content="Signal saved"),
        CanonicalMessage(message_id="latest", session_id="s1", role="user", content="Continue"),
    ]
    marker = CompactionMarker(
        compaction_id="cmp_split", session_id="s1", cutoff_index=cutoff_index,
        cutoff_message_id=history[cutoff_index].message_id if known_message_id else "missing",
        summary_text="Earlier lesson summary",
    )
    original = [message.model_dump() for message in history]
    projected = to_llm_messages(system_prompt="SYS", history=history, compactions=[marker], undelivered_side_chats=[])
    assert [message.role for message in projected] == ["system", "system", "assistant", "tool", "tool", "user"]
    assert [message.content for message in projected if message.role == "tool"] == ["Board saved", "Signal saved"]
    assert [message.model_dump() for message in history] == original
    assert marker.cutoff_index == cutoff_index


def test_projection_drops_orphans_and_repairs_results_before_next_turn() -> None:
    history = [
        CanonicalMessage(message_id="orphan", session_id="s1", role="tool", tool_call_id="unknown", content="Orphan"),
        CanonicalMessage(message_id="calls", session_id="s1", role="assistant", tool_calls=[
            ToolCallItem(tool_call_id="first", name="patch_whiteboard"),
            ToolCallItem(tool_call_id="second", name="direct_stage"),
        ]),
        CanonicalMessage(message_id="event", session_id="s1", role="system_event", content="internal event"),
        CanonicalMessage(message_id="r2", session_id="s1", role="tool", visibility="internal", tool_call_id="second", content="Done"),
        CanonicalMessage(message_id="unrelated", session_id="s1", role="tool", tool_call_id="unknown", content="Unrelated"),
        CanonicalMessage(message_id="latest", session_id="s1", role="user", content="New question"),
        CanonicalMessage(message_id="late", session_id="s1", role="tool", tool_call_id="first", content="Late result"),
    ]
    projected = to_llm_messages(system_prompt="SYS", history=history, compactions=[], undelivered_side_chats=[])
    assert [message.role for message in projected] == ["system", "assistant", "tool", "tool", "user"]
    assert [(message.tool_call_id, message.content) for message in projected if message.role == "tool"] == [
        ("first", "[Interrupted tool call recovered cleanly]"), ("second", "Done"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("keep_recent", [2, 3])
async def test_compaction_keeps_parallel_tool_calls_with_their_results(keep_recent) -> None:
    history = [
        CanonicalMessage(message_id="old", session_id="s1", role="user", content="Earlier question"),
        CanonicalMessage(message_id="reply", session_id="s1", role="assistant", content="Earlier explanation"),
        CanonicalMessage(message_id="calls", session_id="s1", role="assistant", tool_calls=[
            ToolCallItem(tool_call_id="first", name="patch_whiteboard"),
            ToolCallItem(tool_call_id="second", name="direct_stage"),
        ]),
        CanonicalMessage(message_id="r1", session_id="s1", role="tool", tool_call_id="first", content="Done"),
        CanonicalMessage(message_id="r2", session_id="s1", role="tool", tool_call_id="second", content="Done"),
        CanonicalMessage(message_id="latest", session_id="s1", role="user", content="Continue"),
    ]
    marker = await CompactionManager(keep_recent_messages=keep_recent).compact(
        session_id="s1", history=history, compactions=[], provider=FakeLLMProvider(), model_name="fake-cheap",
    )
    assert marker is not None
    assert marker.cutoff_message_id == "reply"
    assert marker.cutoff_index == 1
    # Repeating compaction must not pay to summarize an empty segment before the same tool group.
    repeated = await CompactionManager(keep_recent_messages=keep_recent).compact(
        session_id="s1", history=history, compactions=[marker], provider=FakeLLMProvider(), model_name="fake-cheap",
    )
    assert repeated is None


@pytest.mark.asyncio
async def test_compaction_skips_when_no_complete_tool_group_can_be_summarized() -> None:
    history = [
        CanonicalMessage(message_id="calls", session_id="s1", role="assistant", tool_calls=[
            ToolCallItem(tool_call_id="first", name="patch_whiteboard"),
        ]),
        CanonicalMessage(message_id="result", session_id="s1", role="tool", tool_call_id="first", content="Done"),
        CanonicalMessage(message_id="latest", session_id="s1", role="user", content="Continue"),
    ]
    marker = await CompactionManager(keep_recent_messages=2).compact(
        session_id="s1", history=history, compactions=[], provider=FakeLLMProvider(), model_name="fake-cheap",
    )
    assert marker is None


@pytest.mark.asyncio
async def test_state_machine_p6_transfer_protection_and_p13_hint_ladder(tmp_path: Path) -> None:
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    session, bp = await runtime.create_session(topic="Attention", learner_id="l_sm")

    # P6: First transfer-variant struggle does not penalize same-class attempts
    s1, out1 = LessonStateMachine.record_attempt(bp, session, succeeded=False, is_transfer_variant=True)
    assert s1.same_class_attempts == 0
    assert out1.hint_level == 1

    # Two consecutive same-class failures hot-swap fallback card
    s2, _ = LessonStateMachine.record_attempt(bp, s1, succeeded=False, is_transfer_variant=False)
    s3, out3 = LessonStateMachine.record_attempt(bp, s2, succeeded=False, is_transfer_variant=False)
    assert out3.using_fallback_card is True
    assert out3.hint_level == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("tail", [b'{"payload":', '{"delta":"\u4e2d'.encode("utf-8")[:-1]],
                         ids=["partial-json", "partial-utf8"])
@pytest.mark.parametrize("has_reply", [False, True], ids=["no-reply", "partial-reply"])
async def test_restart_recovers_torn_event_log_on_first_boot(tmp_path, tail, has_reply):
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True, _env_file=None)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    session, _ = await runtime.create_session(topic="Torn event log")
    sid, turn_id = session.session_id, "interrupted"
    last = runtime._append_event(sid, turn_id, "run_started", {"turn_id": turn_id})
    if has_reply:
        runtime._append_event(sid, turn_id, "text_message_start", {"message_id": "partial", "role": "assistant"})
        last = runtime._append_event(sid, turn_id, "text_message_content", {
            "message_id": "partial", "delta": "Visible reply",
        })
    path = runtime.jsonl_store.session_dir(sid) / "events.jsonl"
    with path.open("ab") as fh:
        fh.write(tail)
    before = path.read_bytes()

    first = LearningHarnessRuntime(settings=settings, force_fake=True)
    recovered_events = first.jsonl_store.read_events(sid, after_seq=last.seq)
    types = ["text_message_end", "run_error"] if has_reply else ["run_error"]
    assert [(e.seq, e.type, e.turn_id) for e in recovered_events] == [
        (last.seq + offset, event_type, turn_id) for offset, event_type in enumerate(types, start=1)
    ]
    assert recovered_events[-1].payload["recovered"] is True
    messages = first.jsonl_store.read_messages(sid)
    assert [(m.message_id, m.content, m.partial) for m in messages if m.turn_id == turn_id] == (
        [("partial", "Visible reply", True)] if has_reply else []
    )
    after = path.read_bytes()
    assert after.startswith(before + b"\n")

    second = LearningHarnessRuntime(settings=settings, force_fake=True)
    assert path.read_bytes() == after
    assert second.jsonl_store.read_messages(sid) == messages


@pytest.mark.asyncio
async def test_restart_keeps_complete_terminal_event_without_final_newline(tmp_path):
    settings = HarnessSettings(lh_data_dir=str(tmp_path), fake_provider=True, _env_file=None)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    session, _ = await runtime.create_session(topic="Complete final event")
    sid, turn_id = session.session_id, "finished"
    runtime._append_event(sid, turn_id, "run_started", {"turn_id": turn_id})
    terminal = runtime._append_event(sid, turn_id, "run_finished", {"turn_id": turn_id})
    path = runtime.jsonl_store.session_dir(sid) / "events.jsonl"
    path.write_bytes(path.read_bytes().rstrip(b"\r\n"))

    first = LearningHarnessRuntime(settings=settings, force_fake=True)
    assert first.jsonl_store.read_events(sid)[-1] == terminal
    next_event = first._append_event(sid, None, "internal_thought", {})
    assert first.jsonl_store.read_events(sid, after_seq=terminal.seq - 1) == [terminal, next_event]
