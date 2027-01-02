"""What each picture of the manual shows. A scene opens a project of demo/, does what a person would, and waits until it shows."""

from __future__ import annotations

import datetime
import random
import os
import pathlib
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

SCENES: dict[str, Scene] = {}


@dataclass(frozen=True)
class Scene:
    name: str
    play: Callable
    project: str
    size: tuple[int, int]
    crop: tuple[int, int, int, int] | None
    before: Sequence[Callable[[pathlib.Path], None]]
    window: Callable | None
    settings: str


def scene(name: str, project: str = "", *, size=(1100, 680), crop=None, before=(), window=None, settings=""):
    def keep(play):
        SCENES[name] = Scene(name, play, project, size, crop, before, window, settings)
        return play

    return keep


def run(root: pathlib.Path, *command: str) -> None:
    subprocess.run(command, cwd=root, check=True, stdout=subprocess.DEVNULL)


def commit(root: pathlib.Path, message: str, day: str, author: str = "Camille", files: str = "-A", tag: str = "") -> None:
    when = {"GIT_AUTHOR_DATE": f"{day}T10:00:00", "GIT_COMMITTER_DATE": f"{day}T10:00:00"}
    who = ["-c", f"user.name={author}", "-c", f"user.email={author.lower()}@example.org"]
    run(root, "git", "add", *files.split())
    subprocess.run(["git", *who, "commit", "-q", "-m", message], cwd=root, check=True, env={**os.environ, **when})
    if tag:
        run(root, "git", "tag", tag)


def changed(root: pathlib.Path, path: str, before: str, after: str) -> None:
    text = (root / path).read_text()
    assert before in text, f"{path} has no {before!r}"
    (root / path).write_text(text.replace(before, after))


def committed(root: pathlib.Path) -> None:
    run(root, "git", "init", "-q")
    commit(root, "Read the gauge and add up the seasons", "2026-11-02")


AHEAD = "/// The water that the next"  # where the part begins that a branch brought
OLD_NEED = "double litres_needed(double area, double moisture);"


def garden_story(root: pathlib.Path) -> None:
    """Two people, a release, a branch and its merge: what the files were like is made from what they are."""
    now = {path: (root / path).read_text() for path in ("src/water.cpp", "include/garden/water.hpp", "include/garden/bed.hpp", "meson.build")}
    run(root, "git", "init", "-q")
    commit(root, "The beds and how they dry", "2026-10-05", files="meson.build .gitignore include/garden/bed.hpp src/bed.cpp tests/test_bed.cpp")
    changed(root, "include/garden/water.hpp", now["include/garden/water.hpp"][now["include/garden/water.hpp"].index(AHEAD) :], "}  // namespace garden\n")
    changed(root, "include/garden/water.hpp", "double litres_needed(const Bed& bed);", OLD_NEED)
    at = now["src/water.cpp"].index("double rain_ahead")
    changed(root, "src/water.cpp", now["src/water.cpp"][at:], "}  // namespace garden\n")
    changed(root, "src/water.cpp", "rain * 0.02", "rain * 0.01")
    changed(root, "include/garden/bed.hpp", "    int days_dry = 0;\n", "")
    commit(root, "Water what is thirsty", "2026-10-12", files="include src tests/test_water.cpp", tag="v1.0")
    run(root, "git", "switch", "-q", "-c", "forecast")
    (root / "include/garden/water.hpp").write_text(now["include/garden/water.hpp"].replace("double litres_needed(const Bed& bed);", OLD_NEED))
    (root / "src/water.cpp").write_text(now["src/water.cpp"].replace("rain * 0.02", "rain * 0.01"))
    commit(root, "Look at the rain ahead", "2026-10-20", "Sami", "include src")
    commit(root, "A test for the forecast", "2026-10-21", "Sami", "tests")
    run(root, "git", "switch", "-q", "main")
    (root / "include/garden/bed.hpp").write_text(now["include/garden/bed.hpp"])
    commit(root, "Count the dry days", "2026-10-22", files="include")
    subprocess.run(["git", "merge", "-q", "--no-ff", "-m", "Merge branch 'forecast'", "forecast"], cwd=root, check=True, env={**os.environ, "GIT_AUTHOR_DATE": "2026-10-26T10:00:00", "GIT_COMMITTER_DATE": "2026-10-26T10:00:00"})
    (root / "src/water.cpp").write_text(now["src/water.cpp"])
    commit(root, "A millimetre of rain wets twice as much", "2026-11-03", files="src")
    (root / "include/garden/water.hpp").write_text(now["include/garden/water.hpp"])
    commit(root, "Ask a bed for its need, not two numbers", "2026-11-09", "Sami", "include")
    commit(root, "Say how a day goes", "2026-11-16")


