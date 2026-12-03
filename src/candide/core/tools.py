"""Candide's own tools environment: a virtual environment in Candide's data folder, where the
language servers it installs live. pip installs into it; nothing else touches it."""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from collections.abc import Callable

Run = Callable[..., subprocess.CompletedProcess]


class InstallError(Exception):
    """A pip run failed; the message is pip's last line."""


def tools_dir() -> pathlib.Path:
    if sys.platform == "darwin":
        return pathlib.Path.home() / "Library" / "Application Support" / "candide" / "tools"
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or pathlib.Path.home()
        return pathlib.Path(root) / "candide" / "tools"
    root = os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share"
    return pathlib.Path(root) / "candide" / "tools"


def executable(name: str) -> pathlib.Path:
    """Where the environment's program `name` is, whether or not it is installed."""
    if os.name == "nt":
        return tools_dir() / "Scripts" / f"{name}.exe"
    return tools_dir() / "bin" / name


def install(requirement: str, run: Run = subprocess.run) -> None:
    if not executable("python").exists():
        _checked(run, [sys.executable, "-m", "venv", str(tools_dir())])
    _pip(run, "install", requirement)


def upgrade(requirements: list[str], run: Run = subprocess.run) -> list[str]:
    """Upgrades the requirements; returns the ones whose installed version changed."""
    before = _versions(run)
    _pip(run, "install", "--upgrade", *requirements)
    after = _versions(run)
    return [name for name in requirements if before.get(_normal(name)) != after.get(_normal(name))]


def _pip(run: Run, *arguments: str) -> None:
    _checked(run, [str(executable("python")), "-m", "pip", *arguments])


def _versions(run: Run) -> dict[str, str]:
    result = _checked(run, [str(executable("python")), "-m", "pip", "list", "--format=json"])
    return {_normal(item["name"]): item["version"] for item in json.loads(result.stdout)}


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _checked(run: Run, argv: list[str]) -> subprocess.CompletedProcess:
    result = run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise InstallError(_last_line(result))
    return result


def _last_line(result: subprocess.CompletedProcess) -> str:
    lines = [line for line in (result.stderr or result.stdout or "").splitlines() if line.strip()]
    return lines[-1] if lines else f"exit status {result.returncode}"
