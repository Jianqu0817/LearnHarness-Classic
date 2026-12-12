"""What the learner sees versus what is retained for replay and debugging."""

import json

import pytest

from src.harness.course_workspace import CourseWorkspace
from src.harness.models.session import CanonicalMessage
from src.harness.output_filter import StreamChannelSplitter
from src.harness.providers.base import StreamDelta
from src.harness.providers.fake_provider import FakeLLMProvider
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime, MAX_TOOL_ROUNDS


class ClassroomModel(FakeLLMProvider):
    provider_name = "classroom-test"

    async def stream(self, *, messages, tools=None, **kwargs):
        if not tools:
            async for delta in super().stream(messages=messages, tools=tools, **kwargs):
                yield delta
        elif messages[-1].role == "tool":
            yield StreamDelta(text_delta="这一段给出了定义。")
        elif messages[-1].content == "看材料":
            yield StreamDelta(text_delta="我先调用 `highlight_source` 工具定位原文。")
            yield StreamDelta(tool_call_index=0, tool_call_id="ref", tool_name="highlight_source",
                              tool_args_delta='{"query":"矩阵"}')
        else:
            yield StreamDelta(thinking_delta="原生推理。")
            for chunk in ["先预测。<thi", "nk>核对证据</th", "ink>（MS_", "024）再验证。"]:
                yield StreamDelta(text_delta=chunk)


async def classroom(tmp_path, monkeypatch):
    rt = LearningHarnessRuntime(settings=HarnessSettings(lh_data_dir=str(tmp_path), _env_file=None), force_fake=True)
    model = ClassroomModel()
    monkeypatch.setattr(rt.registry, "get_provider", lambda slot: (model, "classroom-test"))
    doc = rt.grounding.ingest_text(title="练习", text="矩阵乘法的定义。")
    session, _ = await rt.create_session(topic="矩阵", source_doc_ids=[doc.doc_id])
    return rt, session.session_id


def test_splitter_preserves_visible_text_and_splits_fragmented_tags():
    splitter = StreamChannelSplitter()
    parts = [splitter.feed(c) for c in "甲 <think>inner A</think> & <internal>inner B</internal> 乙<3"]
    parts.append(splitter.flush())
    assert "".join(public for public, _ in parts) == "甲  &  乙<3"
    assert "".join(private for _, private in parts) == "inner Ainner B"


async def test_stream_and_journal_keep_distinct_outputs(tmp_path, monkeypatch):
    rt, sid = await classroom(tmp_path, monkeypatch)
    seq = rt.jsonl_store.next_event_seq(sid) - 1
    await rt.submit_turn(sid, "继续")
    live = [e async for e in rt.subscribe_stream(sid, after_seq=seq)]
    visible = "".join(e.payload["delta"] for e in live if e.type == "text_message_content")
    assert "先预测。" in visible and "再验证。" in visible
    assert not any(s in visible for s in ("推理", "核对证据", "MS_024", "<think>"))
    assert all(e.visibility == "user" for e in live)
    audit = [e async for e in rt.subscribe_stream(sid, after_seq=seq, include_internal=True)]
    thoughts = "".join(e.model_dump_json() for e in audit if e.type == "internal_thought")
    assert "原生推理。" in thoughts and "核对证据" in thoughts
    assert any(e.visibility == "internal" and e.payload.get("raw_content") ==
               "先预测。<think>核对证据</think>（MS_024）再验证。" for e in audit)
    assistant = next(m for m in rt.jsonl_store.read_messages(sid) if m.role == "assistant" and m.content)
    assert assistant.content == visible and "核对证据" in assistant.internal_thought
    assert "原生推理。" in assistant.internal_thought
    assert assistant.metadata["raw_content"] == "先预测。<think>核对证据</think>（MS_024）再验证。"