def built(root: pathlib.Path) -> None:
    run(root, "meson", "setup", "build")
    run(root, "ninja", "-C", "build")


@scene("editing-completion", "garden", before=[built, garden_story], size=(900, 620))
def editing_completion(stage):
    stage.open("src/water.cpp", 24, 27)
    stage.rest(6)  # clangd reads the file
    stage.key("enter", "b", "e", "d", ".")
    stage.rest(3)
    stage.key("down")
    stage.rest(1)


@scene("editing-search", "garden", before=[built, garden_story], size=(1000, 600))
def editing_search(stage):
    stage.open("src/water.cpp", 19)
    stage.dock(bottom=("search", 300))
    stage.menu("edit", "Find in Files\u2026")
    stage.rest(1)
    stage.key(*"moisture")
    stage.rest(4)


@scene("editing-carets", "garden", before=[built, garden_story], size=(900, 520))
def editing_carets(stage):
    stage.open("src/water.cpp", 19, 10)
    stage.rest(5)
    stage.menu("edit", "Select All Matches")
    stage.rest(1)


@scene("editing-go-to-file", "garden", before=[built, garden_story], size=(900, 520))
def editing_go_to_file(stage):
    stage.open("src/water.cpp", 19)
    stage.rest(4)
    stage.menu("go", "Go to File\u2026")
    stage.rest(1)
    stage.key(*"bed")
    stage.rest(2)


@scene("editing-peek", "garden", before=[built, garden_story], size=(900, 560))
def editing_peek(stage):
    stage.open("src/water.cpp", 20, 12)
    stage.rest(6)
    stage.menu("go", "Show Definition Here")
    stage.rest(4)


@scene("editing-page", "garden", before=[built, garden_story], size=(1100, 640))
def editing_page(stage):
    stage.open("docs/design.md", 1)
    stage.rest(6)


def with_python(root: pathlib.Path) -> None:
    """An environment of the project's own, as Candide offers to make."""
    run(root, "uv", "venv", "-q", ".venv")
    run(root, "uv", "pip", "install", "-q", "pytest", "pytest-cov", "matplotlib", "ipykernel", "numpy", "-e", ".")


def tests_done(w) -> bool:
    return w.tests_idle.value and ("passed" in w.tests_summary.value or "failed" in w.tests_summary.value)


@scene("debugging-stop", "rainfall", before=[with_python, committed], size=(1100, 720))
def debugging_stop(stage):
    stage.dock(bottom=("debug", 270))
    stopped_in_december(stage)
    stage.do(quiet)
    stage.rest(1)


@scene("debugging-table", "rainfall", before=[with_python, committed], size=(1100, 680))
def debugging_table(stage):
    stopped_in_december(stage)
    stage.caret("rainfall/seasons.py", 19, 20)
    stage.menu("debug", "Show Value as Table")
    stage.rest(5)
    stage.do(quiet)


def stopped_in_december(stage) -> None:
    """The report's program, at the line that puts December in autumn."""
    stage.open("rainfall/seasons.py", 20)
    stage.do(lambda w: w.core.breakpoints.edit("rainfall/seasons.py", 19, condition="reading.day.month == 12"))
    stage.do(lambda w: w._debug.debug_program("rainfall/report.py", None))
    stage.until(lambda w: w.debug_paused.value)
    stage.rest(3)


def quiet(w) -> None:
    """The panel that opened by itself over the files goes."""
    w.layout.auto_open = ""


