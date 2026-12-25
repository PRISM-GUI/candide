"""Which lines a build folder's tests ran, for one built to count them (Meson's `b_coverage`, `--coverage`): by the
compiler's own counters, read with its gcov (`gcov_reader`)."""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
from collections.abc import Callable

from candide.core.core import Core
from candide.core.facts import Fact
from candide.plugins.coverage_model import coverage_facts, texts_unchanged_since
from candide.plugins.meson_jobs import Jobs

SOURCE = "meson.coverage"  # of every build system: what Trends reads
CHANNEL = "coverage"  # in no panel: the tests' output stays in sight
_READER = pathlib.Path(__file__).with_name("gcov_reader.py")
_CLANG = ("xcrun", "llvm-cov", "gcov") if sys.platform == "darwin" else ("llvm-cov", "gcov")


def forget_counts(folder: pathlib.Path) -> None:
    """The counters add up over runs: without this a line run last week would still count."""
    for counts in folder.rglob("*.gcda"):
        counts.unlink(missing_ok=True)


def meson_compiler(compilers: str | None) -> tuple[str, str]:
    """The id and the program that Meson's intro-compilers.json says; ("", "") when it says none."""
    try:
        host = json.loads(compilers or "")["host"]
        compiler = host.get("cpp") or host["c"]
        return str(compiler["id"]), str(compiler["exelist"][-1])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return "", ""


def gcov_of(kind: str, compiler: str, which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """The gcov that reads what this compiler wrote; `kind` as Meson or CMake calls it."""
    program = pathlib.PurePath(compiler or "gcc")
    if kind.lower() in ("clang", "appleclang"):
        return list(_CLANG)
    # gcc-14 comes with gcov-14, arm-none-eabi-g++ with arm-none-eabi-gcov
    beside = program.with_name(program.name.replace("g++", "gcov").replace("gcc", "gcov"))
    return [str(beside)] if "gcov" in beside.name and which(str(beside)) else ["gcov"]


def read_lines(core: Core, jobs: Jobs, folder: pathlib.Path, gcov: list[str], started: float) -> tuple[list[Fact], str]:
    """The lines run since the counters were forgotten, or why they are not known."""
    root = core.workspace.root
    if shutil.which(gcov[0]) is None:
        return [], f"no coverage: {gcov[0]} is not installed"
    with tempfile.TemporaryDirectory(prefix="candide-coverage-") as place:
        report = pathlib.Path(place) / "coverage.json"
        argv = [sys.executable, str(_READER), str(root), str(folder), str(report), *gcov]
        finished = jobs.run(folder.name, argv, root, cancellable=True, channel=CHANNEL)
        text = core.runner.read_text(report)
    if finished.cancelled:
        return [], ""
    if not text:
        return [], f"no coverage: {finished.lines[-1] if finished.lines else 'gcov failed'}"
    return coverage_facts(json.loads(text), root, texts_unchanged_since(root, started), SOURCE), ""
