"""Real repositories for the tests of the Git pane, and what the pane reads."""

import contextlib
import json
import os
import pathlib
import shutil
import stat
import subprocess

import prism

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust


def git(root, *args, check=True):
    done = subprocess.run(
        ["git", *args], cwd=root, check=check, capture_output=True, encoding="utf-8",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": ":"},
    )
    return done.stdout


def without_settings(monkeypatch, folder):
    """The settings of whoever runs the tests say nothing of how to pull."""
    empty = folder / "gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(empty))


def made(root, **files):
    """A trusted repository at `root` with `files` (`a_py="x = 1"`: a.py) committed."""
    root.mkdir(exist_ok=True)
    git(root, "init", "-b", "main")
    configured(root)
    commit(root, "first", **files)
    Trust().trust(root)
    return root


def configured(root):
    for name, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("core.autocrlf", "false")):
        git(root, "config", name, value)


def remove_folder(folder):
    """A folder gone with what is in it: git's files are read-only on Windows, and rmtree then refuses."""
    for path in filter(pathlib.Path.is_file, folder.rglob("*")):
        path.chmod(stat.S_IREAD | stat.S_IWRITE)
    shutil.rmtree(folder)


def write(root, **files):
    for name, text in files.items():
        (root / name.replace("_", ".")).write_text(text, newline="")


def commit(root, message, **files):
    write(root, **files)
    git(root, "add", "-A")
    git(root, "commit", "--allow-empty", "-m", message)
    return git(root, "rev-parse", "HEAD").strip()


@contextlib.contextmanager
def shown(root, seconds=20):
    """The window on `root`, and the app that runs it, once git was read."""
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=seconds) as app:
            app.wait_until(lambda: window.git_branch.value, 10)
            yield window, app
    finally:
        window.close()


def rows(window):
    """Read here while the window's thread may put other rows: again then."""
    source = window.git_rows_source
    for _again in range(5):
        with contextlib.suppress(IndexError):
            return [_read(source, index) for index in range(source.root_count())]
    return []


def _read(source, index):
    letter = source.icon(index)
    return f"  {letter} {source.label(index)}" if letter else source.label(index)


def choose(window, row, label):
    """A right click on the row that reads `row`, then the item `label`; on the window's thread."""

    def act():
        window.git_rows.selected = rows(window).index(row)
        items = window._git._menu_items()
        assert label in items, items
        window._git._menu_choice(label)

    window._post(act)


def notebook(*sources, ran=0):
    """The text of a notebook as Jupyter writes it, its first cells run `ran` times."""
    cells = [
        {"cell_type": "code", "execution_count": ran or None, "id": f"c{at}", "metadata": {},
         "outputs": [{"name": "stdout", "output_type": "stream", "text": [f"run {ran}\n"]}] if ran else [], "source": source.splitlines(True)}
        for at, source in enumerate(sources)
    ]  # fmt: skip
    return json.dumps({"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}, indent=1) + "\n"