@scene("tests-failed", "rainfall", before=[with_python, committed], size=(1100, 640))
def tests_failed(stage):
    stage.open("tests/test_seasons.py", 18)
    stage.dock(right=("tests", 400))
    stage.do(lambda w: w._tests.run())
    stage.until(tests_done)
    stage.rest(3)
    stage.do(quiet)
    stage.rest(1)


@scene("tests-coverage", "rainfall", before=[with_python, committed], size=(1100, 640))
def tests_coverage(stage):
    stage.dock(right=("tests", 400))
    stage.open("rainfall/seasons.py", 34)
    stage.do(lambda w: setattr(w.tests_coverage, "value", True))
    stage.do(lambda w: w._tests.run())
    stage.until(tests_done)
    stage.rest(3)
    stage.do(quiet)
    stage.rest(1)


@scene("profile-flame", "rainfall", before=[with_python, committed], size=(1100, 680))
def profile_flame(stage):
    stage.open("rainfall/report.py", 1)
    stage.menu("run", "Profile File")
    stage.until(lambda w: w.pf_there.value, 120)
    stage.rest(2)
    stage.do(quiet)
    stage.rest(1)


@scene("building-error", "garden", before=[built, garden_story], size=(1100, 680))
def building_error(stage):
    stage.open("src/water.cpp", 22)
    stage.dock(bottom=("build problems", 280))
    stage.do(lambda w: w._documents["src/water.cpp"].replace((21, 40), (21, 41), ""))
    stage.menu("file", "&Save")
    stage.menu("build", "Build")
    stage.until(lambda w: "error" in w.build_lines.text)
    stage.rest(3)
    stage.caret("src/water.cpp", 24)
    stage.panel("problems")
    stage.rest(1)


@scene("debugging-memory-errors", "garden", before=[built, garden_story], size=(1100, 680))
def memory_errors(stage):
    stage.open("src/water.cpp", 38)
    stage.dock(bottom=("problems", 240))
    stage.menu("run", "Find Memory Errors\u2026")
    stage.until(lambda w: w.quick_open.open)
    stage.rest(1)
    stage.do(lambda w: w._quick.open_row(0))
    stage.until(lambda w: "error" in w.problem_count.value, 200)
    stage.rest(5)
    stage.do(quiet)
    stage.caret("src/water.cpp", 37)
    stage.rest(2)


@scene("git-changes", "garden", before=[built, garden_story], size=(1100, 680))
def git_changes(stage):
    change_the_loss(stage)
    stage.dock(right=("git", 380))
    stage.until(lambda w: w.git_rows_source.root_count() > 1)
    stage.rest(2)
    stage.do(lambda w: w.git_rows_source.activate(1))
    stage.rest(3)


def change_the_loss(stage) -> None:
    """Two changes that are not committed, in two files."""
    changed(stage.root, "src/bed.cpp", "constexpr double thirsty_below = 0.35;", "constexpr double thirsty_below = 0.35;\nconstexpr double lost_per_degree = 0.006;")
    changed(stage.root, "src/bed.cpp", "(0.0, temperature - 5.0) * 0.006", "(0.0, temperature - 5.0) * lost_per_degree")
    changed(stage.root, "tests/test_bed.cpp", "    assert(bed.days_dry == 1);\n", "    assert(bed.days_dry == 1);\n\n    garden::dry_out(bed, 30.0);\n\n    assert(bed.days_dry == 2);\n")


@scene("git-history", "garden", before=[built, garden_story], size=(1100, 860))
def git_history(stage):
    stage.open("src/water.cpp", 19)
    stage.dock(right=("git", 620))
    stage.do(lambda w: w._git.show_history())
    stage.rest(5)
    stage.do(lambda w: setattr(w.log_rows, "selection", [1]))
    stage.do(lambda w: w._git.log._selected([1]))
    stage.rest(4)


