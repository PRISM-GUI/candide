"""The Window tab: what a program made with PRISM shows, beside its code."""

import json
import struct
import zlib

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.window_tab import WINDOW_KEY


def _png(width, height):
    def part(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    rows = (b"\0" + b"\x40\x80\xc0" * width) * height
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


APP = f"""\
import os
import sys
if False:
    import prism
with open("times", "a") as times:
    times.write("x")
with open(os.environ["PRISM_SCREENSHOT"], "wb") as file:
    file.write({_png(4, 3)!r})
"""
SHOW = "Show Its Window\u2026"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "app.py").write_text(APP)
    (tmp_path / "other.py").write_text("x = 1\n")
    (tmp_path / "notes.md").write_text("# Notes\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _see(window, path):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: window.current_path == path, 20)


def _show(window):
    _see(window, "app.py")
    window._post(lambda: window._run_chosen(SHOW))
    window.app.wait_until(lambda: window.wn_there.value and window.wn_title.value == "app.py", 30)


def _times(window):
    return len((window.core.workspace.root / "times").read_text())


def _edit(window, path, text):
    window._post(lambda: (window.core.documents.change(path, text), window._documents[path].set_text(text), window._modified.add(path), window._save_file(path)))


def test_only_a_file_that_uses_prism_offers_it(window):
    _see(window, "other.py")
    assert not window._menu_bar.needs()["prism"]
    _see(window, "app.py")
    assert window._menu_bar.needs()["prism"]


def test_the_window_is_shown_beside_the_code_and_drawn_again_after_a_save(window):
    _show(window)
    assert WINDOW_KEY in window.open_files.to_list() and not window.wn_has_said.value
    assert window.status.value == "The window of app.py"
    assert _times(window) == 1
    _edit(window, "app.py", APP + "print('again')\n")
    window.app.wait_until(lambda: window.wn_said.value == "again", 30)
    assert _times(window) == 2 and window.wn_has_said.value


def test_it_is_not_drawn_again_when_one_does_not_want_it_nor_for_words(window):
    _show(window)
    _see(window, "notes.md")
    _edit(window, "notes.md", "# Other\n")
    window.wn_each_save.value = False
    _see(window, "app.py")
    _edit(window, "app.py", APP + "print('again')\n")
    window.app.wait_until(lambda: "again" in (window.core.workspace.root / "app.py").read_text(), 20)
    assert not window._window_tab._drawing and _times(window) == 1
    window.wn_again.value += 1
    window.app.wait_until(lambda: window.wn_said.value == "again", 30)


def test_the_picture_stays_when_the_program_no_longer_starts(window):
    _show(window)
    _edit(window, "app.py", "import prism\nraise ValueError('oops')\n")
    window.app.wait_until(lambda: "as it was before" in window.wn_title.value, 30)
    assert window.wn_there.value and "ValueError: oops" in window.wn_said.value


def test_a_program_of_the_build_is_chosen(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window._meson, "has_folder", lambda _again: True)
    monkeypatch.setattr(type(window._meson), "system", property(lambda _self: "meson"))
    monkeypatch.setattr(window, "_executables", lambda: ["app"])
    monkeypatch.setattr(window._window_tab, "show", asked.append)
    _see(window, "other.py")
    window._post(lambda: window._run_chosen(SHOW))
    window.app.wait_until(lambda: window.quick_open.open, 20)
    window._post(lambda: window._quick.open_row(0))
    window.app.wait_until(lambda: asked == ["target:app"], 20)


LAB = """\
import prism


class Lab(prism.Model):
    name = prism.field("PRISM")
    rate = prism.field(0.5)
"""


def test_a_click_on_a_widget_goes_to_its_code(window):
    root = window.core.workspace.root
    (root / "lab.py").write_text(LAB)
    window._workspace_changed(["lab.py"])
    widgets = [{"code": name, "x": 0, "y": top, "width": 4, "height": 1} for top, name in enumerate(["Lab", "Lab.rate", "Gone.away"])]
    lists = f'\nwith open(os.environ["PRISM_SCREENSHOT_WIDGETS"], "w") as file:\n    file.write({json.dumps({"width": 4, "widgets": widgets})!r})\n'
    (root / "app.py").write_text(APP + lists)
    window._workspace_changed(["app.py"])
    _show(window)
    window.app.wait_until(lambda: len(window._window_tab._widgets) == 3, 20)
    window.app.wait_until(lambda: "lab.py" in window.core.workspace.files(), 20)
    window._post(lambda: window._window_tab._clicked(1))
    window.app.wait_until(lambda: window.current_path == "lab.py" and window._documents["lab.py"].caret[0] == 5, 20)
    window._post(lambda: window._window_tab._clicked(2))
    window.app.wait_until(lambda: window.status.value == "Gone.away is not in the files of this project", 20)
    window._post(lambda: window._window_tab._clicked(9))  # of a picture that is gone


NESTED = [
    {"code": "Lab", "x": 0, "y": 0, "width": 400, "height": 300},
    {"code": "Lab::group", "x": 10, "y": 10, "width": 200, "height": 100},
    {"code": "Lab::group::rate", "x": 20, "y": 20, "width": 100, "height": 28},
    {"code": "Lab::group::name", "x": 20, "y": 60, "width": 100, "height": 28},
    {"code": "Lab::box", "x": 10, "y": 220, "width": 100, "height": 28},
]


def _tree(window):
    return [(row.label, row.depth) for row in window.wn_tree.rows()]


def _with_widgets(window, widgets):
    """A program that draws its window and says where its widgets are, with the tree of them shown."""
    root = window.core.workspace.root
    (root / "lab.py").write_text(LAB)
    window._workspace_changed(["lab.py"])
    lists = f'\nwith open(os.environ["PRISM_SCREENSHOT_WIDGETS"], "w") as file:\n    file.write({json.dumps({"width": 4, "widgets": widgets})!r})\n'
    (root / "app.py").write_text(APP + lists)
    window._workspace_changed(["app.py"])
    window._post(lambda: setattr(window.wn_parts, "value", True))
    _show(window)
    window.app.wait_until(lambda: bool(_tree(window)), 20)


def test_the_widgets_are_shown_one_inside_the_other(window):
    _with_widgets(window, NESTED)
    assert _tree(window) == [("Lab", 0), ("group", 1), ("rate", 2), ("name", 2), ("box", 1)]


def test_a_click_on_a_row_of_the_tree_goes_to_its_code(window):
    _with_widgets(window, [
        {"code": "Lab", "x": 0, "y": 0, "width": 400, "height": 300},
        {"code": "Lab::rate", "x": 10, "y": 10, "width": 200, "height": 100},
        {"code": "Lab::name", "x": 20, "y": 20, "width": 100, "height": 28},
    ])
    assert _tree(window) == [("Lab", 0), ("rate", 1), ("name", 2)]
    name = window.wn_source.child_at(window.wn_source.child_at(window.wn_source.root_at(0), 0), 0)
    window.app.wait_until(lambda: "lab.py" in window.core.workspace.files(), 20)
    window._post(lambda: window._window_tab._row_clicked(name))
    window.app.wait_until(lambda: window.current_path == "lab.py" and window._documents["lab.py"].caret[0] == 4, 20)


def test_the_widget_of_the_selected_row_is_outlined_as_long_as_it_is_there(window, monkeypatch):
    _with_widgets(window, NESTED)
    outlined = []
    monkeypatch.setattr(type(window.wn_picture), "show_spot", lambda _picture, index: outlined.append(index))
    box = window.wn_source.child_at(window.wn_source.root_at(0), 1)
    window._post(lambda: setattr(window.wn_tree, "selected", box))
    window.app.wait_until(lambda: outlined == [4], 20)
    app = (window.core.workspace.root / "app.py").read_text()
    _edit(window, "app.py", app + "print('once more')\n")
    window.app.wait_until(lambda: window.wn_said.value == "once more", 30)
    assert outlined[-1] == 4 and len(outlined) > 1
    _edit(window, "app.py", app.replace('"code": "Lab::box"', '"code": "Lab::gone"') + "print('again')\n")
    window.app.wait_until(lambda: window.wn_said.value == "again", 30)
    assert outlined[-1] is None


def test_a_node_of_the_tree_keeps_its_number_when_the_window_is_drawn_again(window):
    _with_widgets(window, NESTED)
    group = window.wn_source.child_at(window.wn_source.root_at(0), 0)
    rate = window.wn_source.child_at(group, 0)
    _edit(window, "app.py", (window.core.workspace.root / "app.py").read_text() + "print('again')\n")
    window.app.wait_until(lambda: window.wn_said.value == "again", 30)
    assert window.wn_source.child_at(window.wn_source.root_at(0), 0) == group and window.wn_source.child_at(group, 0) == rate
    assert _tree(window) == [("Lab", 0), ("group", 1), ("rate", 2), ("name", 2), ("box", 1)]


def test_the_tree_is_empty_once_a_program_says_no_widgets(window):
    _with_widgets(window, NESTED)
    _edit(window, "app.py", APP + "print('without')\n")
    window.app.wait_until(lambda: window.wn_said.value == "without", 30)
    assert _tree(window) == [] and window.wn_source.root_count() == 0


def test_what_an_agent_writes_is_not_run(window):
    _show(window)
    (window.core.workspace.root / "app.py").write_text(APP + "print('of an agent')\n")
    window._workspace_changed(["app.py"])
    window.app.wait_until(lambda: "of an agent" in window._documents["app.py"].text, 20)
    assert not window._window_tab._drawing and _times(window) == 1


def test_it_is_drawn_again_at_another_size_or_with_the_other_theme(window):
    _show(window)
    asked = []
    run = window._run_command
    window._run_command = lambda command, /, worker=None, **given: asked.append(given) or run(command, worker=worker, **given)
    window._post(lambda: setattr(window.wn_size, "value", "400 x 700"))
    window.app.wait_until(lambda: len(asked) == 1 and window.wn_title.value == "app.py", 30)
    window._post(lambda: setattr(window.wn_theme, "value", "Light"))
    window.app.wait_until(lambda: len(asked) == 2 and window.wn_title.value == "app.py", 30)
    assert [(each["width"], each["height"], each["theme"]) for each in asked] == [(400, 700, ""), (400, 700, "light")]
