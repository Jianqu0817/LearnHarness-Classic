"""Offline checks of source research and its two course entry points."""

import json
from functools import partial

import httpx
import pytest

from src.grounding import research
from src.harness.course_workspace import CourseWorkspace
from src.harness.providers.base import StreamDelta
from src.harness.providers.fake_provider import FakeLLMProvider
from src.harness.providers.registry import HarnessSettings
from src.harness.runtime import LearningHarnessRuntime


PAPER_URL = "https://93.184.216.34/paper"
WEB_URL = "https://93.184.216.34/explainer"
EXCERPT = "A sliding window only retains recent tokens in the attention cache."
WEB_EXCERPT = "Window size therefore determines the maximum number of cached tokens."
QUESTION = "请查一下滑动窗口如何影响缓存。"


class LessonProvider(FakeLLMProvider):
    provider_name = "lesson-test"
    designer_excerpts = ""
    tool_sources = None

    async def stream(self, *, messages, tools=None, **kwargs):
        if "## Confirmed intake handoff" in messages[0].content:
            self.designer_excerpts = json.loads(messages[-1].content)["source_excerpts"]
        if messages[-1].role == "tool" and messages[-1].name == "research_topic":
            self.tool_sources = json.loads(messages[-1].content)["sources"]
            yield StreamDelta(text_delta="窗口只保留最近的词元。")
        elif "OUTPUT_ROLE: COURSE_RESEARCH_QUERIES" in messages[0].content:
            yield StreamDelta(text_delta='["sliding window cache", "cached tokens in attention"]')
        elif tools and messages[-1].content == QUESTION:
            assert "research_topic" in {tool.name for tool in tools}
            yield StreamDelta(
                tool_call_index=0, tool_call_id="call_research", tool_name="research_topic",
                tool_args_delta=json.dumps({"query": "sliding window cache", "prefer_academic": True}),
            )
        else:
            async for delta in super().stream(messages=messages, tools=tools, **kwargs):
                yield delta


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    settings = HarnessSettings(lh_data_dir=str(tmp_path), lh_enable_web_research=True, _env_file=None)
    runtime = LearningHarnessRuntime(settings=settings, force_fake=True)
    provider = LessonProvider()
    monkeypatch.setattr(runtime.registry, "get_provider", lambda slot: (provider, "lesson-test"))
    return runtime, provider


@pytest.fixture
def research_sources(monkeypatch):
    paper = research.ResearchSource(
        title="Sliding window cache", url=PAPER_URL, source_kind="arxiv",
        published_at="2026-06-12", summary=EXCERPT,
    )
    duplicate = paper.model_copy(update={"source_kind": "openalex"})
    web = research.ResearchSource(title="Window cache explained", url=WEB_URL, tier="tier3", source_kind="web")
    web_duplicate = paper.model_copy(update={"tier": "tier3", "source_kind": "web"})

    async def arxiv(*args, **kwargs):
        return [paper]

    async def openalex(*args, **kwargs):
        return [duplicate]

    async def web_search(*args, **kwargs):
        return [web_duplicate, web]

    monkeypatch.setattr(research, "search_arxiv", arxiv)
    monkeypatch.setattr(research, "search_openalex", openalex)
    monkeypatch.setattr(research, "search_web", web_search)

    def respond(request):
        if request.url.path == "/paper":
            body = EXCERPT + " Evicted keys and values cannot participate in later queries."
        elif request.url.path == "/explainer":
            body = WEB_EXCERPT
        else:
            raise AssertionError(f"Unexpected HTTP request to {request.url}")
        text = " ".join([body] * 12)
        return httpx.Response(200, text=f"<html><body><article><p>{text}</p></article></body></html>")

    monkeypatch.setattr(research.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)))


async def test_research_deduplicates_and_ingests_ranked_sources(lesson, research_sources):
    runtime, provider = lesson
    result = await research.CurriculumResearcher().research_topic(
        "sliding window cache", "explain cache memory", provider, "lesson-test", runtime.grounding,
    )
    assert [(source.url, source.tier) for source in result.sources] == [(PAPER_URL, "tier3"), (WEB_URL, "tier3")]
    docs = [runtime.grounding.get_document(doc_id) for doc_id in result.doc_ids]
    assert [doc.tier for doc in docs] == ["tier3", "tier3"]
    assert docs[0].source_url == PAPER_URL and docs[0].published_at == "2026-06-12"
    assert EXCERPT in docs[0].chunks[0].text
    assert WEB_EXCERPT in docs[1].chunks[0].text


async def test_fetch_page_rejects_private_and_local_urls(research_sources):
    for url in ("http://localhost/private", "http://127.0.0.1/private", "http://10.0.0.1/private", "file:///C:/private.txt"):
        with pytest.raises(ValueError):
            await research.fetch_page_text(url)


async def test_prepare_researches_without_attachments_before_design(lesson, research_sources):
    runtime, provider = lesson
    desk = CourseWorkspace(runtime)
    course_id = desk.new_course()
    draft = desk.store.get_intake(course_id)
    assert not draft.source_doc_ids
    draft.title = "sliding window cache"
    draft.decision = {
        "ready": True, "goal": "解释窗口怎样限制缓存", "level": "懂基本注意力",
        "materials": "由老师查论文", "reply": "会先找相关论文。", "scenario": "paper",
        "target_depth": "apply", "needs_web_research": True,
    }
    desk.store.save_intake(draft)
    await desk.prepare(course_id)
    session, blueprint = runtime.get_session(course_id)
    assert session.source_doc_ids and session.source_doc_ids == blueprint.source_doc_ids
    assert EXCERPT in provider.designer_excerpts and "tier3" in provider.designer_excerpts.lower()


async def test_teacher_research_tool_attaches_sources_and_returns_tiered_excerpt(lesson, research_sources):
    runtime, provider = lesson
    session, _ = await runtime.create_session(topic="sliding window cache")
    assert not session.source_doc_ids
    await runtime.submit_turn(session.session_id, QUESTION)
    await runtime.wait_for_turn(session.session_id)
    updated, _ = runtime.get_session(session.session_id)
    assert provider.tool_sources
    assert {source["doc_id"] for source in provider.tool_sources} <= set(updated.source_doc_ids)
    paper = next(source for source in provider.tool_sources if source["source_url"] == PAPER_URL)
    assert paper["tier"] == "tier3" and EXCERPT in paper["quote"]
    messages = runtime.jsonl_store.read_messages(session.session_id)
    assert any("窗口只保留最近的词元" in message.content for message in messages)
