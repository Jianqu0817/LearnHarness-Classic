"""Run the classroom API and React frontend in one native desktop window."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import uvicorn

from .runtime import LearningHarnessRuntime


def _wait_for_health(url: str, server_thread: threading.Thread) -> None:
    deadline = time.monotonic() + 10
    opener = build_opener(ProxyHandler({}))
    while server_thread.is_alive():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("学习工作台后端未能在 10 秒内启动。")
        try:
            with opener.open(f"{url}/api/health", timeout=min(remaining, 0.25)) as response:
                if response.status == 200 and json.load(response).get("status") == "ok":
                    return
        except OSError:
            pass
        time.sleep(0.05)
    raise RuntimeError("学习工作台后端在就绪前退出。")


def run_webview_desktop(runtime: LearningHarnessRuntime) -> None:
    """Serve one local API and open it on the GUI thread."""
    import webview

    from ..api.app import create_app

    app = create_app(runtime=runtime)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        # Pass the already-bound socket to Uvicorn so the port is never released between bind and startup.
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, timeout_graceful_shutdown=5),
        )
        server_thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}, name="classroom-api", daemon=True,
        )
        server_thread.start()
        try:
            _wait_for_health(url, server_thread)
            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
            webview.create_window(
                "学习工作台 · LearnHarness Classic", f"{url}/?desktop=1",
                width=1280, height=820, min_size=(900, 620), background_color="#FFFFFF",
            )
            icon_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "art" / "icons" / "xiaoz.ico"
            webview.start(
                gui="edgechromium" if sys.platform == "win32" else None,
                icon=str(icon_path) if icon_path.is_file() else None,
            )
        finally:
            server.should_exit = True
            server_thread.join()
