"""Python packages written in Rust: the module that maturin builds, and how it goes into the project's environment."""

from __future__ import annotations

import pathlib
import shutil
import tomllib

from candide.core.files import read_regular
from candide.core.python_env import installation, pyproject_of, uv_program
from candide.plugins.cargo import manifest_of

_MOST_BYTES = 1_000_000


def rust_modules(root: pathlib.Path) -> set[str]:
    """What the module may be called, "demo._core" for a part of a package; empty when maturin does not build the project."""
    said = pyproject_of(root)
    build, project, tools = (_table(said, name) for name in ("build-system", "project", "tool"))
    if build.get("build-backend") != "maturin":
        return set()
    named = _table(tools, "maturin").get("module-name")
    cargo = _cargo(root)
    names = [named] if named else [_table(cargo, "lib").get("name"), _table(cargo, "package").get("name"), project.get("name")]
    return {name.replace("-", "_") for name in names if isinstance(name, str)}


def building(python: pathlib.Path) -> list[str]:
    """`maturin develop` when the environment has it; else pip, which fetches maturin for the time it takes."""
    maturin = shutil.which("maturin", path=str(python.parent))
    return [maturin, "develop"] if maturin else installation(python, "-e", ".", uv=uv_program())


def _cargo(root: pathlib.Path) -> dict:
    try:
        return tomllib.loads(read_regular(root / (manifest_of(root) or "Cargo.toml"), _MOST_BYTES, allow_symlink=False).decode())
    except (OSError, ValueError, RecursionError):
        return {}


def _table(said: dict, name: str) -> dict:
    table = said.get(name)
    return table if isinstance(table, dict) else {}
