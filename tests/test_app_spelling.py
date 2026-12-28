"""Misspelt words in the window, with a stand-in for typos that knows two mistakes."""

import os
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import spelling, tools
from candide.core.core import open_workspace
from candide.ui.search import snippet

TYPOS = """\
import json, pathlib, re, sys
KNOWN = {"teh": ["the"], "wich": ["which", "witch"]}
what = sys.argv[-1]
texts = {"-": sys.stdin.buffer.read()} if what == "-" else {str(path): path.read_bytes() for path in pathlib.Path(what).glob("*.txt")}
said = [{"type": "typo", "path": path, "line_num": n, "byte_offset": found.start(), "typo": found[0].decode(), "corrections": KNOWN[found[0].decode()]}
        for path, text in texts.items() for n, line in enumerate(text.split(b"\\n"), 1) for found in re.finditer(rb"teh|wich", line)]
print("\\n".join(map(json.dumps, said)))
sys.exit(2 if said else 0)
"""

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in is a script")


@pytest.fixture
def typos(tmp_path_factory):
    program = tmp_path_factory.mktemp("bin") / "typos"
    program.write_text(f"#!{sys.executable} -I\n{TYPOS}")
    program.chmod(0o755)
    return str(program)


@pytest.fixture
def window(tmp_path, monkeypatch, typos):
    there = [typos]
    monkeypatch.setattr(spelling, "program", lambda _root: there[0])
    (tmp_path / "a.txt").write_text("fine\n\u00e9 teh end\n")
    (tmp_path / "b.txt").write_text("wich\n")
    window = build_window(open_workspace(tmp_path))
    window.there = there
    try:
        with prism.headless(window, timeout=30) as app:
            window.app = app
            window._post(lambda: window._open("a.txt"))
            app.wait_until(lambda: window.current_path == "a.txt", 20)
            yield window
    finally:
        window.close()


def _marks(window):
    return window._spelling.marks("a.txt", window._documents["a.txt"].text)


def test_a_misspelt_word_is_underlined_and_corrected(window):
    wait, document = window.app.wait_until, window._documents["a.txt"]
    assert _marks(window) == []
    window._post(window._spelling.switched)
    wait(lambda: _marks(window) == [(1, 3, 6, "info", "Misspelt? the")], 20)
    window._post(lambda: document.replace((0, 0), (0, 0), "new\n"))
    wait(lambda: _marks(window) == [(2, 3, 6, "info", "Misspelt? the")], 20)

    window._post(lambda: document.set_caret(2, 4))
    wait(lambda: document.caret == (2, 4), 20)
    window._post(window._changing.quick_fix)
    wait(lambda: window.quick_results.to_list() == ["Change it to \u201cthe\u201d", "\u201cteh\u201d is right in this project"], 20)
    window._post(window._quick.accept)
    wait(lambda: document.text == "new\nfine\n\u00e9 the end\n" and _marks(window) == [], 20)
    window._post(window._spelling.switched)
    wait(lambda: not window._spelling._found, 20)


def test_a_word_is_right_once_the_user_says_so(window):
    wait, document = window.app.wait_until, window._documents["a.txt"]
    window._post(lambda: (window._spelling.switched(), document.set_caret(1, 4)))
    wait(lambda: _marks(window) and document.caret == (1, 4), 20)
    window._post(window._changing.quick_fix)
    wait(lambda: len(window.quick_results.to_list()) == 2, 20)
    window._post(lambda: window._quick.open_row(1))
    wait(lambda: _marks(window) == [], 20)
    assert window.core.commands.run("spelling.check") == ["b.txt:1: wich -> which, witch"]


def test_those_of_the_project_are_listed_in_the_search_panel(window, tmp_path):
    (tmp_path / "data.txt").write_text("teh " * 1000)
    window._post(window._spelling.list_all)
    window.app.wait_until(lambda: window.status.value == "2 misspelt words", 20)
    assert [(hit.path, hit.line, hit.byte) for hit in window._search._given[0]] == [("a.txt", 1, 3), ("b.txt", 0, 0)]
    assert snippet(window._search._given[0][0]) == "teh \u2192 the    \u00e9 teh end"


def test_without_the_program_it_is_offered_and_installed_once(window, monkeypatch, typos):
    wait, asked = window.app.wait_until, []
    window.there[0] = None
    monkeypatch.setattr(tools, "install", lambda name: (asked.append(name), window.there.__setitem__(0, typos)))
    window._post(window._spelling.switched)
    wait(lambda: window.of_there.value and "typos" in window.of_text.value, 20)
    assert window.core.spelling._tool_checks() == [] or window.core.settings.current.spelling
    assert _marks(window) == [] and [check.missing for check in window.core.spelling._tool_checks()] == [True]
    window.of_yes.value += 1
    wait(lambda: _marks(window) != [] and not window.of_there.value, 20)
    assert asked == ["typos"]
