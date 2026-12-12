"""Windows release entry point: open the classroom by default, or run a CLI command."""

from __future__ import annotations

import multiprocessing
import os
import sys
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path


def main() -> None:
    if sys.argv[1:2] == ["--workspace-sandbox-helper"]:
        from src.harness.sandbox import run_workspace_helper

        raise SystemExit(run_workspace_helper(sys.argv[1:]))

    # Keep relative application data under the workbench, not the bundle or launch folder.
    local_app_data = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    work_dir = local_app_data / "LearnHarness-Classic"
    work_dir.mkdir(parents=True, exist_ok=True)
    os.chdir(work_dir)
    os.environ.setdefault("LH_DATA_DIR", str(work_dir / "data"))

    # A caller’s shell may be configured for a different provider or a fake run.
    for name in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS",
        "LLM_API_KEY", "LLM_MODEL", "LLM_CHEAP_MODEL", "FAKE_PROVIDER",
    ):
        os.environ.pop(name, None)

    # Values explicitly saved in this workbench must win over inherited shell defaults on restart.
    from dotenv import dotenv_values
    from src.harness.providers.registry import default_dotenv_path

    data_dir = Path(os.environ["LH_DATA_DIR"]).resolve()
    for name in dotenv_values(default_dotenv_path(data_dir), interpolate=False):
        if name.startswith(("LLM_", "MINIMAX_", "ANTHROPIC_")) or name == "LH_ANTHROPIC_MAX_TOKENS":
            os.environ.pop(name, None)

    args = sys.argv[1:]
    if args and args != ["--legacy-tk"]:
        if sys.stdout is None:
            raise RuntimeError("请使用控制台版 LearnHarness-Classic.exe 运行命令行命令。")
        from src.harness.cli import app

        app()
        return

    with ExitStack() as streams:
        if sys.stdout is None or sys.stderr is None:
            # Uvicorn's default formatter checks isatty(), including on desktop startup.
            sink = streams.enter_context(open(os.devnull, "w", encoding="utf-8"))
            if sys.stdout is None:
                streams.enter_context(redirect_stdout(sink))
            if sys.stderr is None:
                streams.enter_context(redirect_stderr(sink))

        from src.harness.runtime import LearningHarnessRuntime

        runtime = LearningHarnessRuntime()
        if args == ["--legacy-tk"]:
            from src.harness.course_workspace import CourseWorkspace
            from src.harness.desktop import run_desktop

            run_desktop(CourseWorkspace(runtime))
        else:
            from src.harness.webview_desktop import run_webview_desktop

            run_webview_desktop(runtime)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
