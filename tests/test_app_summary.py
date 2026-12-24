"""What the Start tab says of the project."""

import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core import setup
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder


@pytest.fixture
def missing(monkeypatch):
    checks = []
    monkeypatch.setattr(setup, "checks", lambda *_a, **_k: list(checks))
    return checks


def _rows(window) -> dict[str, str]:
    rows = window.start_project_rows
    return {rows.label(row): rows.note(row) for row in range(rows.root_count())}


def _click_in(window, section: str, text: str) -> None:
    tree = window.start_rows
    root = next(node for node in map(tree.root_at, range(tree.root_count())) if tree.label(node) == section)
    rows = [tree.child_at(root, index) for index in range(tree.child_count(root))]
    window.start_tree.selected = next(node for node in rows if tree.label(node) == text)


def _click(window, text: str) -> None:
    _click_in(window, "This project", text)


def _open(folder):
    return build_window(open_workspace(folder))


def test_a_plain_folder_has_no_summary(tmp_path, missing):
    Trust().trust(tmp_path)
    window = _open(tmp_path)
    try:
        assert _rows(window) == {}
        assert window.start_rows.shown() == [1]
    finally:
        window.close()


def test_a_build_folder_is_asked_for_then_named(tmp_path, missing):
    Trust().trust(tmp_path)
    (tmp_path / "meson.build").write_text("project('demo', 'c')\n")
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            assert _rows(window)["Meson"] == "no build folder: set one up"
            _click(window, "Meson")
            app.wait_until(lambda: window.setup_popup.open, 10)
            folder = BuildFolder(tmp_path / "build", "build", None, [])
            window._post(lambda: window.core.workspace.set_active_build(folder))
            app.wait_until(lambda: _rows(window)["Meson"] == "builds in build", 10)
    finally:
        window.close()


def test_a_python_project_without_an_environment_offers_to_make_one(tmp_path, missing):
    Trust().trust(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '1'\n")
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            assert _rows(window)["Python"] == "no environment: make one"
            _click(window, "Python")
            app.wait_until(lambda: window.py_popup.open, 10)
    finally:
        window.close()


def test_an_untrusted_repository_says_what_is_off(tmp_path, missing):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            text = "Git, GitHub and agents are off"
            assert _rows(window)[text] == "trust this folder to use them"
            window._post(lambda: setattr(window.trust_popup, "open", False))
            app.wait_until(lambda: not window.trust_popup.open, 10)
            _click(window, text)
            app.wait_until(lambda: window.trust_popup.open, 10)
    finally:
        window.close()


def test_what_is_not_installed_is_named_until_it_is_there(tmp_path, missing):
    Trust().trust(tmp_path)
    missing.append(setup.Check("CMake", "Builds this project", needed=True))
    window = _open(tmp_path)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: _rows(window) == {"Not installed": "CMake"}, 10)
            _click(window, "Not installed")
            app.wait_until(lambda: window.su_popup.open, 10)
            missing.clear()
            window.su_again.value += 1
            app.wait_until(lambda: 0 not in window.start_rows.shown(), 10)
    finally:
        window.close()
