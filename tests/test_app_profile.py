"""The window's Profile tab, on a real run of a small program."""

import concurrent.futures
import json
from dataclasses import replace

import prism
import pytest

from candide.app import build_window
from candide.core.code_model import Symbol
from candide.core.core import open_workspace
from candide.core.location import Location, Position, Range
from candide.core.profiles import read
from candide.core.stack_use import Frame, stack_profile
from candide.core.thread_times import Thread
from candide.core.trust import Trust
from candide.ui.profile_tab import BY_FUNCTION, BY_LINE, BY_THREAD, PROFILE_KEY

SLOW = """\
import time

def busy(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass

busy(0.4)
"""


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text(SLOW)
    (tmp_path / "x.folded").write_text("main;app::step (b.cpp:2) 3\nmain;app::fill(int) 1\nmain;[libc.so.6] 1\n")
    (tmp_path / "b.cpp").write_text("// one\nvoid step() {}\nvoid fill(int) {}\n")
    Trust().trust(tmp_path)  # there are agents to ask
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _on_ui(window, call):
    window._post(call)


def _labels(window):
    source = window.pf_rows_source
    return [source.cell_text(row, 0) for row in range(source.row_count())]


def _line(window, path):
    return window._documents[path].caret[0] if path in window._documents else None


def test_the_shown_file_is_profiled_and_its_functions_lead_to_the_code(window):
    _on_ui(window, lambda: window._open("a.py"))
    window.app.wait_until(lambda: window.current_path == "a.py", 20)
    _on_ui(window, lambda: window._run_chosen("Profile File"))
    window.app.wait_until(lambda: window.current_file.value == PROFILE_KEY, 30)
    assert _labels(window)[0] == "busy" and window.pf_title.value.startswith("a.py: ")
    _on_ui(window, lambda: window._profile._row_opened(0))
    window.app.wait_until(lambda: window.current_file.value == "a.py" and _line(window, "a.py") == 2, 20)
    _on_ui(window, window._profile.show)
    _on_ui(window, lambda: window._profile.choose("a.py"))  # a click on its box: it is named, and its row chosen
    window.app.wait_until(lambda: window.pf_has_chosen.value and window.pf_chosen.value.startswith("a.py  "), 20)
    assert [_labels(window)[row] for row in window.pf_rows.selection] == ["a.py"] and window.current_file.value == PROFILE_KEY
    window.pf_open.value += 1
    window.app.wait_until(lambda: _line(window, "a.py") == 0, 20)


def test_a_profile_an_agent_makes_does_not_come_in_front(window):
    window.core.commands.run("run.profile_file", path="a.py")
    window.app.wait_until(lambda: "busy" in _labels(window), 20)
    assert window.current_file.value != PROFILE_KEY
    _on_ui(window, lambda: window._menu_bar._view_chosen("Profile"))
    window.app.wait_until(lambda: window.current_file.value == PROFILE_KEY, 20)


def test_a_folded_file_opens_as_a_profile_and_cpp_names_are_looked_up(window, monkeypatch):
    _on_ui(window, lambda: window._activated(window.tree_source.id_of("x.folded")))
    window.app.wait_until(lambda: window.current_file.value == PROFILE_KEY, 20)
    assert window.pf_title.value == "x.folded: 5 samples" and "x.folded" not in window.open_files.to_list()

    at = Position(2, 5)
    found = _Answered([Symbol("fill", "function", Location("b.cpp", Range(at, at)), "app")])
    monkeypatch.setattr(window.core.code_model, "workspace_symbols_async", lambda name: found if name == "fill" else _Answered([]))
    _on_ui(window, lambda: window._profile.open_label("app::fill"))
    window.app.wait_until(lambda: _line(window, "b.cpp") == 2, 20)
    _on_ui(window, lambda: window._profile.open_label("app::step"))
    window.app.wait_until(lambda: _line(window, "b.cpp") == 1, 20)
    _on_ui(window, lambda: window._profile.open_label("[libc.so.6]"))
    window.app.wait_until(lambda: window.status.value == "Where [libc.so.6] is in the code is not known", 20)


class _Answered:
    def __init__(self, answer):
        self._answer = answer

    def result(self, _seconds):
        return self._answer


def test_an_agent_is_asked_about_what_is_shown(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window._agents, "start_for", lambda task, place, may_continue: asked.append((task, place)))
    _on_ui(window, lambda: window._profile.open_file("x.folded"))
    window.app.wait_until(lambda: window.pf_can_ask.value, 20)
    _on_ui(window, window._profile.ask)
    window.app.wait_until(lambda: asked, 20)
    [(task, place)] = asked
    assert place == "folder" and "> 3 samples own (60%)" in task.prompt


def test_a_window_that_comes_back_shows_the_last_profile(window):
    window.core.profiler.open("x.folded")
    _on_ui(window, lambda: window._run_chosen("Run Again"))
    window.app.wait_until(lambda: window.status.value == "Nothing to run again", 20)
    assert "app::fill" in _labels(window)


def test_a_recording_opens_as_a_profile_and_another_json_as_text(window, tmp_path):
    root = window.core.workspace.root
    draw = {"ph": "X", "pid": 1, "tid": 1, "name": "draw", "ts": 0, "dur": 2500}
    (root / "t.json").write_text(json.dumps({"traceEvents": [draw]}))
    (root / "p.json").write_text('{"name": 1}')
    _on_ui(window, lambda: window._see("t.json"))
    window.app.wait_until(lambda: window.current_file.value == PROFILE_KEY and "t.json" in window.pf_title.value, 20)
    assert window.pf_has_when.value and not window.pf_by_time.value
    window.pf_when.value += 1
    window.app.wait_until(lambda: window.pf_by_time.value and not window.pf_has_when.value, 20)
    window.pf_how_long.value += 1
    window.app.wait_until(lambda: window.pf_has_when.value and not window.pf_by_time.value, 20)
    _on_ui(window, lambda: window._see("p.json"))
    window.app.wait_until(lambda: window.current_file.value == "p.json", 20)


