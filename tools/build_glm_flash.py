r"""Build a staged one-file Windows release from the current project .venv.

Run from the repository: python tools\build_glm_flash.py [--windowed]
The staging directory and EXE path are printed; the existing release is untouched.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windowed", action="store_true", help="Build the desktop-only EXE without a console.")
    windowed = parser.parse_args().windowed
    name = "LearnHarness-Classic-Desktop" if windowed else "LearnHarness-Classic"
    console_options = ["--windowed"] if windowed else ["--hide-console", "hide-early"]
    repo = Path(__file__).resolve().parents[1]
    web_dist = repo / "web" / "dist"
    web_assets = repo / "web" / "public" / "assets"
    icon_path = repo / "art" / "icons" / "xiaoz.ico"
    if not (web_dist / "index.html").is_file() or not web_assets.is_dir():
        raise SystemExit("Frontend build or assets missing. Run npm --prefix web run build first.")
    if not icon_path.is_file():
        raise SystemExit(f"App icon missing: {icon_path}")
    project_python = repo / ".venv" / "Scripts" / "python.exe"
    stage = Path(mkdtemp(prefix="learnharness-classic-release-"))
    build_env = stage / "venv"
    build_python = build_env / "Scripts" / "python.exe"
    requirements = stage / "requirements.txt"

    frozen = subprocess.check_output(
        ["uv", "pip", "freeze", "--python", str(project_python)],
        cwd=repo,
        encoding="utf-8",
    )
    # App modules are resolved from this checkout; do not install a second editable tree.
    versions = [line for line in frozen.splitlines() if line and not line.startswith("-e ")]
    requirements.write_text("\n".join([*versions, "pyinstaller==6.22.3", ""]), encoding="utf-8")
    subprocess.run(["uv", "venv", "--python", sys.executable, str(build_env)], cwd=repo, check=True)
    # Keep the frozen versions and include new declared dependencies not yet installed in .venv.
    subprocess.run(
        [
            "uv", "pip", "install", "--python", str(build_python),
            "--requirement", str(requirements), "--requirement", str(repo / "pyproject.toml"),
        ],
        cwd=repo,
        check=True,
    )

    env = os.environ.copy()
    # Conda places Tcl/Tk DLLs outside DLLs/; PyInstaller's tkinter hook discovers the script data.
    conda_library_bin = Path(sys.base_prefix) / "Library" / "bin"
    env["PATH"] = str(conda_library_bin) + os.pathsep + env["PATH"]
    subprocess.run(
        [
            str(build_python),
            "-m", "PyInstaller",
            "--noconfirm",
            "--onefile",
            "--name", name,
            "--icon", str(icon_path),
            *console_options,
            "--paths", str(repo),
            "--copy-metadata", "openai",
            "--copy-metadata", "anthropic",
            "--copy-metadata", "httpx",
            "--copy-metadata", "httpx2",
            "--collect-submodules", "uvicorn",
            "--collect-all", "pypdfium2_raw",
            "--collect-data", "pypdfium2",
            "--add-data", f"{icon_path}:art/icons",
            "--add-data", f"{repo / 'skills'}:skills",
            "--add-data", f"{repo / 'knowledge-base'}:knowledge-base",
            "--add-data", f"{web_dist}:web/dist",
            "--add-data", f"{web_assets}:web/public/assets",
            "--distpath", str(stage / "dist"),
            "--workpath", str(stage / "build"),
            "--specpath", str(stage),
            str(repo / "tools" / "glm_flash_launcher.py"),
        ],
        cwd=repo,
        env=env,
        check=True,
    )
    print(stage / "dist" / f"{name}.exe")


if __name__ == "__main__":
    main()
