"""Regression tests for Track A. Model calls and settings writes stay local to fixtures."""

import asyncio
import os
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import BadRequestError
from pydantic import SecretStr
from starlette.requests import ClientDisconnect

from src.api import app as api
from src.harness.providers import registry as provider_registry
from src.harness.providers.anthropic_provider import AnthropicProvider
from src.harness.providers.base import ModelSlot, ProviderMessage
from src.harness.providers.openai_compat import OpenAICompatProvider
from src.harness.providers.registry import HarnessSettings, ProviderRegistry
from src.harness.runtime import LearningHarnessRuntime


@pytest.fixture
def runtime(tmp_path):
    return LearningHarnessRuntime(
        settings=HarnessSettings(lh_data_dir=str(tmp_path / "data"), lh_worker_concurrency=1, _env_file=None),
        force_fake=True,
    )


async def test_parallel_anthropic_tool_results_share_one_message(monkeypatch):
    captured = []

    class Stream:
        async def __aiter__(self):
            yield SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text="ok"))

        async def get_final_message(self):
            return SimpleNamespace(stop_reason="end_turn")

    @asynccontextmanager
    async def stream(**kwargs):
        captured.extend(kwargs["messages"])
        yield Stream()

    provider = AnthropicProvider(api_key="fixture")
    monkeypatch.setattr(provider._client.messages, "stream", stream)
    calls = [{"id": name, "function": {"name": "lookup", "arguments": "{}"}} for name in ("first", "second")]
    try:
        result = await provider.complete(model="fixture", messages=[
            ProviderMessage(role="assistant", tool_calls=calls),
            ProviderMessage(role="tool", tool_call_id="first", content="one"),
            ProviderMessage(role="tool", tool_call_id="second", content="two"),
            ProviderMessage(role="user", content="follow-up"),
        ])
    finally:
        await provider.aclose()
    assert result.content == "ok"
    assert [message["role"] for message in captured] == ["assistant", "user", "user"]
    assert captured[1]["content"] == [
        {"type": "tool_result", "tool_use_id": "first", "content": "one"},
        {"type": "tool_result", "tool_use_id": "second", "content": "two"},
    ]
    assert captured[2]["content"] == "follow-up"


async def test_openai_retries_a_400_before_streaming_without_stream_options(monkeypatch, caplog):
    provider = OpenAICompatProvider(api_key="fixture")
    calls = []
    bad_request = BadRequestError(
        "Unsupported argument", body=None,
        response=httpx.Response(400, request=httpx.Request("POST", "https://provider.test/v1/chat/completions")),
    )

    async def chunks():
        yield SimpleNamespace(choices=[SimpleNamespace(
            finish_reason=None, delta=SimpleNamespace(content="ok"),
        )])

    async def create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise bad_request
        return chunks()

    monkeypatch.setattr(provider._client.chat.completions, "create", create)
    try:
        result = await provider.complete(messages=[], model="fixture")
    finally:
        await provider.aclose()
    assert result.content == "ok"
    assert len(calls) == 2 and calls[0]["stream_options"] == {"include_usage": True}
    assert {key: value for key, value in calls[0].items() if key != "stream_options"} == calls[1]
    assert "retrying without stream_options" in caplog.text


async def test_provider_registry_reuses_and_closes_clients_by_configuration():
    settings = HarnessSettings(
        llm_api_key="fixture-a", llm_base_url="https://provider.test/v1",
        llm_model="glm-5.4", llm_cheap_model="qwen-plus", _env_file=None,
    )
    registry = ProviderRegistry(settings)
    try:
        first, _ = registry.get_provider()
        assert registry.get_provider(ModelSlot.CHEAP) == (first, "qwen-plus")
        settings.llm_api_key = SecretStr("fixture-b")
        rotated, _ = registry.get_provider()
        assert rotated is not first

        settings.llm_base_url = "https://open.bigmodel.cn/api/anthropic/"
        live, _ = registry.get_provider()
        planner, _ = registry.get_blueprint_provider()
        assert planner is not live and planner.blueprint_effort == "low"
        assert registry.get_planning_provider(ModelSlot.CHEAP)[1] == "qwen-plus"
        settings.llm_cheap_model = "glm-5.3-flash"
        assert registry.get_planning_provider(ModelSlot.CHEAP) == (planner, "glm-5.3-flash")
        assert registry.get_fast_provider() == (planner, "glm-5.4")
        assert registry.get_blueprint_provider()[0] is planner
        settings.lh_anthropic_max_tokens = 512
        shorter, _ = registry.get_blueprint_provider()
        assert shorter is not planner and shorter.max_tokens == 512
        assert registry.estimate_cost_usd("glm-5.4", 1_000_000, 0) == 1.4
        settings.lh_model_prices_usd_per_mtok = {"glm-5.4": (0.5, 0.8)}
        assert registry.estimate_cost_usd("glm-5.4", 1_000_000, 0) == 0.5
    finally:
        await registry.aclose()
    assert all(provider._client.is_closed() for provider in (first, rotated, live, planner, shorter))
    try:
        assert registry.get_provider()[0] is not live
    finally:
        await registry.aclose()