async def test_workspace_hides_internal_records_but_system_log_retains_them(tmp_path, monkeypatch):
    rt, sid = await classroom(tmp_path, monkeypatch)
    for msg_id, visibility, text in [("hidden", "internal", "选卡策略"), ("shown", "user", "试算（MS_024）。")]:
        rt.jsonl_store.append_message(CanonicalMessage(
            message_id=msg_id, session_id=sid, role="assistant", content=text, visibility=visibility,
            internal_thought="需要旁证",
        ))
    _, bp = rt.get_session(sid)
    bp.stages[0].title = "矩阵练习（GD_003）<internal>选卡策略</internal>"
    rt.sqlite_store.save_blueprint(bp, session_id=sid)
    desk = CourseWorkspace(rt)
    assert desk.view(sid)["stages"][0] == "矩阵练习"
    view = json.dumps(desk.view(sid), ensure_ascii=False)
    assert "试算" in view and not any(s in view for s in ("选卡策略", "需要旁证", "MS_024"))
    log = desk.system_log(sid)
    assert all(s in log for s in ("选卡策略", "需要旁证", "contract", "bound_card_ids"))


async def test_tool_prelude_never_reaches_the_learner_when_an_answer_follows(tmp_path, monkeypatch):
    rt, sid = await classroom(tmp_path, monkeypatch)
    await rt.submit_turn(sid, "看材料")
    await rt.wait_for_turn(sid)
    events = [e async for e in rt.subscribe_stream(sid)]
    visible = "".join(e.payload["delta"] for e in events if e.type == "text_message_content")
    assert visible == "这一段给出了定义。"
    assert not any(e.type.startswith("tool_call_") for e in events)
    assert any(e.type == "source_highlight" for e in events)
    assert "highlight_source" in CourseWorkspace(rt).system_log(sid)


@pytest.mark.parametrize("delivery", ["thinking_only", "tool_budget", "empty_board", "interaction_card", "whiteboard"])
async def test_terminal_event_reflects_what_the_learner_receives(tmp_path, monkeypatch, delivery):
    rt, sid = await classroom(tmp_path, monkeypatch)
    model, _ = rt.registry.get_fast_provider()
    calls = 0

    async def stream(**_):
        nonlocal calls
        calls += 1
        if delivery == "tool_budget":
            yield StreamDelta(tool_call_index=0, tool_call_id=f"call_{calls}", tool_name="log_learning_signal",
                              tool_args_delta='{"succeeded":true}')
        elif delivery == "interaction_card" and calls == 1:
            yield StreamDelta(tool_call_index=0, tool_call_id="card", tool_name="emit_interaction_card",
                              tool_args_delta='{"title":"先判断","prompt":"矩阵乘法可以交换左右矩阵吗？"}')
        elif delivery in {"empty_board", "whiteboard"} and calls == 1:
            args = "{}" if delivery == "empty_board" else '{"nodes":[{"id":"row","label":"左矩阵的行"}]}'
            yield StreamDelta(tool_call_index=0, tool_call_id="board", tool_name="patch_whiteboard",
                              tool_args_delta=args)
        yield StreamDelta(thinking_delta="内部判断。", completion_tokens=12)

    monkeypatch.setattr(model, "stream", stream)
    seq = rt.jsonl_store.next_event_seq(sid) - 1
    turn_id = await rt.submit_turn(sid, "可以举个例子吗？")
    live = [e async for e in rt.subscribe_stream(sid, after_seq=seq)]

    reopened, _ = rt.get_session(sid)
    assert reopened.active_turn_id is None
    replay = [e async for e in rt.subscribe_stream(sid, after_seq=seq)]
    assert replay == live
    assert all(e.turn_id == turn_id for e in live)
    assert not any(e.type == "text_message_content" for e in live)
    assert not any(m.role == "assistant" and m.visibility == "user" for m in rt.jsonl_store.read_messages(sid))

    if delivery in {"interaction_card", "whiteboard"}:
        artifact_type = "interaction_card" if delivery == "interaction_card" else "whiteboard_patch"
        assert any(e.type == artifact_type for e in live)
        assert live[-1].type == "run_finished" and not live[-1].payload["aborted"]
    else:
        expected_calls = {"thinking_only": 1, "tool_budget": MAX_TOOL_ROUNDS, "empty_board": 2}[delivery]
        assert calls == expected_calls
        assert live[-1].type == "run_error" and "重试" in live[-1].payload["error"]
        assert not any(e.type == "whiteboard_patch" for e in live)


