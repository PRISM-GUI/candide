"""A diagram saved from its right-click menu."""

import gc

import pytest

prism = pytest.importorskip("prism")

from candide.ui import diagram_export
from candide.ui.diagram_export import LOOKS, ExportMenu, _save, file_name


@pytest.fixture
def dialog(monkeypatch):
    asked = []
    monkeypatch.setattr(diagram_export.prism, "choose_files", lambda done, **how: asked.append((done, how)))
    return asked


def one_card():
    diagram = prism.Diagram()
    diagram.add(title="start", shape="terminal")
    return diagram


def test_the_file_is_named_after_the_diagram():
    assert file_name("◇ cache.md #2", "svg") == "cache-md-2.svg"
    assert file_name("◇", "png") == "diagram.png"


@pytest.mark.parametrize("label", LOOKS)
def test_each_look_is_written_where_the_user_said(label, dialog, tmp_path):
    said = []
    _save(label, one_card(), "◇ cache", tmp_path, said.append)
    (done, how), ending = dialog[0], LOOKS[label][0]
    assert how["kind"] == "save" and how["start"] == str(tmp_path / f"cache.{ending}")
    done([str(tmp_path / "mine")], "")   # the ending is added
    written = (tmp_path / f"mine.{ending}").read_bytes()
    assert written.startswith(b"<svg " if ending == "svg" else b"\x89PNG")
    assert said == [f"Saved {tmp_path / 'mine'}.{ending}"]


def test_a_cancelled_dialog_an_empty_diagram_and_a_failed_write_lose_nothing(dialog, tmp_path):
    said = []
    _save("Save as SVG…", prism.Diagram(), "x", tmp_path, said.append)
    assert said == ["There is no diagram to save yet"] and not dialog
    _save("Save as SVG…", one_card(), "x", tmp_path, said.append)
    dialog[0][0]([], "")
    assert len(said) == 1
    dialog[0][0]([str(tmp_path / "no" / "such.svg")], "")
    assert said[1].startswith("Cannot save the diagram")


def test_each_board_of_a_window_has_a_menu_of_its_own(dialog, tmp_path):
    said, opened, diagram = [], [], one_card()
    menus = [
        ExportMenu(one_card, "one", tmp_path, said.append),
        ExportMenu(prism.Diagram, "two", tmp_path, said.append),
    ]
    gc.collect()

    class Window(prism.Model):
        def view(self, vb):
            for menu in menus:
                vb.vstack(lambda menu=menu: (vb.diagram(diagram if menu is menus[0] else prism.Diagram()), vb.context_menu(menu.menu)))

    menus[0].menu.on_open(lambda: opened.append("one"))
    menus[1].menu.on_open(lambda: opened.append("two"))
    prism._click(Window(), "start", right=True)
    assert opened == ["one"]
    menus[0].chosen("Save as SVG…")
    assert len(dialog) == 1 and not said
    menus[1].chosen("Save as SVG…")
    assert len(dialog) == 1 and said == ["There is no diagram to save yet"]
