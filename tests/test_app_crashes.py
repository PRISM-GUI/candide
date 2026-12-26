"""Debug > Open a Crash, the memory of a value, and to stop when it changes, in the window. The debuggers are not real here:
tests/plugins/test_debug_native.py runs them."""

import concurrent.futures

import pytest

prism = pytest.importorskip("prism")

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.crashes import Crash
from candide.core.debugger import Memory
from candide.ui.menus import DO_NOT_STOP, SHOW_MEMORY, STOP_ON_CHANGE
from test_app_agents import _on_logic_thread


@pytest.fixture
def window(tmp_path):
    (tmp_path / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        yield window
    finally:
        window.close()


def _done(answer):
    done = concurrent.futures.Future()
    done.set_exception(answer) if isinstance(answer, Exception) else done.set_result(answer)
    return done


def _debugged(window, monkeypatch, memory):
    """As if a program in machine code were paused."""
    debugger = window.core.debugger
    monkeypatch.setattr(type(debugger), "has_memory", property(lambda _self: True))
    monkeypatch.setattr(type(debugger), "stopping_on", property(lambda _self: ("total",)))
    monkeypatch.setattr(debugger, "memory", lambda expression, count=0: _done(memory(expression, count)))


def test_the_crashes_are_listed_and_one_is_opened(window, monkeypatch):
    asked = []
    monkeypatch.setattr("candide.plugins.debug.crashes_of", lambda _root: [Crash("build/app", 2e9, "SIGSEGV", pid=7), Crash("core.3", 1e9, path="/p/core.3")])
    monkeypatch.setattr(window._debug, "start", lambda _language, command, given: asked.append((command, given)))
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window._debug.chosen("Open a Crash\u2026"))
        app.wait_until(lambda: window._quick.choices, 10)
        labels = [label for label, _act in window._quick.choices]
        assert labels[0].startswith("build/app  SIGSEGV, ") and labels[1].startswith("core.3  ") and labels[2] == "Choose a core file\u2026"
        for _label, act in window._quick.choices[:2]:
            _on_logic_thread(window, app, act)
        assert asked == [("debug.crash", {"pid": 7}), ("debug.crash", {"path": "/p/core.3"})]


def test_the_menus_of_a_value_have_what_its_debugger_can_do(window, monkeypatch):
    with prism.headless(window, timeout=40) as app:
        plain = []
        _on_logic_thread(window, app, lambda: plain.extend(window._debug._value_menu("n", ["Copy value"])))
        assert plain == ["Show as Table", "-", "Copy value"]
        _debugged(window, monkeypatch, lambda *_: Memory(0, 0, "", b""))
        menus = []
        _on_logic_thread(window, app, lambda: menus.extend(window._debug._value_menu(each, []) for each in ("n", "total", "")))
        assert menus == [["Show as Table", SHOW_MEMORY, STOP_ON_CHANGE, "-"], ["Show as Table", SHOW_MEMORY, DO_NOT_STOP, "-"], ["Show as Table", "-"]]


def test_to_stop_when_a_value_changes_makes_it_a_watch(window, monkeypatch):
    ran = []
    monkeypatch.setattr(window, "_run_command", lambda command, /, worker=None, **given: ran.append((command, given)) or _done(""))
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window._debug._on_value(STOP_ON_CHANGE, "item->next"))
        assert window.core.debugger.watches == ["item->next"] and ran == [("debug.stop_on_change", {"expression": "item->next", "on": True})]


def test_the_memory_of_a_value_is_a_tab_that_marks_what_changed(window, monkeypatch):
    held = {"data": b"hello" + bytes(27)}
    _debugged(window, monkeypatch, lambda _expression, count: Memory(0x4010, 0, "where text leads", held["data"][: count or 16]))
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window._file_pages.open_memory("text"))
        page = window._file_pages._pages["memory:text"]
        app.wait_until(lambda: page.document.text.startswith("00004010  68 65"), 10)
        assert page.note.value == "where text leads, at 0x4010" and page.document.text.endswith("hello...........")
        held["data"] = b"jello" + bytes(27)
        _on_logic_thread(window, app, lambda: page.stopped(True))
        app.wait_until(lambda: page.document.text.startswith("00004010  6a"), 10)
        app.wait_until(lambda: page.document.line_changes, 5)
        assert list(page.document.line_changes) == [(0, 1, "modified")]
        _on_logic_thread(window, app, page._read_more)
        app.wait_until(lambda: len(page.document.text.splitlines()) == 2, 10)


def test_memory_that_cannot_be_read_says_why(window, monkeypatch):
    _debugged(window, monkeypatch, lambda *_: ValueError("the program has no memory at 0x0"))
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window._file_pages.open_memory("none"))
        app.wait_until(lambda: window._file_pages._pages["memory:none"].note.value == "the program has no memory at 0x0", 10)


def test_the_manual_page_of_the_name_at_the_caret_is_a_tab(window, monkeypatch):
    monkeypatch.setattr("candide.ui.manual_tab.manual_page", lambda name, _root: f"{name}(3)\n\nNAME")
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window._open("main.c"))
        app.wait_until(lambda: "main.c" in window._documents, 10)
        window._documents["main.c"].set_caret(0, 5)
        app.wait_until(lambda: window._documents["main.c"].caret == (0, 5), 5)
        _on_logic_thread(window, app, lambda: window._go_chosen("Manual Page"))
        app.wait_until(lambda: window._file_pages._pages["manual:main"].document.text.startswith("main(3)"), 10)
        assert window.current_file.value == "manual:main"