@scene("git-conflict", "garden", before=[built, garden_story], size=(1100, 600))
def git_conflict(stage):
    root = stage.root
    run(root, "git", "switch", "-q", "-c", "mulch")
    changed(root, "src/bed.cpp", "* 0.006", "* 0.004")
    commit(root, "Mulch keeps the water in", "2026-11-18", "Sami", "src")
    run(root, "git", "switch", "-q", "main")
    changed(root, "src/bed.cpp", "temperature - 5.0) * 0.006", "temperature - 8.0) * 0.006")
    commit(root, "No loss under eight degrees", "2026-11-19", files="src")
    subprocess.run(["git", "merge", "-q", "mulch"], cwd=root, stdout=subprocess.DEVNULL)
    stage.dock(right=("git", 340))
    stage.open("src/bed.cpp", 27)
    stage.rest(3)
    stage.caret("src/bed.cpp", 36)
    stage.rest(2)


@scene("git-review", "garden", before=[built, garden_story], size=(1200, 680))
def git_review(stage):
    change_the_loss(stage)
    stage.menu("git", "Review Uncommitted Changes")
    stage.rest(6)


@scene("git-interface", "garden", before=[built, garden_story], size=(1000, 620))
def git_interface(stage):
    stage.menu("git", "Interface Since a Release\u2026")
    stage.until(lambda w: w.quick_open.open)
    stage.do(lambda w: w._quick.open_row(0))
    stage.rest(5)


@scene("exploring-module-map", "rainfall", before=[with_python, committed], size=(1000, 560))
def module_map(stage):
    stage.do(lambda w: w._show_module_map("rainfall"))
    stage.rest(8)


@scene("exploring-diagram", "garden", before=[built, garden_story], size=(1100, 420))
def diagram(stage):
    stage.open("docs/design.md", 8)
    stage.rest(4)
    stage.do(lambda w: w._show_diagram_here())
    stage.rest(45)  # each arrow is checked against the code
    stage.do(lambda w: next(iter(w._diagram_tabs._tabs.values())).diagram.fit())  # the boxes grew with what was found
    stage.rest(1)


@scene("building-panel", "garden", before=[built, garden_story], size=(1100, 600))
def building_panel(stage):
    stage.open("src/water.cpp", 12)
    stage.dock(right=("meson", 420))
    stage.rest(5)


@scene("exploring-symbol-graph", "garden", before=[built, garden_story], size=(1000, 680))
def symbol_graph(stage):
    stage.dock(bottom=("symbol_graph", 420))
    stage.open("src/water.cpp", 15, 10)
    stage.open("src/main.cpp", 14, 38)
    stage.rest(6)
    stage.do(lambda w: w._show_in_symbol_graph())
    stage.until(lambda w: w._symbols.plan is not None and len(w._symbols.plan.cards) > 3, 60)
    stage.rest(3)


@scene("exploring-assembly", "garden", before=[built, garden_story], size=(1200, 680))
def assembly(stage):
    stage.open("src/water.cpp", 12, 10)
    stage.rest(4)
    stage.menu("go", "Show Assembly")
    stage.rest(4)
    stage.do(lambda w: setattr(w._assembly._columns[0].level, "value", "-O2"))
    stage.rest(4)


@scene("exploring-outline", "garden", before=[built, garden_story], size=(900, 520))
def outline(stage):
    stage.open("src/water.cpp", 20)
    stage.dock(left=("outline", 240))
    stage.rest(6)


@scene("start-page", "garden", before=[built, garden_story], size=(1000, 640))
def start_page(stage):
    stage.menu("view", "Start Page")
    stage.rest(6)


@scene("settings", "garden", before=[built, garden_story], size=(1000, 680))
def settings(stage):
    stage.open("src/water.cpp", 20)
    stage.rest(3)
    stage.menu("file", "Settings\u2026")
    stage.do(lambda w: setattr(w.st_page, "value", 3))  # the keys
    stage.rest(2)


@scene("settings-light", "garden", before=[built, garden_story], size=(1000, 600), settings='theme = "light"')
def light_theme(stage):
    stage.open("src/water.cpp", 20)
    stage.dock(left=("files", 220))
    stage.rest(6)


@scene("new-project", "garden", before=[built, garden_story], size=(1000, 680))
def new_project(stage):
    stage.menu("file", "New Project\u2026")
    stage.rest(4)