@pytest.mark.parametrize(("url", "peer", "headers"), [
    ("http://example.test", "127.0.0.1", {}),
    ("http://127.0.0.1", "127.0.0.1", {"Origin": "https://example.test"}),
    ("http://127.0.0.1", "192.0.2.10", {}),
])
def test_grounding_ingest_requires_local_host_origin_and_peer(runtime, url, peer, headers):
    with TestClient(api.create_app(runtime=runtime), base_url=url, client=(peer, 50000)) as client:
        response = client.post("/api/grounding/ingest", headers=headers, json={"title": "Fixture", "text": "Notes"})
    assert response.status_code == 403
    assert not list(runtime.grounding.grounding_dir.iterdir())


def test_limited_planning_returns_actionable_status_without_provider_body(runtime, monkeypatch):
    async def limited(**kwargs):
        raise api.AnthropicStatusError(
            "private-provider-body",
            response=httpx.Response(429, request=httpx.Request("POST", "https://provider.test")),
            body=None,
        )

    monkeypatch.setattr(runtime.designer, "compile_lesson", limited)
    with TestClient(api.create_app(runtime=runtime)) as client:
        result = client.post("/api/sessions", json={"topic": "概率论"})
        assert result.status_code == 429 and "限流" in result.json()["detail"]
        assert "private-provider-body" not in result.text


async def test_slow_pdf_ingest_does_not_block_health_or_allow_reset(runtime, monkeypatch):
    import threading

    entered, resume = threading.Event(), threading.Event()
    ingest = runtime.grounding.ingest_file

    def read_file(*args, **kwargs):
        entered.set()
        assert resume.wait(5)
        return ingest(*args, **kwargs)

    monkeypatch.setattr(runtime.grounding, "ingest_file", read_file)
    paper = runtime.data_dir / "sample.txt"
    paper.write_text("条件概率", encoding="utf-8")
    transport = httpx.ASGITransport(app=api.create_app(runtime=runtime))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        pending = asyncio.create_task(client.post("/api/grounding/ingest", json={"file_path": str(paper)}))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            assert runtime.generation_busy and not pending.done()
            assert (await client.get("/api/health")).status_code == 200
        finally:
            resume.set()
        assert (await pending).status_code == 200
        assert not runtime.generation_busy


def test_dotenv_read_and_write_use_the_same_file_after_chdir(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    startup = tmp_path / "startup"
    startup.mkdir()
    env = startup / ".env"
    env.write_text("LLM_MODEL=before-startup\n", encoding="utf-8")
    monkeypatch.chdir(startup)
    settings = HarnessSettings(lh_data_dir=str(tmp_path / "data"), fake_provider=True)
    monkeypatch.chdir(tmp_path)
    app = api.create_app(settings=settings)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/settings").json()["llm_model"] == "before-startup"
        assert client.patch("/api/settings", json={"llm_model": "after-startup"}).status_code == 200
    assert HarnessSettings(_env_file=env).llm_model == "after-startup"
    assert not (tmp_path / ".env").exists()


def test_dotenv_defaults_to_repo_or_frozen_data_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".env").write_text("LLM_MODEL=repo-fixture\n", encoding="utf-8")
    monkeypatch.setattr(provider_registry, "__file__", str(repo / "src/harness/providers/registry.py"))
    assert HarnessSettings().llm_model == "repo-fixture"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    data = tmp_path / "workbench" / "data"
    data.mkdir(parents=True)
    legacy = data.parent / ".env"
    legacy.write_text("LLM_MODEL=installed-legacy\n", encoding="utf-8")
    assert HarnessSettings(lh_data_dir=str(data)).dotenv_path == legacy
    env = data / ".env"
    env.write_text("LLM_MODEL=installed-data\n", encoding="utf-8")
    settings = HarnessSettings(lh_data_dir=str(data))
    assert settings.dotenv_path == env
    assert settings.llm_model == "installed-data"


