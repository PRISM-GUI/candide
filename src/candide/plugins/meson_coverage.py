"""Which lines a Meson folder's tests ran, for a folder built with `b_coverage`: counted by the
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
from candide.plugins.meson_model import MesonModel

SOURCE = "meson.coverage"
CHANNEL = "coverage"  # in no panel: the tests' output stays in sight
_READER = pathlib.Path(__file__).with_name("gcov_reader.py")
_CLANG = ("xcrun", "llvm-cov", "gcov") if sys.platform == "darwin" else ("llvm-cov", "gcov")


def counts_lines(model: MesonModel) -> bool:
    return any(option.name == "b_coverage" and option.value is True for option in model.options)


def forget_counts(folder: pathlib.Path) -> None:
    """The counters add up over runs: without this a line run last week would still count."""
    for counts in folder.rglob("*.gcda"):
        counts.unlink(missing_ok=True)


def gcov_of(compilers: str | None, which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """The gcov that reads what these compilers (Meson's intro-compilers.json) wrote."""
    try:
        host = json.loads(compilers or "")["host"]
        compiler = host.get("cpp") or host["c"]
        kind, program = compiler["id"], pathlib.PurePath(compiler["exelist"][-1])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return ["gcov"]
    if kind == "clang":
        return list(_CLANG)
    # gcc-14 comes with gcov-14, arm-none-eabi-g++ with arm-none-eabi-gcov
    beside = program.with_name(program.name.replace("g++", "gcov").replace("gcc", "gcov"))
    return [str(beside)] if "gcov" in beside.name and which(str(beside)) else ["gcov"]


def read_lines(core: Core, jobs: Jobs, folder: pathlib.Path, started: float) -> tuple[list[Fact], str]:
    """The lines run since the counters were forgotten, or why they are not known."""
    root = core.workspace.root
    gcov = gcov_of(core.runner.read_text(folder / "meson-info" / "intro-compilers.json"))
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