def with_agent(root: pathlib.Path) -> None:
    """The small program that plays the agent, added as anyone adds an agent."""
    told = root.parent / ".config" / "candide" / "agents" / "demo.toml"
    told.parent.mkdir(parents=True, exist_ok=True)
    told.write_text(f'title = "Demo agent"\ncommand = ["{sys.executable}", "{pathlib.Path(__file__).with_name("demo_agent.py")}"]\n')


TASK = "December counts as autumn. Make it winter, and run the tests."


def told(stage, place: str) -> None:
    """An agent at work on the December mistake, in "folder" or in a "worktree" of its own."""
    stage.do(lambda w: w._agents._open_session(w._agents._open_for, None, "demo", place, False, then=w._agents._opened))
    stage.until(lambda w: w._agents.current_view() is not None)
    stage.rest(3)
    stage.do(lambda w: w._agents.submit(TASK))


def answered(stage) -> None:
    stage.until(lambda w: w._agents.current_view().pending)
    stage.rest(2)
    stage.do(lambda w: w._agents._answer_pending(0))
    stage.until(lambda w: not w._agents.current_view().busy, 60)
    stage.rest(3)


@scene("overview", "rainfall", before=[with_python, with_agent, committed], size=(1360, 800))
def overview(stage):
    stage.open("rainfall/seasons.py", 13)
    stage.dock(left=("files", 270), bottom=("tests", 280), right=("agents", 440))
    told(stage, "folder")
    answered(stage)
    stage.do(lambda w: w._tests.run())
    stage.until(tests_done)
    stage.rest(2)
    stage.do(quiet)
    stage.rest(1)


@scene("agents-asks", "rainfall", before=[with_python, with_agent, committed], size=(1100, 680))
def agents_asks(stage):
    stage.dock(right=("agents", 480))
    stage.open("rainfall/seasons.py", 13)
    told(stage, "folder")
    stage.until(lambda w: w._agents.current_view().pending)
    stage.rest(3)


@scene("agents-done", "rainfall", before=[with_python, with_agent, committed], size=(1100, 720))
def agents_done(stage):
    stage.dock(right=("agents", 540))
    stage.open("rainfall/seasons.py", 13)
    told(stage, "folder")
    answered(stage)


@scene("agents-review", "rainfall", before=[with_python, with_agent, committed], size=(1100, 640))
def agents_review(stage):
    stage.dock(right=("agents", 420))
    told(stage, "worktree")
    answered(stage)
    stage.do(lambda w: w._review.start(w._agents.current_view().id))
    stage.rest(5)


@scene("agents-timeline", "rainfall", before=[with_python, with_agent, committed], size=(1100, 560))
def agents_timeline(stage):
    stage.dock(right=("agents", 440))
    told(stage, "folder")
    stage.do(lambda w: w._agents._more_chosen("Timeline"))
    answered(stage)


@scene("data-table", "rainfall", before=[with_python, committed], size=(1100, 680))
def data_table(stage):
    stage.do(lambda w: w._see("data/rain.csv"))
    stage.rest(5)
    stage.do(lambda w: setattr(next(iter(w._file_pages._pages.values())).first, "value", "temperature"))
    stage.rest(3)


def with_a_log(root: pathlib.Path) -> None:
    """Five hours of a station's server; its link is bad for some minutes."""
    at, said, draw = datetime.datetime(2026, 11, 2, 9), [], random.Random(4)
    for n in range(20000):
        at += datetime.timedelta(seconds=draw.expovariate(2.5 if 6000 < n < 9000 else 1))
        time, chance = at.isoformat(" ", "milliseconds").replace(".", ","), draw.random()
        if chance < (0.3 if 12000 < n < 13000 else 0.01):
            said += [f"{time} ERROR station.link: 10.0.0.{n % 9} lost after {n % 400} ms", "Traceback (most recent call last):",
                     '  File "link.py", line 42, in send', "    reply = self.wait(4)", "TimeoutError: no answer in 4 s"]
        elif chance < 0.05:
            said.append(f"{time} WARNING station.disk: {80 + n % 20} % full")
        else:
            said.append(f"{time} INFO station.gauge: reading {n} kept in {n % 90} ms")
    (root / "station.log").write_text("\n".join([*said, ""]), encoding="utf-8")