def test_the_bytes_of_a_program_are_asked_for_and_shown(window, monkeypatch):
    ran = []

    def run(command, /, worker=None, **given):
        ran.append((command, given))
        window.core.profiler.show(profile)
        done = concurrent.futures.Future()
        done.set_result("done")
        return done

    frames = {name: Frame(name, name, "", 0, own, calls=frozenset(calls)) for name, own, calls in (("main", 8, ["deep"]), ("deep", 20480, ["puts"]))}
    profile = stack_profile("The stack of app", frames)
    monkeypatch.setattr(window, "_run_command", run)
    monkeypatch.setattr(window._meson, "has_folder", lambda _again: True)
    monkeypatch.setattr(window._meson, "command", lambda name: f"meson.{name}")
    monkeypatch.setattr(window, "_executables", lambda: ["app"])
    for label, asked in (("Stack of a Program\u2026", "meson.stack"), ("What Fills a Program\u2026", "run.sizes")):
        _on_ui(window, lambda label=label: window._run_chosen(label))
        window.app.wait_until(lambda: window.quick_open.open, 20)
        _on_ui(window, lambda: window._quick.open_row(0))
        window.app.wait_until(lambda asked=asked: (asked, {"target": "app"}) in ran and window.current_file.value == PROFILE_KEY, 20)
    source = window.pf_rows_source
    assert _labels(window) == ["main", "deep"] and [source.cell_text(row, 2) for row in (0, 1)] == ["20488+", "20480+"]
    assert window.pf_title.value == "The stack of app: 20.0 KB, as before"


def test_the_time_of_each_line_stands_beside_it_while_the_tab_is_there(window):
    _on_ui(window, lambda: window._open("a.py"))
    window.app.wait_until(lambda: window.current_path == "a.py", 20)
    _on_ui(window, lambda: window._run_chosen("Profile File"))
    window.app.wait_until(lambda: PROFILE_KEY in window.open_files.to_list() and window._documents["a.py"].margin_texts, 30)
    document = window._documents["a.py"]
    hottest = max(document.margin_texts, key=lambda each: float(each[2].rstrip("% ")))
    assert hottest[0] in (4, 5) and "of " in hottest[3]
    _on_ui(window, lambda: document.replace((0, 0), (0, 0), "# new\n"))
    window.app.wait_until(lambda: hottest[0] + 1 in [each[0] for each in document.margin_texts], 10)
    _on_ui(window, lambda: window._margin_clicked("a.py", hottest[0]))
    window.app.wait_until(lambda: window.pf_by.value == BY_LINE and window.pf_rows.selection, 10)
    assert window.pf_rows_source.cell_text(window.pf_rows.selection[0], 0) in ("while time.perf_counter() < end:", "pass")
    _on_ui(window, lambda: window.open_files.erase(window.open_files.to_list().index(PROFILE_KEY)))
    window.app.wait_until(lambda: not document.margin_texts, 10)


def test_lines_of_a_file_written_since_are_not_shown_in_it(window):
    root = window.core.workspace.root
    (root / "y.folded").write_text(f"# line {root / 'b.cpp'}:2 3\n# line /usr/include/x.h:9 5\nmain;f 3\n")
    _on_ui(window, lambda: window._profile.open_file("y.folded"))
    window.app.wait_until(lambda: window.pf_has_lines.value, 20)
    assert [each.text for each in window.core.profiler.latest.lines] == ["void step() {}"]
    (root / "b.cpp").write_text("// other\n// lines\nvoid step() {}\n")
    _on_ui(window, lambda: window._open("b.cpp"))
    window.app.wait_until(lambda: "b.cpp" in window._documents, 20)
    assert not window._documents["b.cpp"].margin_texts and not window._profile.lines.has("b.cpp")


def test_the_choice_lists_the_threads_of_a_compiled_program(window):
    threaded = replace(
        read("main;app::step (b.cpp:2) 3\n", "x", unit="s", per_unit=1e6),
        threads=(Thread("app", 1, 1.70, 0.10, 0.30, ""), Thread("waiter", 8, 0.07, 0.08, 1.85, "a lock or another thread")),
    )
    _on_ui(window, lambda: window._profile._draw(threaded))
    window.app.wait_until(lambda: BY_THREAD in window.pf_by.options and window.pf_has_lines.value, 20)
    _on_ui(window, lambda: setattr(window.pf_by, "value", BY_THREAD))
    window.app.wait_until(lambda: _labels(window) == ["app", "waiter (8)"], 20)
    source = window.pf_rows_source
    headers = [source.header(col) for col in range(source.column_count())]
    assert headers == ["Thread", "Ran", "Waited", "No processor", "Waited mostly for"]
    waiter = [source.cell_text(1, col) for col in range(source.column_count())]
    assert waiter == ["waiter (8)", "70.0 ms", "1850.0 ms", "80.0 ms", "a lock or another thread"]
    assert source.functions == []  # a thread is no line to open
    _on_ui(window, lambda: window._profile.open_file("x.folded"))
    window.app.wait_until(lambda: window.pf_by.value == BY_FUNCTION and BY_THREAD not in window.pf_by.options, 20)
    assert not window.pf_has_lines.value and _labels(window)[0] == "app::step"