@pytest.mark.parametrize("recovered", [True, False])
async def test_only_reasoning_at_output_limit_gets_one_text_only_recovery(tmp_path, monkeypatch, recovered):
    rt, sid = await classroom(tmp_path, monkeypatch)
    model, _ = rt.registry.get_fast_provider()
    requests = []
    learner_question = "矩阵为什么不能随意交换乘法顺序？"

    async def stream(*, messages, tools=None, **kwargs):
        requests.append((messages, tools))
        if len(requests) == 2 and recovered:
            yield StreamDelta(text_delta="先看形状：左矩阵的列数要等于右矩阵的行数。")
            yield StreamDelta(prompt_tokens=500, completion_tokens=22, stop_reason="end_turn")
        else:
            yield StreamDelta(thinking_delta="仅内部推理，不是讲解。")
            yield StreamDelta(prompt_tokens=400, completion_tokens=2048, stop_reason="max_tokens")

    monkeypatch.setattr(model, "stream", stream)
    seq = rt.jsonl_store.next_event_seq(sid) - 1
    await rt.submit_turn(sid, learner_question)
    events = [event async for event in rt.subscribe_stream(sid, after_seq=seq)]
    assert len(requests) == 2 and requests[0][1] and requests[1][1] is None
    assert requests[0][0][1:] == requests[1][0][1:]
    assert "仅内部推理" not in "".join(message.content for message in requests[1][0])
    messages = rt.jsonl_store.read_messages(sid)
    assert sum(m.role == "user" and m.content == learner_question for m in messages) == 1
    reply = "".join(event.payload["delta"] for event in events if event.type == "text_message_content")
    if recovered:
        assert reply == "先看形状：左矩阵的列数要等于右矩阵的行数。"
        assert events[-1].type == "run_finished"
        assert sum(m.role == "assistant" and m.visibility == "user" for m in messages) == 1
    else:
        assert reply == "" and events[-1].type == "run_error"
        assert "输出长度上限" in events[-1].payload["error"]
    assert rt.get_session(sid)[0].active_turn_id is None


@pytest.mark.parametrize("failure", ["invalid_tool_json", "empty_after_read"])
async def test_failed_tool_or_research_prelude_needs_a_real_answer(tmp_path, monkeypatch, failure):
    rt, sid = await classroom(tmp_path, monkeypatch)
    model, _ = rt.registry.get_fast_provider()
    source = rt.get_session(sid)[0].source_doc_ids[0]
    requests = []

    async def stream(*, tools=None, **kwargs):
        requests.append(tools)
        if len(requests) == 1:
            yield StreamDelta(text_delta="我先找一下原文。")
            if failure == "invalid_tool_json":
                yield StreamDelta(tool_call_index=0, tool_call_id="bad", tool_name="patch_whiteboard",
                                  tool_args_delta='{"action":')
                yield StreamDelta(done=True, stop_reason="invalid_tool_json")
            else:
                yield StreamDelta(tool_call_index=0, tool_call_id="lookup", tool_name="read_course_document",
                                  tool_args_delta=json.dumps({"doc_id": source}))
        elif tools:
            yield StreamDelta(done=True, stop_reason="max_tokens")
        else:
            yield StreamDelta(text_delta="原文讨论的是矩阵乘法。")

    monkeypatch.setattr(model, "stream", stream)
    await rt.submit_turn(sid, "第一个概念是什么？")
    await rt.wait_for_turn(sid)
    events = rt.jsonl_store.read_events(sid)
    assert requests[-1] is None and requests.count(None) == 1
    assert events[-1].type == "run_finished"
    assert not any(e.type == "whiteboard_patch" for e in events)
    assert rt.jsonl_store.read_messages(sid)[-1].content == "原文讨论的是矩阵乘法。"