def _log_page(stage):
    stage.do(lambda w: w._see("station.log"))
    stage.until(lambda w: "entries" in w._file_pages._pages["page:station.log"].note.value)


@scene("log-entries", "rainfall", before=[with_a_log, committed], size=(1100, 680))
def log_entries(stage):
    _log_page(stage)
    stage.do(lambda w: setattr(w._file_pages._pages["page:station.log"].level, "value", "Warnings and worse"))
    stage.rest(3)
    stage.do(lambda w: w._file_pages._pages["page:station.log"].table.reveal(6))
    stage.rest(3)


@scene("log-kinds", "rainfall", before=[with_a_log, committed], size=(1100, 680))
def log_kinds(stage):
    _log_page(stage)
    stage.do(lambda w: setattr(w._file_pages._pages["page:station.log"].view, "value", "Kinds of messages"))
    stage.rest(3)


@scene("data-notebook", "rainfall", before=[with_python, committed], size=(1000, 860))
def data_notebook(stage):
    stage.open_tab("rain.ipynb")
    stage.rest(4)
    stage.menu("cells", "Run All Cells")
    stage.rest(20)


@scene("data-cells", "rainfall", before=[with_python, committed], size=(1100, 640))
def data_cells(stage):
    stage.open("explore.py", 12)
    stage.rest(2)
    stage.menu("cells", "Run All Cells")
    stage.rest(20)
    stage.do(quiet)
    stage.rest(1)


@scene("terminal", "rainfall", before=[with_python, committed], size=(1000, 600))
def terminal(stage):
    stage.open("rainfall/seasons.py", 12)
    stage.dock(bottom=("terminal", 360))
    stage.menu("view", "Terminal")
    stage.rest(4)
    stage.click(400, 440)
    stage.key(*"python", "space", "minus", "m", "space", *"rainfall", "period", *"report", "enter")
    stage.rest(14)


@scene("trends", "garden", before=[built, garden_story], size=(1000, 620))
def trends(stage):
    for _build in range(2):
        stage.do(lambda w: setattr(w.status, "value", ""))
        stage.menu("build", "Wipe and Rebuild")
        stage.until(lambda w: "done" in w.status.value, 60)
    stage.do(lambda w: w.core.commands.run("trends.show", name="Steps of the last build"))
    stage.rest(6)
    stage.do(quiet)
    stage.rest(2)


@scene("tools", "garden", before=[built, garden_story], size=(1000, 680))
def tools(stage):
    stage.menu("file", "Set Up Tools\u2026")
    stage.rest(6)


def projects_of(home: pathlib.Path) -> None:
    """The two demo projects, opened before and trusted."""
    from candide.core.recent import RecentFolders
    from candide.core.trust import Trust

    for name in ("garden", "rainfall"):
        shutil.copytree(pathlib.Path(__file__).parent / "demo" / name, home / name)
        committed(home / name)
        RecentFolders().add(home / name)
        Trust().trust(home / name)
    with_python(home / "rainfall")


def start(_home: pathlib.Path):
    from candide.core.recent import RecentFolders
    from candide.ui.start_window import start_window

    return start_window(RecentFolders(), first=False)


@scene("start-window", before=[projects_of], size=(960, 300), window=start)
def start_window_scene(stage):
    stage.rest(4)


def manager(home: pathlib.Path):
    from candide.manager.kept import claim_kept
    from candide.ui.manager_window import manager_window

    with_agent(home / "garden")
    _held, kept = claim_kept()
    for name in ("garden", "rainfall"):
        kept.projects.add(home / name, "demo")
    return manager_window(lambda: kept)


@scene("agents-manager", before=[projects_of], size=(1000, 460), window=manager)
def manager_scene(stage):
    stage.rest(4)
    stage.do(lambda w: setattr(w.prompt, "value", f"@rainfall {TASK}"))
    stage.do(lambda w: w.submit())
    stage.until(lambda w: w.named("rainfall").questions(), 90)
    stage.rest(4)
