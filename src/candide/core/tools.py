"""Candide's own tools environment: a virtual environment in Candide's data folder, where the
language servers it installs live. pip installs into it; nothing else touches it."""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable

Run = Callable[..., subprocess.CompletedProcess]
_ONE = threading.Lock()  # two pip runs would race on the environment, whoever asks for them


class InstallError(Exception):
    """A pip run failed; the message is pip's last line."""


def tools_dir() -> pathlib.Path:
    if folder := os.environ.get("CANDIDE_DATA_DIR"):
        return pathlib.Path(folder) / "tools"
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


def has(name: str) -> bool:
    """Whether it is installed there and can start: not once the Python the environment links to was removed. Homebrew does so when
    it brings the next one; to install any tool again then brings them all back."""
    python = executable("python")
    return executable(name).exists() and (python.exists() or not python.is_symlink())


def install(requirement: str, run: Run = subprocess.run) -> None:
    with _ONE:
        _install(requirement, run)


def install_into(folder: pathlib.Path, requirement: str, run: Run = subprocess.run) -> None:
    """Puts what `requirement` holds in `folder`, in the place of what was there: what pip makes of it in a folder beside it takes
    its place once it is whole, so that a failure leaves the folder as it was."""
    with _ONE:
        _install_into(folder, requirement, run)


def _install_into(folder: pathlib.Path, requirement: str, run: Run) -> None:
    _made_sure(run)
    folder.parent.mkdir(parents=True, exist_ok=True)
    made = pathlib.Path(tempfile.mkdtemp(dir=folder.parent))
    try:
        checked(run, [str(executable("python")), "-I", "-m", "pip", "install", "--only-binary", ":all:", "--target", str(made), requirement])
        _take_the_place_of(folder, made)
    except BaseException:
        shutil.rmtree(made, ignore_errors=True)
        raise


def _take_the_place_of(folder: pathlib.Path, made: pathlib.Path) -> None:
    """The old folder goes only once the new one is in its place: a file of it that is in use keeps it from moving on Windows."""
    old = made.with_name(f"{made.name}.old")
    if not folder.exists():
        os.replace(made, folder)
        return
    os.replace(folder, old)
    try:
        os.replace(made, folder)
    except OSError:
        os.replace(old, folder)
        raise
    shutil.rmtree(old, ignore_errors=True)


def _install(requirement: str, run: Run) -> None:
    lost = _made_sure(run)
    _pip(run, "install", requirement)
    for name in lost:
        if _normal(name) != _normal(re.split(r"[^\w.-]", requirement)[0]):
            with contextlib.suppress(InstallError):  # what was asked for is there; Set Up Tools offers this one
                _pip(run, "install", name)


def _made_sure(run: Run) -> list[str]:
    """Makes the environment unless it is there and works; the packages the user had in one that was made again."""
    if _marker().exists() and _has_pip(run):
        return []
    asked_for = _asked_for() if _marker().exists() else []
    _create_venv(run)
    return asked_for


def _has_pip(run: Run) -> bool:
    try:
        return run([str(executable("python")), "-I", "-c", "import pip"], capture_output=True, check=False).returncode == 0
    except OSError:  # the Python it links to was removed
        return False


def _asked_for() -> list[str]:
    """Read from the disk: once its Python has become another version, the environment does not find them itself, nor pip."""
    folders = [*tools_dir().glob("lib/python*/site-packages"), tools_dir() / "Lib" / "site-packages"]
    names = {file.parent.name.partition("-")[0] for folder in folders for file in folder.glob("*.dist-info/REQUESTED")}
    return sorted(names - {"pip"})


def _marker() -> pathlib.Path:
    return tools_dir() / "ready"


def _create_venv(run: Run) -> None:
    # --clear: a venv left behind by an interrupted creation has no marker, so it is made again
    checked(run, _venv_command())
    _marker().touch()  # last: only a venv that came out whole is ready


def _venv_command() -> list[str]:
    """A bundled app (CANDIDE_UV: its uv) builds the venv on a uv-managed python: its own python
    lives in a folder that moves (an AppImage's mount, a moved .app), which would break the venv."""
    uv = os.environ.get("CANDIDE_UV")
    if not uv:
        return [_lasting_python(), "-I", "-m", "venv", "--clear", str(tools_dir())]
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    return [
        uv, "venv", "--clear", "--seed", "--python", version,
        "--python-preference", "only-managed", str(tools_dir()),
    ]


def _lasting_python() -> str:
    """Homebrew keeps each version in Cellar/python@3.15/3.15.3, and removes it with the next: the environment links to the name
    that stays, opt/python@3.15."""
    python = pathlib.Path(getattr(sys, "_base_executable", None) or sys.executable)
    if (cellar := next((folder for folder in python.parents if folder.name == "Cellar"), None)) is None:
        return sys.executable
    formula, _version, *rest = python.relative_to(cellar).parts
    lasting = cellar.parent.joinpath("opt", formula, *rest)
    return str(lasting) if lasting.exists() else sys.executable


def upgrade(requirements: list[str], run: Run = subprocess.run) -> list[str]:
    """Upgrades the requirements; returns the ones whose installed version changed."""
    for name in _made_sure(run):
        _pip(run, "install", name)
    before = _versions(run)
    _pip(run, "install", "--upgrade", *requirements)
    after = _versions(run)
    return [name for name in requirements if before.get(_normal(name)) != after.get(_normal(name))]


def _pip(run: Run, *arguments: str) -> None:
    checked(run, [str(executable("python")), "-I", "-m", "pip", *arguments])


def _versions(run: Run) -> dict[str, str]:
    result = checked(run, [str(executable("python")), "-I", "-m", "pip", "list", "--format=json"])
    return {_normal(item["name"]): item["version"] for item in json.loads(result.stdout)}


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def checked(run: Run, argv: list[str]) -> subprocess.CompletedProcess:
    result = run(argv, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise InstallError(_last_line(result))
    return result


def _last_line(result: subprocess.CompletedProcess) -> str:
    lines = [line for line in (result.stderr or result.stdout or "").splitlines() if line.strip()]
    return lines[-1] if lines else f"exit status {result.returncode}"
