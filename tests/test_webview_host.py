"""Checks for the desktop SPA host and the write-only BYOK contract."""

import json
import sys

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.harness.providers.registry import HarnessSettings
from tools import glm_flash_launcher


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("windowed", [False, True])
def test_frozen_launcher_prefers_saved_values_using_the_runtime_dotenv(tmp_path, monkeypatch, legacy, windowed):
    from src.harness import runtime, webview_desktop

    data = tmp_path / "LearnHarness-Classic" / "data"
    data.mkdir(parents=True)
    env = (data.parent if legacy else data) / ".env"
    env.write_text("LLM_STRONG_MODEL=saved-model\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("LH_DATA_DIR", raising=False)
    monkeypatch.setenv("LLM_STRONG_MODEL", "inherited-model")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["fixture.exe"])
    opened = []
    monkeypatch.setattr(runtime, "LearningHarnessRuntime", HarnessSettings)

    def record_gui_launch(settings):
        assert sys.stdout is not None and sys.stderr is not None
        if windowed:
            assert sys.stdout.writable() and sys.stderr.writable()
        opened.append(settings)

    monkeypatch.setattr(webview_desktop, "run_webview_desktop", record_gui_launch)

    with monkeypatch.context() as streams:
        if windowed:
            streams.setattr(sys, "stdout", None)
            streams.setattr(sys, "stderr", None)
        glm_flash_launcher.main()
        if windowed:
            assert sys.stdout is None and sys.stderr is None

    settings, = opened
    assert settings.dotenv_path.samefile(env)
    assert settings.llm_strong_model == "saved-model"


def test_serves_spa_bundle_and_persona_overrides(tmp_path, monkeypatch):
    web = tmp_path / "web"
    (web / "dist/assets").mkdir(parents=True)
    (web / "dist/index.html").write_text("<main>Workbench</main>", encoding="utf-8")
    (web / "dist/assets/main.js").write_text("console.log('ready')", encoding="utf-8")
    stock = web / "public/assets/personas/zhipu_xiaoz"
    stock.mkdir(parents=True)
    (stock / "character.json").write_text('{"name":"stock"}', encoding="utf-8")
    data = tmp_path / "data"
    override = data / "personas/zhipu_xiaoz"
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    with TestClient(create_app(settings=HarnessSettings(lh_data_dir=str(data)), force_fake=True)) as client:
        assert client.get("/").text == "<main>Workbench</main>"
        assert client.get("/studio/review").text == "<main>Workbench</main>"
        assert client.get("/assets/main.js").text == "console.log('ready')"
        persona = "/assets/personas/zhipu_xiaoz/character.json"
        assert client.get(persona).json() == {"name": "stock"}
        override.mkdir(parents=True)
        (override / "character.json").write_text('{"name":"custom"}', encoding="utf-8")
        assert client.get(persona).json() == {"name": "custom"}
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/api/missing").status_code == 404
        assert client.get("/api/health").json()["status"] == "ok"


def test_settings_persist_apply_and_never_return_keys(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    env = tmp_path / ".env"
    old_key = "sample-old-key"
    new_key = "sample-updated-key"
    alternate_key = "sample-alternate-key"
    env.write_text(f"LLM_API_KEY={old_key}\nUNRELATED=preserve\n", encoding="utf-8")
    settings = HarnessSettings(lh_data_dir=str(tmp_path / "data"))
    app = create_app(settings=settings)
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as client:
        initial = client.get("/api/settings")
        assert initial.status_code == 200
        assert initial.json()["has_llm_api_key"] is True
        assert old_key not in initial.text
        assert "llm_api_key" not in initial.json()
        update = {"theme": "dark", "font_scale": 1.2, "llm_model": "glm-test",
                  "llm_api_key": new_key, "anthropic_api_key": alternate_key}
        assert client.patch("/api/settings", json=update, headers={"Origin": "https://example.org"}).status_code == 403
        saved = client.patch("/api/settings", json=update)
        assert saved.status_code == 200
        assert saved.json()["has_anthropic_api_key"] is True
        invalid = client.patch("/api/settings", json={"llm_api_key": {"secret": new_key}})
        assert invalid.status_code == 422
        for response in (saved, invalid, client.get("/api/settings")):
            assert all(key not in response.text for key in (old_key, new_key, alternate_key))
        assert app.state.runtime.registry.resolve_model_name() == "glm-test"
    reopened = HarnessSettings(_env_file=env)
    assert reopened.llm_api_key.get_secret_value() == new_key
    assert reopened.anthropic_api_key.get_secret_value() == alternate_key
    for obj in (settings, reopened):
        assert new_key not in repr(obj) and alternate_key not in repr(obj)
        assert not {"llm_api_key", "anthropic_api_key", "minimax_api_key"} & obj.model_dump().keys()
    assert reopened.llm_model == "glm-test"
    assert "UNRELATED=preserve" in env.read_text(encoding="utf-8")
    persisted = json.loads((settings.data_dir / "settings.json").read_text(encoding="utf-8"))
    assert persisted == {"theme": "dark", "font_scale": 1.2,
                         "default_persona_id": "zhipu_xiaoz", "default_scene_id": "clean_white"}
