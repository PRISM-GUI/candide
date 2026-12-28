"""Mistakes in a GitHub workflow, offered and shown in the editor, with a stand-in for actionlint."""

import json
import os

import prism
import pytest

from candide.app import build_window
from candide.core import tools, workflow_checks
from candide.core.core import open_workspace
from conftest import write_program

CI = "name: ci\non: push\nbranchs: [main]\n"
MESSAGE = 'unexpected key "branchs" for "push" section: did you mean "branches"?'
MISTAKES = [{
    "message": 'unexpected key "branchs" for "push" section. expected one of "branches", "paths-ignore"',
    "filepath": ".github/workflows/ci.yml",
    "line": 3,
    "column": 1,
    "end_column": 8,
    "kind": "syntax-check",
}]

FAKE = """\
import sys
sys.stdin.read()
print(%(said)s)
sys.exit(1)
"""

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in is a script")


@pytest.fixture
def window(tmp_path, monkeypatch):
    there = [None]
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    (folder / "ci.yml").write_text(CI)
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "bin").mkdir()
    program = str(write_program(tmp_path / "bin", "actionlint", FAKE % {"said": repr(json.dumps(MISTAKES))}))
    monkeypatch.setattr(workflow_checks, "program", lambda _root: there[0])
    monkeypatch.setattr(workflow_checks, "shellcheck", lambda _root: None)
    window = build_window(open_workspace(tmp_path))
    window.there, window.actionlint = there, program
    there[0] = program
    try:
        with prism.headless(window, timeout=30) as app:
            window.app = app
            yield window
    finally:
        window.close()


def test_the_offer_comes_for_a_workflow_and_installs_the_program(window, monkeypatch):
    app, asked = window.app, []
    window.there[0] = None
    monkeypatch.setattr(tools, "install", lambda name: (asked.append(name), window.there.__setitem__(0, window.actionlint)))
    window._post(lambda: window._open("a.py"))
    app.wait_until(lambda: window.current_path == "a.py", 20)
    assert "actionlint" not in window.of_text.value
    window._post(lambda: window._open(".github/workflows/ci.yml"))
    app.wait_until(lambda: window.current_path == ".github/workflows/ci.yml" and window.of_there.value, 20)
    assert "actionlint" in window.of_text.value and window.of_yes.text == "Install"
    window.of_yes.value += 1
    app.wait_until(lambda: asked == ["actionlint-py", "shellcheck-py"] and not window.of_there.value, 20)
    assert asked == ["actionlint-py", "shellcheck-py"]


def test_the_offer_goes_once_the_program_is_installed_another_way(window):
    app = window.app
    window.there[0] = None
    window._post(lambda: window._open(".github/workflows/ci.yml"))
    app.wait_until(lambda: window.of_there.value, 20)
    window.there[0] = window.actionlint  # installed otherwise, as from Set Up Tools
    window._post(lambda: window._open("a.py"))
    app.wait_until(lambda: window.current_path == "a.py", 20)
    window._post(lambda: window._open(".github/workflows/ci.yml"))
    app.wait_until(lambda: window.current_path == ".github/workflows/ci.yml", 20)
    app.wait_until(lambda: not window.of_there.value, 10)


def test_what_it_says_is_under_the_words_of_the_workflow(window, monkeypatch):
    app, shown = window.app, []
    document = prism._prism_ext.BoundDocument
    real = document.set_marks
    monkeypatch.setattr(document, "set_marks", lambda self, marks: (shown.append(marks), real(self, marks)) and None)
    window._post(lambda: window._open(".github/workflows/ci.yml"))
    app.wait_until(lambda: window.current_path == ".github/workflows/ci.yml", 20)
    app.wait_until(lambda: any((2, 0, 8, "error", MESSAGE) in marks for marks in list(shown)), 20)