async def test_job_handles_are_reclaimed_and_lifespan_cancels_pending_work(runtime):
    session, _ = await runtime.create_session(topic="Local memory fixture")
    completed = runtime.jobs.submit_memory_consolidation(session.session_id)
    assert (await runtime.jobs.await_job(completed.job_id)).status == "completed"
    assert completed.job_id not in runtime.jobs._tasks

    app = api.create_app(runtime=runtime)
    async with app.router.lifespan_context(app):
        await runtime.jobs._semaphore.acquire()
        pending = runtime.jobs.submit_memory_consolidation(session.session_id)
        task = runtime.jobs._tasks[pending.job_id]
        assert not task.done()
    assert task.cancelled() and not runtime.jobs._tasks
    assert runtime.sqlite_store.get_job(pending.job_id).status == "queued"


@pytest.mark.parametrize("disconnect", [False, True])
async def test_sse_idle_heartbeat_preserves_subscription_and_cleans_up(runtime, monkeypatch, disconnect):
    monkeypatch.setattr(api, "_SSE_HEARTBEAT_SECONDS", 0.02)
    session, _ = await runtime.create_session(topic="Idle fixture")
    route = f"/api/sessions/{session.session_id}/stream"
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": route, "raw_path": route.encode(),
        "query_string": b"", "headers": [], "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 80),
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)
        if message.get("body") == b": keep-alive\n\n":
            assert runtime._subscribers[session.session_id]
            if disconnect:
                raise OSError("fixture disconnected")
            runtime._append_event(session.session_id, "fixture-turn", "run_finished", {"aborted": False})

    request = api.create_app(runtime=runtime)(scope, receive, send)
    if disconnect:
        with pytest.raises(ClientDisconnect):
            await asyncio.wait_for(request, 2)
    else:
        await asyncio.wait_for(request, 2)
        assert any(b"event: run_finished\n" in message.get("body", b"") for message in messages)
    assert messages[0]["status"] == 200
    headers = dict(messages[0]["headers"])
    assert headers[b"cache-control"] == b"no-cache" and headers[b"x-accel-buffering"] == b"no"
    assert sum(message.get("body") == b": keep-alive\n\n" for message in messages) == 1
    assert session.session_id not in runtime._subscribers


REPO = Path(__file__).resolve().parents[1]


def run_tool(script, *args, cwd):
    return subprocess.run([sys.executable, str(script), *map(str, args)], cwd=cwd,
                          capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})


def test_kb_cli_finds_repo_cards_from_other_cwd_and_rejects_empty_or_invalid(tmp_path):
    script = REPO / "tools" / "validate_kb.py"
    repo_result = run_tool(script, cwd=tmp_path)
    assert "卡片总数: 250" in repo_result.stdout
    errors = next(line for line in repo_result.stdout.splitlines() if line.startswith("问题卡片:"))
    error_count = int(errors.partition(":")[2])
    assert repo_result.returncode == (1 if error_count else 0)

    empty = run_tool(script, "--dir", tmp_path, cwd=tmp_path)
    assert empty.returncode == 1 and "没有找到卡片" in empty.stderr
    category = tmp_path / "01_goal_and_decomposition"
    category.mkdir()
    source = REPO / "knowledge-base" / category.name / "GD_028_reverse_design.md"
    card = category / source.name
    shutil.copyfile(source, card)
    assert run_tool(script, "--dir", tmp_path, cwd=tmp_path).returncode == 0
    card.write_text("invalid fixture", encoding="utf-8")
    assert run_tool(script, "--dir", tmp_path, cwd=tmp_path).returncode == 1


def test_manifest_never_overwrites_on_empty_or_bad_input(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("rebuild_manifest.py", "validate_kb.py"):
        shutil.copyfile(REPO / "tools" / name, tools / name)
    category = tmp_path / "knowledge-base" / "01_goal_and_decomposition"
    category.mkdir(parents=True)
    manifest = category.parent / "MANIFEST.yaml"
    manifest.write_text("preserve original", encoding="utf-8")
    script = tools / "rebuild_manifest.py"
    assert run_tool(script, cwd=tmp_path).returncode == 1
    card = category / "GD_028_reverse_design.md"
    card.write_text("invalid fixture", encoding="utf-8")
    assert run_tool(script, cwd=tmp_path).returncode == 1
    assert manifest.read_text(encoding="utf-8") == "preserve original"
    shutil.copyfile(REPO / "knowledge-base" / category.name / card.name, card)
    assert run_tool(script, cwd=tmp_path).returncode == 0
    assert "total_cards: 1" in manifest.read_text(encoding="utf-8")
