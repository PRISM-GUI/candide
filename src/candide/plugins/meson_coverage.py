"""Which lines a Meson folder's tests ran, for a folder built with `b_coverage`: counted by the
compiler's own counters, read by gcovr."""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
from collections.abc import Callable

from candide.core.core import Core
from candide.core.facts import Fact
from candide.plugins.coverage_model import coverage_facts, from_gcovr, texts_unchanged_since
from candide.plugins.meson_jobs import Jobs
from candide.plugins.meson_model import MesonModel

SOURCE = "meson.coverage"
CHANNEL = "coverage"  # in no panel: the tests' output stays in sight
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
    program = shutil.which("gcovr")
    if program is None:
        return [], "no coverage: gcovr is not installed"
    root = core.workspace.root
    gcov = " ".join(gcov_of(core.runner.read_text(folder / "meson-info" / "intro-compilers.json")))
    with tempfile.TemporaryDirectory(prefix="candide-coverage-") as place:
        report = pathlib.Path(place) / "coverage.json"
        argv = [
            program, "--root", str(root), "--gcov-executable", gcov, "--gcov-ignore-errors=all",
            # where the compiler ran: clang's counters do not say, and gcovr would find no source
            "--gcov-object-directory", str(folder), "--gcov-ignore-parse-errors=all", "-j", "0", "--json", str(report), str(folder),
        ]
        finished = jobs.run(folder.name, argv, root, cancellable=True, channel=CHANNEL)
        text = core.runner.read_text(report)
    if finished.cancelled:
        return [], ""
    if not text:  # its exit code also tells of a project's own minimum, with a good report
        return [], f"no coverage: {finished.lines[-1] if finished.lines else 'gcovr failed'}"
    lines = coverage_facts(from_gcovr(text), root, texts_unchanged_since(root, started), SOURCE)
    return lines, "" if lines else "no coverage: gcovr found no line of the project"
