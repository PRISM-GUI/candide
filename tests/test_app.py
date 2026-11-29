import pathlib

import pytest

prism = pytest.importorskip("prism")

from candide.app import Editor, language_of, status_line  # noqa: E402


def test_language_comes_from_the_extension():
    assert language_of(pathlib.Path("a/b.py")) == "py"
    assert language_of(pathlib.Path("Makefile")) == ""


def test_status_says_when_the_file_is_modified():
    assert status_line(pathlib.Path("x.py"), saved=True) == "x.py"
    assert status_line(pathlib.Path("x.py"), saved=False) == "x.py (modified)"


def test_opens_and_saves_a_file(tmp_path):
    path = tmp_path / "hello.py"
    path.write_text("print('hello')\n", encoding="utf-8")
    editor = Editor(path)
    prism.run(editor, headless_seconds=0.3)
    assert editor.source.text == "print('hello')\n"

    editor.source.set_text("print('bye')\n")
    editor.write()
    assert path.read_text(encoding="utf-8") == "print('bye')\n"
    assert editor.status.value == status_line(path, saved=True)


def test_a_missing_file_opens_empty(tmp_path):
    editor = Editor(tmp_path / "new.py")
    prism.run(editor, headless_seconds=0.3)
    assert editor.source.text == ""
