import concurrent.futures
import dataclasses
import json
import os
import shutil
import pathlib
import re
import subprocess
import sys
import threading
import types
import time
import warnings
from dataclasses import replace

import prism
import pydantic
import pydantic.json_schema
import pytest
from conftest import menu_items, process_alive
from candide.core.output import OutputEvent


prism = pytest.importorskip("prism")

from candide.app import build_window
from candide.ui.kept_layout import LAYOUT_VERSION
from candide.core import server_choice, tools
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.panels import panel_names
from candide.core.trust import Trust
from candide.core.syntax_download import INDEX_URL
from candide.ui.files import FileTree
from candide.ui.menus import default_keys


def test_the_tree_lists_folders_then_files(tmp_path):
    tree = FileTree(tmp_path, ["b.py", "a.py", "src/z.py", "src/a.py"])

    root = tree.root_at(0)
    children = [tree.child_at(root, index) for index in range(tree.child_count(root))]

    assert [tree.label(node) for node in children] == ["src", "a.py", "b.py"]
    source = tree.id_of("src")
    nested = [tree.child_at(source, index) for index in range(tree.child_count(source))]
    assert [tree.label(node) for node in nested] == ["a.py", "z.py"]
    assert tree.has_children(tree.id_of("a.py")) is False


def test_activating_a_file_opens_it(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        window._activated(window.tree_source.id_of("a.py"))
        assert window.current_text == "x = 1\n"
        assert window.current_path == "a.py"
        assert window.current_language == "python"
    finally:
        window.close()


def test_activating_a_binary_file_says_it_is_not_text(tmp_path):
    (tmp_path / "logo.bin").write_bytes(b"\x89\xff\x00\x01")
    window = build_window(open_workspace(tmp_path))
    try:
        window._activated(window.tree_source.id_of("logo.bin"))
        assert window.current_path is None
        assert window.status.value == "logo.bin is not a text file"
    finally:
        window.close()


def test_enter_on_the_selected_file_opens_it(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        # The workspace folder is the one root, and starts collapsed: the keys open it first.
        walk = ["Down", "Right", "Down", "Enter"]
        window.layout.auto_hidden = [entry for entry in window.layout.auto_hidden if entry["name"] != "files"]
        window.layout.value = prism.dock_split(prism.dock_group("files"), prism.dock_group("start"))
        # The focus order in front of the tree is the dock's business, not this test's.
        for tabs in range(1, 20):
            window.quick_open.open = (
                False  # an attempt that landed on a menu may open a picker
            )
            prism._press_keys(window, ["Tab"] * tabs + walk)
            if window.current_path is not None:
                break
        assert window.current_path == "a.py"
    finally:
        window.close()


def test_selecting_a_file_does_not_open_it(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            node = window.tree_source.id_of("a.py")
            window.files.selected = node
            app.wait_until(lambda: window.files.selected == node, 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
        assert window.open_files.to_list() == ["b.py"]
    finally:
        window.close()


def test_save_writes_the_file(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 2\n")
            window.save_current()
            app.wait_until(lambda: path.read_text(encoding="utf-8") == "x = 2\n", 5)
        assert path.read_text(encoding="utf-8") == "x = 2\n"
        assert window.modified is False
    finally:
        window.close()


def _run_main(monkeypatch, argv, on_run=None):
    """Runs `candide argv` with prism.run and what follows faked: (the models run, what took its place)."""
    from candide import __main__
    from candide.core.launch import candide_command

    runs, execs = [], []

    def fake_run(model, title=None, **_window):
        runs.append(model)
        if on_run:
            on_run(model)

    monkeypatch.setattr(__main__.prism, "run", fake_run)
    monkeypatch.setattr(__main__, "become", lambda target, note="": execs.append(candide_command(target)))
    __main__.main(argv)
    for model in runs:
        if hasattr(model, "close"):
            model.close()
    return runs, execs


def test_no_argument_shows_the_start_window_and_opens_nothing_when_it_is_closed(monkeypatch):
    from candide.ui.start_window import StartWindow

    runs, execs = _run_main(monkeypatch, [])
    assert [isinstance(model, StartWindow) for model in runs] == [True]
    assert execs == []


def test_a_folder_chosen_in_the_start_window_is_opened_by_this_process(monkeypatch, tmp_path):
    from candide.core.launch import candide_command

    runs, execs = _run_main(monkeypatch, [], on_run=lambda start: setattr(start, "chosen", tmp_path))
    assert execs == [candide_command(tmp_path)]


def test_a_window_that_reopens_is_replaced_by_a_new_one_on_the_same_file(monkeypatch, tmp_path):
    from candide.core.launch import candide_command

    path = tmp_path / "a.py"
    path.write_text("x = 1\n")
    monkeypatch.setattr(prism, "quit", lambda: None)
    runs, execs = _run_main(monkeypatch, [str(path)], on_run=lambda window: window.reopen())
    assert runs[0].reopening and execs == [candide_command(path.resolve())]


def test_a_folder_argument_with_a_trailing_slash_opens_that_folder(monkeypatch, tmp_path):
    runs, _ = _run_main(monkeypatch, [str(tmp_path) + "/"])
    assert runs[0].core.workspace.root == tmp_path.resolve()


def test_an_opened_folder_becomes_the_newest_recent_folder(monkeypatch, tmp_path):
    from candide.core.recent import RecentFolders

    _run_main(monkeypatch, [str(tmp_path)])
    assert RecentFolders().folders()[0] == tmp_path.resolve()


def test_a_file_argument_opens_its_folder_and_the_file(tmp_path, monkeypatch):
    from candide import __main__

    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    captured, places = [], []

    def fake_run(window, title=None, **place):
        captured.append(window)
        places.append(place)

    monkeypatch.setattr(__main__.prism, "run", fake_run)
    __main__.main([str(path)])

    window = captured[0]
    assert window.core.workspace.root == pathlib.Path(tmp_path).resolve()
    assert window.current_path == "a.py"
    # Large enough for code and its panels, then as it was left; the file is kept outside the project.
    assert places[0]["width"] >= 1200 and places[0]["remember"].name == "window.json"
    assert not places[0]["remember"].is_relative_to(tmp_path)


def test_the_layout_is_saved_and_restored(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    window.layout.value = prism.dock_split(prism.dock_group("files"))
    window.layout.closed = [name for name, _title, _build in core.panels.entries() if name != "files"]
    saved = window.layout.value
    window.close()

    core = open_workspace(tmp_path)
    restored = build_window(core)
    try:
        assert restored.layout.value == saved
    finally:
        restored.close()


def test_floating_panel_places_are_saved_and_restored(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    place = {"name": "problems", "x": 50.0, "y": 60.0, "width": 400.0, "height": 300.0}
    window.layout.floating = ["problems"]
    window.layout.places = [place]
    window.close()

    restored = build_window(open_workspace(tmp_path))
    try:
        assert restored.layout.places == [place]
    finally:
        restored.close()


def test_a_broken_place_entry_is_dropped(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    layout = window.layout.value
    window.close()
    good = {"name": "problems", "x": 1.0, "y": 2.0, "width": 30.0, "height": 40.0}
    (tmp_path / ".candide" / "layout.kept").write_text(
        json.dumps(
            {
                "version": LAYOUT_VERSION,
                "layout": layout,
                "floating": ["problems"],
                "places": [good, {"name": "log", "x": "left"}, "junk", {"x": 1}],
            }
        ),
        encoding="utf-8",
    )
    restored = build_window(open_workspace(tmp_path))
    try:
        assert restored.layout.places == [good]
    finally:
        restored.close()


def test_a_layout_without_places_restores_none(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        assert window.layout.places == []
    finally:
        window.close()


def test_a_meson_project_gets_the_meson_panel_on_the_right(tmp_path):
    (tmp_path / "meson.build").write_text("project('p', 'c')\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert "meson" in [name for name, _title, _build in core.panels.entries()]
        window.layout.auto_open = "meson"
        assert ("meson", "right") in [(entry["name"], entry["side"]) for entry in window.layout.auto_hidden]
        assert (
            prism._texts(window).count("Filter") == 1
        )  # the options' box
    finally:
        window.close()


def test_other_projects_get_no_meson_panel(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert "meson" not in [name for name, _title, _build in core.panels.entries()]
    finally:
        window.close()


def test_an_old_layout_file_is_ignored(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    old = {
        "panels": ["files"],
        "active": 0,
        "vertical": False,
        "sizes": [],
        "parts": [],
    }
    (candide_dir / "layout.kept").write_text(json.dumps(old), encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == core.panels.default_layout("start")[0]
    finally:
        window.close()


def test_the_panels_below_a_former_candide_kept_low_open_higher_once(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    build_window(open_workspace(tmp_path)).close()
    saved = tmp_path / ".candide" / "layout.kept"
    payload = json.loads(saved.read_text(encoding="utf-8"))
    payload["auto_hidden"] = [{**_side_bar("files", "left"), "size": 240}, {**_side_bar("problems", "bottom"), "size": 220}]
    for sized, height in ((False, 300), (True, 220)):
        kept = {key: value for key, value in payload.items() if key != "sized"} | ({"sized": True} if sized else {})
        saved.write_text(json.dumps(kept), encoding="utf-8")
        window = build_window(open_workspace(tmp_path))
        sizes = {entry["name"]: entry["size"] for entry in window.layout.auto_hidden}
        window.close()
        assert (sizes["files"], sizes["problems"]) == (240, height)


def test_auto_hidden_panels_are_saved_and_restored(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    window.layout.value = prism.dock_group(
        "start", "problems"
    )  # files left its group for the side bar
    window.layout.auto_hidden = [
        {"name": "files", "side": "left", "size": 300.0, "mates": [], "beside": "start"}
    ]
    window.close()

    core = open_workspace(tmp_path)
    restored = build_window(core)
    try:
        assert [entry for entry in restored.layout.auto_hidden if entry["name"] != "outline"] == [
            {
                "name": "files",
                "side": "left",
                "size": 300.0,
                "mates": [],
                "beside": "start",
            }
        ]
        assert "files" not in panel_names(restored.layout.value)
    finally:
        restored.close()


def _side_bar(name, side, mates=(), beside=""):
    return {
        "name": name,
        "side": side,
        "size": 0.0,
        "mates": list(mates),
        "beside": beside,
    }


def _every_panel_on_a_side_bar(window):
    return [
        _side_bar("files", "left"),
        _side_bar("problems", "bottom", ["console", "build"]),
        *(
            _side_bar(name, "bottom")
            for name, _title, _build in window.core.panels.entries()
            if name not in ("files", "problems")
        ),
    ]


def _group_of(layout, name):
    if name in layout["panels"]:
        return layout["panels"]
    return next((group for part in layout["parts"] if (group := _group_of(part, name))), [])


def test_a_tool_panel_an_older_candide_left_among_the_files_goes_to_its_side(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    build_window(open_workspace(tmp_path)).close()
    saved = tmp_path / ".candide" / "layout.kept"
    payload = json.loads(saved.read_text(encoding="utf-8"))
    del payload["tools_apart"]
    payload["layout"] = prism.dock_group("start", "problems", "symbol_graph", active=1)
    payload["auto_hidden"] = [_side_bar("files", "left"), _side_bar("console", "bottom")]
    saved.write_text(json.dumps(payload), encoding="utf-8")
    restored = build_window(open_workspace(tmp_path))
    try:
        folded = {entry["name"]: entry["side"] for entry in restored.layout.auto_hidden}
        assert folded["problems"] == folded["symbol_graph"] == "bottom"
        assert _group_of(restored.layout.value, "start") == ["start"]
    finally:
        restored.close()


def test_a_closed_panel_opens_again_by_its_area_not_among_the_files(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            others = [name for name, _title, _build in window.core.panels.entries() if name != "problems"]
            window.layout.value = prism.dock_group("start")
            window.layout.auto_hidden = []
            window.layout.closed = [*others, "problems"]
            window._post(lambda: window._reveal_panel("problems"))
            app.wait_until(lambda: "problems" not in window.layout.closed, 5)
            app.wait_until(lambda: _group_of(window.layout.value, "problems") == ["problems"], 5)
            assert window.layout.value["vertical"]
    finally:
        window.close()


def test_reset_layout_folds_every_tool_panel_and_keeps_the_open_files(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=20) as app:
            window.open_file("a.py")
            window.layout.closed = ["build"]
            window.layout.auto_hidden = []
            window.layout.value = prism.dock_split(prism.dock_group("files", "run"), prism.dock_group("a.py"))
            app.wait_until(lambda: window.layout.value["parts"], 5)
            window._post(window._kept_layout.reset_layout)
            app.wait_until(lambda: window.layout.value["panels"] == ["a.py"], 5)
            tools = {name for name, _title, _build in window.core.panels.entries()}
            assert {entry["name"] for entry in window.layout.auto_hidden} == tools
            assert window.layout.closed == window.core.panels.held_back
    finally:
        window.close()


def test_every_tool_panel_has_an_icon_of_its_own(tmp_path):
    (tmp_path / "meson.build").write_text("project('p', 'c')\n", encoding="utf-8")
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        shown = {name for name, _title, _build in window.core.panels.entries()}  # not the panels of other build systems
        icons = [icon for name, _title, _build, icon in window.core.panels.dock_panels() if name in shown]
        assert all(icons) and len(set(icons)) == len(icons)
    finally:
        window.close()


def _reopened(tmp_path, change=None):
    window = build_window(open_workspace(tmp_path))
    if change:
        change(window)
    window.close()
    return build_window(open_workspace(tmp_path))


@pytest.mark.parametrize("said", [True, False])
def test_the_file_that_was_shown_is_the_current_one_again(tmp_path, said):
    names = ["a.py", "b.py", "c.py"]
    window = _window_with_files(tmp_path, names)
    with prism.headless(window, timeout=20) as app:
        for name in names:
            window.open_file(name)
        app.wait_until(lambda: window.current_path == "c.py", 10)
        window.open_file("b.py")
        app.wait_until(lambda: window.current_path == "b.py", 10)
    window.close()
    saved = window.core.persist_dir / "layout.kept"
    if not said:  # by a Candide from before
        layout = json.loads(saved.read_text(encoding="utf-8"))
        del layout["current"]
        saved.write_text(json.dumps(layout), encoding="utf-8")
    again = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(again, timeout=20) as app:
            app.wait_until(lambda: again.current_path == "b.py" and again.status.value == "b.py", 10)
    finally:
        again.close()


def test_a_layout_with_every_panel_on_a_side_bar_comes_back(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")

    def hide_everything(window):
        window.layout.value = prism.dock_group("start")
        window.layout.auto_hidden = _every_panel_on_a_side_bar(window)

    restored = _reopened(tmp_path, hide_everything)
    try:
        assert restored.layout.auto_hidden == _every_panel_on_a_side_bar(restored)
        assert restored.layout.value == prism.dock_group("start")
    finally:
        restored.close()
    again = build_window(open_workspace(tmp_path))
    try:
        assert again.layout.auto_hidden == _every_panel_on_a_side_bar(again)
        assert again.layout.value == prism.dock_group("start")
    finally:
        again.close()


def test_closed_floating_and_auto_open_panels_are_saved_and_restored(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")

    def spread_out(window):
        window.layout.value = prism.dock_group("start", "problems")
        window.layout.closed = ["console"]
        window.layout.floating = ["build"]
        window.layout.auto_hidden = [_side_bar("files", "left")]
        window.layout.auto_open = "files"

    restored = _reopened(tmp_path, spread_out)
    try:
        assert restored.layout.closed == ["console", *restored.core.panels.held_back]
        assert restored.layout.floating == ["build"]
        assert restored.layout.auto_open == "files"
        docked = _group_of(restored.layout.value, "problems")
        assert docked[:2] == ["start", "problems"]  # put together by the user, so kept so
        assert "terminal" in docked  # one the saved layout does not name: beside its area's others
        assert not {"console", "build", "files"} & set(docked)
    finally:
        restored.close()


def test_a_broken_closed_floating_or_auto_open_entry_is_ignored(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    layout = window.layout.value
    window.close()
    (tmp_path / ".candide" / "layout.kept").write_text(
        json.dumps(
            {
                "version": LAYOUT_VERSION,
                "layout": layout,
                "closed": "console",
                "floating": [3, None],
                "auto_open": 7,
            }
        ),
        encoding="utf-8",
    )
    restored = build_window(open_workspace(tmp_path))
    try:
        assert restored.layout.closed == restored.core.panels.held_back
        assert restored.layout.floating == []
        assert restored.layout.auto_open == ""
    finally:
        restored.close()


def test_the_meson_panel_keeps_its_side_bar_entry_once_the_dock_is_built(tmp_path):
    (tmp_path / "meson.build").write_text("project('p', 'c')\n", encoding="utf-8")
    saved = [_side_bar("meson", "right"), _side_bar("files", "left"), _side_bar("outline", "left"), _side_bar("tests", "right")]

    def hide_meson(window):
        window.layout.value = prism.dock_group("start")
        window.layout.auto_hidden = saved

    restored = _reopened(tmp_path, hide_meson)
    try:
        prism._texts(restored)
        assert restored.layout.auto_hidden == saved
    finally:
        restored.close()


def test_a_broken_auto_hidden_entry_is_dropped(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    layout = window.layout.value
    window.close()
    (tmp_path / ".candide" / "layout.kept").write_text(
        json.dumps(
            {
                "version": LAYOUT_VERSION,
                "layout": layout,
                "auto_hidden": [
                    {"name": "files", "side": "middle"},
                    "junk",
                    {"side": "left"},
                ],
            }
        ),
        encoding="utf-8",
    )
    restored = build_window(open_workspace(tmp_path))
    try:
        assert restored.layout.auto_hidden == []
    finally:
        restored.close()


def test_an_auto_hidden_entry_keeps_the_panel_it_docks_back_beside():
    from candide.ui.kept_layout import _valid_auto_hidden

    kept = _valid_auto_hidden([{"name": "files", "side": "left", "beside": "start"}])
    assert kept[0]["beside"] == "start"
    assert (
        _valid_auto_hidden([{"name": "files", "side": "left", "beside": 3}])[0][
            "beside"
        ]
        == ""
    )


def test_a_saved_layout_of_this_version_is_restored(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    saved = {
        "panels": ["files"],
        "active": 0,
        "vertical": False,
        "sizes": [],
        "parts": [],
    }
    (candide_dir / "layout.kept").write_text(
        json.dumps({"version": LAYOUT_VERSION, "layout": saved}), encoding="utf-8"
    )
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert _group_of(window.layout.value, "files") == ["files", "outline"]
        assert window.layout.auto_hidden != core.panels.default_layout("start")[1]
    finally:
        window.close()


def test_every_panel_builds(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    errors = []
    prism.on_error(errors.append)
    try:
        prism._texts(window)
        assert errors == []
    finally:
        prism.on_error(None)
        window.close()


def test_a_facts_change_from_another_thread_updates_the_problems(tmp_path):
    import threading

    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            fact = Fact(
                kind="diagnostic",
                location=Location("a.py", Range(Position(0, 0), Position(0, 1))),
                source="a test",
                version=0,
                message="bad type",
                data={"severity": "error"},
            )
            thread = threading.Thread(
                target=core.facts.replace, args=("a test", "a.py", [fact])
            )
            thread.start()
            thread.join()
            app.wait_until(lambda: "bad type" in window.problems_source.text(), 5)
        assert "a.py:1:1: error: bad type" == window.problems_source.text()
    finally:
        window.close()


def test_the_tree_is_rebuilt_on_the_logic_thread(tmp_path):
    import threading

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    calls = []
    rebuild = window.tree_source.set_files

    def spy(files, folders):
        calls.append(prism.is_logic_thread())
        rebuild(files, folders)

    window.tree_source.set_files = spy
    try:
        with prism.headless(window, timeout=10) as app:
            thread = threading.Thread(
                target=window._workspace_changed, args=({"a.py"},)
            )
            thread.start()
            thread.join()
            app.wait_until(lambda: calls, 5)
        assert calls == [True]
    finally:
        window.close()


def test_problems_refresh_happens_on_the_logic_thread(tmp_path):
    import threading

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    threads = []
    refresh = window._marks.show_problems

    def spy():
        threads.append(prism.is_logic_thread())
        refresh()

    window._marks.show_problems = spy
    try:
        with prism.headless(window, timeout=10) as app:
            thread = threading.Thread(target=window._marks.facts_changed, args=("a.py",))
            thread.start()
            thread.join()
            app.wait_until(lambda: threads, 5)
        assert threads == [True]
    finally:
        window.close()


def test_unsaved_edits_survive_switching_files(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 99\n")
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window.current_text == "x = 99\n"
        assert window.modified is True
        assert "modified" in window.status.value
        assert path.read_text(encoding="utf-8") == "x = 1\n"
    finally:
        window.close()


def test_opening_two_files_adds_two_tabs_and_selects_the_second(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
        assert window.open_files.to_list() == ["a.py", "b.py"]
        assert window.current_file.value == "b.py"
        assert window.current_text == "y = 2\n"
    finally:
        window.close()


def test_picking_an_open_file_selects_its_tab_without_adding_one(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window.open_file("a.py")
            app.wait_until(lambda: window.current_file.value == "a.py", 5)
        assert window.open_files.to_list() == ["a.py", "b.py"]
        assert window.current_path == "a.py"
        assert window.current_text == "x = 1\n"
    finally:
        window.close()


def test_editing_one_tab_does_not_change_the_other(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._documents["b.py"].set_text("y = 3\n")
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window.current_text == "x = 1\n"
        assert window._documents["b.py"].text == "y = 3\n"
    finally:
        window.close()


def test_a_cpp_file_gets_the_cpp_language(tmp_path):
    (tmp_path / "a.cpp").write_text("int main() {}\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.cpp")
            app.wait_until(lambda: window.current_path == "a.cpp", 5)
        assert window._documents["a.cpp"].language == "cpp"
        assert window.current_language == "cpp"
    finally:
        window.close()


def test_closing_a_tab_removes_it_and_selects_the_neighbour(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window.open_files.erase(1)
            app.wait_until(lambda: window.open_files.to_list() == ["a.py"], 5)
        assert window.current_file.value == "a.py"
        assert window.current_path == "a.py"
    finally:
        window.close()


def test_closing_an_unsaved_tab_keeps_its_buffer(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 99\n")
            window.open_files.erase(0)
            app.wait_until(lambda: "unsaved" in window.status.value, 5)
        assert "unsaved" in window.status.value
        assert window._documents["a.py"].text == "x = 99\n"
        assert path.read_text(encoding="utf-8") == "x = 1\n"
    finally:
        window.close()


def test_closing_a_tab_before_the_shown_one_keeps_the_shown_file(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "c.py").write_text("z = 3\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            for name in ("a.py", "b.py", "c.py"):
                window.open_file(name)
                app.wait_until(lambda name=name: window.current_path == name, 5)
            window.open_files.erase(0)
            app.wait_until(lambda: window.open_files.to_list() == ["b.py", "c.py"], 5)
        assert window.current_path == "c.py"
        assert window.current_file.value == "c.py"
        assert core.documents.get("b.py") is not None
        assert core.documents.get("c.py") is not None
    finally:
        window.close()


def test_closing_a_tab_after_a_drag_closes_the_right_file(tmp_path):
    for name in ("a.py", "b.py", "c.py"):
        (tmp_path / name).write_text(f"{name}\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            for name in ("a.py", "b.py", "c.py"):
                window.open_file(name)
                app.wait_until(lambda name=name: window.current_path == name, 5)
            window.open_files.move(0, 2)
            app.wait_until(
                lambda: window.open_files.to_list() == ["b.py", "c.py", "a.py"], 5
            )
            window.open_files.erase(0)
            app.wait_until(lambda: window.open_files.to_list() == ["c.py", "a.py"], 5)
        assert core.documents.get("a.py") is not None
        assert core.documents.get("c.py") is not None
        assert core.documents.get("b.py") is None
        assert window.current_path == "c.py"
        assert window.status.value == "c.py"
    finally:
        window.close()


def test_reopening_a_closed_file_reloads_it_from_disk(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_files.erase(0)
            app.wait_until(lambda: window.current_path is None, 5)
            path.write_text("x = 2\n", encoding="utf-8")
            window.open_file("a.py")
            app.wait_until(lambda: window.current_text == "x = 2\n", 5)
        assert window.current_text == "x = 2\n"
        assert window.modified is False
        assert core.documents.get("a.py").text == "x = 2\n"
    finally:
        window.close()


def test_a_closed_file_reopens_without_its_find_bar(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            document.open_find("x")
            app.wait_until(lambda: document.selection == ((0, 0), (0, 1)), 5)
            window.open_files.erase(0)
            app.wait_until(lambda: window.current_path is None, 5)
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            prism._inject_input([], "z")  # an open bar would take the letter as its query
            app.wait_until(lambda: document.text == "z = 1\n", 5)
    finally:
        window.close()


def test_save_writes_only_the_selected_file(tmp_path):
    a = tmp_path / "a.py"
    b = tmp_path / "b.py"
    a.write_text("x = 1\n", encoding="utf-8")
    b.write_text("y = 2\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._documents["b.py"].set_text("y = 3\n")
            window.save_current()
            app.wait_until(lambda: b.read_text(encoding="utf-8") == "y = 3\n", 5)
        assert a.read_text(encoding="utf-8") == "x = 1\n"
        assert b.read_text(encoding="utf-8") == "y = 3\n"
    finally:
        window.close()


def test_a_failing_layout_save_does_not_skip_close(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    closed = []
    close_core = core.close

    def record():
        closed.append(True)
        close_core()

    def explode():
        raise OSError("disk full")

    core.close = record
    window._kept_layout.save_layout = explode
    window.close()

    assert closed == [True]


def test_a_side_that_cannot_close_does_not_keep_the_core_open(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    closed = []
    close_core = core.close

    def record():
        closed.append(True)
        close_core()

    def explode():
        raise OSError("cannot close")

    core.close = record
    window._spelling.close = explode

    with pytest.raises(OSError):
        window.close()

    assert closed == [True]


def test_what_the_start_window_asked_the_first_time_is_not_asked_again_in_the_project(tmp_path, monkeypatch):
    from candide import __main__
    from candide.core.first_start import is_first

    became = []
    monkeypatch.setattr(__main__, "become", lambda target, note="": became.append(target))
    monkeypatch.setattr(__main__.prism, "run", lambda start, **how: start.open(tmp_path))
    monkeypatch.setattr(__main__.prism, "quit", lambda: None)
    assert is_first()
    __main__.main([])
    assert became == [tmp_path] and not is_first()


def test_a_close_error_does_not_hide_the_run_error(tmp_path, monkeypatch):
    from candide import __main__

    class FakeWindow:
        def __init__(self, core):
            self.core = core
            self.may_close = lambda: True
            self.files_dropped = lambda paths, x, y: None
            self.welcome = lambda: None

        def close(self):
            self.core.close()
            raise OSError("close failed")

    monkeypatch.setattr(
        __main__, "build_window", lambda core, initial=None: FakeWindow(core)
    )

    def explode(*args, **kwargs):
        raise RuntimeError("run failed")

    monkeypatch.setattr(__main__.prism, "run", explode)
    with pytest.raises(RuntimeError, match="run failed"):
        __main__.main([str(tmp_path)])


def test_a_wrong_layout_shape_falls_back_to_the_default(tmp_path):

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    (candide_dir / "layout.kept").write_text('{"foo": 1}', encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == core.panels.default_layout("start")[0]
    finally:
        window.close()


def test_a_layout_naming_none_of_the_panels_is_kept_and_the_dock_fits_it(tmp_path):
    import json

    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    layout = {
        "panels": ["ghost"],
        "active": 0,
        "vertical": False,
        "sizes": [],
        "parts": [],
    }
    (candide_dir / "layout.kept").write_text(
        json.dumps({"version": LAYOUT_VERSION, "layout": layout}), encoding="utf-8"
    )
    window = build_window(open_workspace(tmp_path))
    try:
        assert _group_of(window.layout.value, "start") == ["start"]  # where the files will open
    finally:
        window.close()


def test_a_symlinked_candide_folder_is_not_used(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".candide").symlink_to(outside, target_is_directory=True)

    core = open_workspace(root)
    try:
        assert core.persist_dir is None
    finally:
        core.close()
    assert list(outside.iterdir()) == []


def test_saving_the_layout_replaces_a_symlink(tmp_path):
    import json

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text("keep", encoding="utf-8")
    link = candide_dir / "layout.kept"
    link.symlink_to(target)

    core = open_workspace(tmp_path)
    window = build_window(core)
    window.close()

    assert target.read_text(encoding="utf-8") == "keep"
    assert not link.is_symlink()
    assert json.loads(link.read_text(encoding="utf-8"))


def test_a_planted_temp_symlink_is_not_written_through(tmp_path):
    import json

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    target = tmp_path / "elsewhere.txt"
    target.write_text("keep", encoding="utf-8")
    (candide_dir / "layout.kept.tmp").symlink_to(target)

    core = open_workspace(tmp_path)
    window = build_window(core)
    window.close()

    assert target.read_text(encoding="utf-8") == "keep"
    assert json.loads((candide_dir / "layout.kept").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["facts.duckdb", "facts.duckdb.wal"])
def test_a_symlinked_facts_file_is_not_opened(tmp_path, name):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    target = tmp_path / "elsewhere.db"
    target.write_text("keep", encoding="utf-8")
    (candide_dir / name).symlink_to(target)

    core = open_workspace(tmp_path)
    try:
        assert core.persist_dir is None
    finally:
        core.close()

    assert target.read_text(encoding="utf-8") == "keep"


def test_picking_a_deleted_file_reports_it_is_gone(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        node = window.tree_source.id_of("a.py")
        (tmp_path / "a.py").unlink()

        window._activated(node)

        assert "gone" in window.status.value
    finally:
        window.close()


def test_ctrl_s_saves_through_the_file_menu(tmp_path):
    path = tmp_path / "a.py"
    path.write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core, tmp_path / "a.py")
    try:
        window._documents["a.py"].set_text("x = 3\n")
        prism._press_keys(window, ["Ctrl+S"])
        assert path.read_text(encoding="utf-8") == "x = 3\n"
    finally:
        window.close()


def test_saving_a_file_with_windows_line_endings_keeps_them(tmp_path):
    path = tmp_path / "a.py"
    path.write_bytes(b"x = 1\r\ny = 2\r\n")
    window = build_window(open_workspace(tmp_path), path)
    try:
        assert window._documents["a.py"].text == "x = 1\ny = 2\n"
        window._documents["a.py"].set_text("x = 3\ny = 2\n")
        window.save_current()
        assert path.read_bytes() == b"x = 3\r\ny = 2\r\n"
    finally:
        window.close()


def test_the_file_tree_has_no_detail_panel(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert "No selection" not in prism._texts(window)
    finally:
        window.close()


def test_the_file_tree_has_a_filter_box_that_keeps_matching_files_and_their_folders(
    tmp_path,
):
    window = _window_with_files(tmp_path, ["a.py", "src/widget.py"])
    try:
        window.layout.auto_open = "files"
        assert "Filter" in prism._texts(window)
        window.files.filter = "widget"
        assert [row.label for row in window.files.rows()] == [
            tmp_path.name,
            "src",
            "widget.py",
        ]
    finally:
        window.close()


def _window_with_files(tmp_path, names):
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {name}\n", encoding="utf-8")
    return build_window(open_workspace(tmp_path))


def test_the_go_to_file_item_opens_quick_open(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "src/b.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            window._menu_chosen("Go to File…")
            app.wait_until(lambda: window.quick_open.open, 5)
            assert window.quick_results.to_list() == ["a.py", "src/b.py"]
    finally:
        window.close()


def test_typing_filters_and_enter_opens_the_best_match(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "src/widget.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            window._menu_chosen("Go to File…")
            window.quick_query.value = "wdg"
            app.wait_until(
                lambda: window.quick_results.to_list() == ["src/widget.py"], 5
            )
            window._quick.accept()
            app.wait_until(lambda: window.current_path == "src/widget.py", 5)
            assert window.quick_open.open is False
    finally:
        window.close()


def test_picking_a_result_selects_the_tab_of_an_open_file(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "b.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._menu_chosen("Go to File…")
            app.wait_until(
                lambda: window.quick_results.to_list() == ["b.py", "a.py"], 5
            )
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window.open_files.to_list() == ["a.py", "b.py"]
    finally:
        window.close()


def test_ctrl_p_opens_quick_open(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        prism._press_keys(window, ["Ctrl+P"])
        assert window.quick_open.open is True
        assert window.quick_results.to_list() == ["a.py"]
    finally:
        window.close()


def _quick_open_by_keys(app, window):
    app.press_keys(["Ctrl+P"])
    app.wait_until(lambda: window.quick_open.open, 5)


def test_enter_in_the_query_opens_the_best_match(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "src/widget.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            _quick_open_by_keys(app, window)
            app.type_text("wdg")
            app.wait_until(
                lambda: window.quick_results.to_list() == ["src/widget.py"], 5
            )
            app.press_keys(["Enter"])
            app.wait_until(lambda: window.current_path == "src/widget.py", 5)
        assert window.quick_open.open is False
    finally:
        window.close()


def test_arrows_and_pages_move_the_selection_and_enter_opens_it(tmp_path):
    window = _window_with_files(tmp_path, [f"f{index:02}.py" for index in range(15)])
    try:
        with prism.headless(window, timeout=10) as app:
            _quick_open_by_keys(app, window)
            assert window.quick_results.selected == 0  # what Enter takes
            app.press_keys(["Down"])
            assert window.quick_results.selected == 1
            app.press_keys(["PageDown"])
            assert window.quick_results.selected == 11
            app.press_keys(["PageUp", "Up", "Down"])
            assert window.quick_results.selected == 1
            assert window.quick_open.open is True
            assert window.current_path is None
            app.press_keys(["Enter"])
            app.wait_until(lambda: window.current_path == "f01.py", 5)
    finally:
        window.close()


def test_diagnostics_become_marks_in_bytes(tmp_path, monkeypatch):
    import threading

    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    (tmp_path / "a.py").write_text("é = undefined\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            shown, document = [], prism._prism_ext.BoundDocument
            real = document.set_marks
            monkeypatch.setattr(document, "set_marks", lambda self, marks: (shown.append(marks), real(self, marks)) and None)
            fact = Fact(
                kind="diagnostic",
                location=Location("a.py", Range(Position(0, 4), Position(0, 13))),
                source="test",
                version=0,
                message="undefined name",
                data={"severity": "error"},
            )
            thread = threading.Thread(
                target=core.facts.replace, args=("test", "a.py", [fact])
            )
            thread.start()
            thread.join()
            # among others: a real language server may have its own word on this file
            mark = (0, 5, 14, "error", "undefined name")
            app.wait_until(lambda: any(mark in marks for marks in list(shown)), 5)
    finally:
        window.close()


class _FakeServer:
    """A language server that answers at once, from another thread like a real one."""

    def __init__(
        self,
        definition=(),
        declaration=(),
        references=(),
        header=None,
        symbols=(),
        renames=(),
        rename_error=None,
        formats=(),
        format_gate=None,
        actions=(),
    ):
        import concurrent.futures

        self._pool = concurrent.futures.ThreadPoolExecutor(1)
        self._definition = list(definition)
        self._declaration = list(declaration)
        self._references = list(references)
        self._header = header
        self._symbols = list(symbols)
        self._renames = list(renames)
        self._rename_error = rename_error
        self._formats = list(formats)
        self._format_gate = (
            format_gate  # an Event the answer waits for: the user types meanwhile
        )
        self.format_asks = []
        self._actions = list(actions)
        self.action_asks = []
        self.renamed_to = []
        self.hovers = []
        self.symbol_queries = []

    def hover_async(self, loc):
        self.hovers.append(loc)
        return self._pool.submit(lambda: f"hover at {loc.range.start.character}")

    def completions_async(self, loc):
        from candide.core.code_model import Completion

        return self._pool.submit(lambda: [Completion("path", "", "module")])

    def signature_async(self, loc):
        from candide.core.code_model import Signature

        return self._pool.submit(lambda: Signature("area(width, height)", (5, 10), "Of a box."))

    def colours_async(self, path):
        return self._pool.submit(list)

    def hints_async(self, path, lines):
        return self._pool.submit(list)

    def uses_async(self, loc):
        return self._pool.submit(lambda: [each.range for each in self._references if each.path == loc.path])

    def definition_async(self, loc):
        return self._pool.submit(lambda: self._definition)

    def declaration_async(self, loc):
        return self._pool.submit(lambda: self._declaration)

    def references_async(self, loc):
        return self._pool.submit(lambda: self._references)

    def switch_source_header_async(self, path):
        return self._pool.submit(lambda: self._header)

    def document_symbols_async(self, path):
        return self._pool.submit(
            lambda: [s for s in self._symbols if s.location.path == path]
        )

    def rename_async(self, loc, new_name):
        self.renamed_to.append(new_name)

        def answer():
            if self._rename_error is not None:
                from candide.core.code_model import RenameError

                raise RenameError(self._rename_error)
            return [replace(edit, new_text=new_name) for edit in self._renames]

        return self._pool.submit(answer)

    def code_actions_async(self, loc):
        self.action_asks.append(loc)
        return self._pool.submit(lambda: self._actions)

    def run_command_async(self, path, command):
        from candide.core.code_model import CommandError

        def answer():
            if command.name == "refuse":
                raise CommandError("not here")
            return list(command.arguments)

        return self._pool.submit(answer)

    def formatting_async(self, path, tab_size, insert_spaces, lines=None):
        self.format_asks.append((path, tab_size, insert_spaces) if lines is None else (path, lines))

        def answer():
            if self._format_gate is not None:
                self._format_gate.wait(5)
            return [edit for edit in self._formats if edit.path == path]

        return self._pool.submit(answer)

    def workspace_symbols_async(self, query):
        self.symbol_queries.append(query)
        return self._pool.submit(
            lambda: [s for s in self._symbols if query.lower() in s.name.lower()]
        )


def _window_with_server(tmp_path, monkeypatch, server, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    core = open_workspace(tmp_path)
    monkeypatch.setitem(core.code_model._providers, "python", server)
    return build_window(core)


def _ask_on_logic_thread(app, window, ask):
    answers = []
    window._post(lambda: answers.append(ask()))
    app.wait_until(lambda: answers, 5)
    return answers[0]


def test_hover_answers_from_the_cache_once_the_server_answered(tmp_path, monkeypatch):
    server = _FakeServer()
    window = _window_with_server(tmp_path, monkeypatch, server, {"a.py": "é = 1\n"})
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]

            def hover():
                return window._lsp.hover("a.py", document, 0, 2)

            assert _ask_on_logic_thread(app, window, hover) is None
            app.wait_until(
                lambda: _ask_on_logic_thread(app, window, hover) == "hover at 1", 5
            )
        assert len(server.hovers) == 1
    finally:
        window.close()


def test_an_edit_drops_the_hover_cache(tmp_path, monkeypatch):
    server = _FakeServer()
    window = _window_with_server(tmp_path, monkeypatch, server, {"a.py": "x = 1\n"})
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]

            def hover():
                return window._lsp.hover("a.py", document, 0, 0)

            _ask_on_logic_thread(app, window, hover)
            app.wait_until(lambda: _ask_on_logic_thread(app, window, hover), 5)
            document.set_text("x = 2\n")
            app.wait_until(lambda: window.modified, 5)
            assert _ask_on_logic_thread(app, window, hover) is None
        assert len(server.hovers) == 2
    finally:
        window.close()


def test_completions_come_from_the_server(tmp_path, monkeypatch):
    server = _FakeServer()
    window = _window_with_server(tmp_path, monkeypatch, server, {"a.py": "os.pa\n"})
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]

            def complete():
                return window._lsp.completions("a.py", document, 0, 5)

            assert _ask_on_logic_thread(app, window, complete) == []
            app.wait_until(
                lambda: (
                    _ask_on_logic_thread(app, window, complete)
                    == [("path", "path", "module", False, None, False)]
                ),
                5,
            )
    finally:
        window.close()


def test_a_call_typed_shows_what_it_takes_and_a_name_its_other_uses(tmp_path, monkeypatch):
    from candide.core.location import Location, Position, Range

    uses = [Location("a.py", Range(Position(line, 0), Position(line, 1))) for line in (0, 1)]
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(references=uses), {"a.py": "x = 1\nx + 2\n"})
    try:
        with prism.headless(window, timeout=20) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            window._post(lambda: document.set_caret(1, 0))
            app.wait_until(lambda: document.uses == [(0, 0, 1), (1, 0, 1)], 5)

            document.set_text("x = area")
            document.set_caret(0, 8)
            document.focus()
            app.wait_until(lambda: document.caret == (0, 8), 5)
            app.type_text("(")
            app.wait_until(lambda: document.call_hint == "area(width, height)", 5)
            window._post(lambda: document.set_caret(0, 0))
            app.wait_until(lambda: document.call_hint is None, 5)

            window._post(lambda: window._edit_chosen("Show What the Call Takes"))
            app.wait_until(lambda: window.status.value == "The caret is not among a call's arguments", 5)
    finally:
        window.close()


def test_f12_opens_the_definition_and_moves_the_caret(tmp_path, monkeypatch):
    from candide.core.location import Location, Position, Range

    target = Location("b.py", Range(Position(1, 2), Position(1, 3)))
    server = _FakeServer(definition=[target])
    window = _window_with_server(
        tmp_path, monkeypatch, server, {"a.py": "x = 1\n", "b.py": "y = 2\né = 3\n"}
    )
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["F12"])
            app.wait_until(lambda: window.current_path == "b.py", 5)
            app.wait_until(lambda: window._documents["b.py"].caret == (1, 3), 5)
    finally:
        window.close()


def test_f12_selects_the_name_it_lands_on(tmp_path, monkeypatch):
    from candide.core.location import Location, Position, Range

    target = Location("b.py", Range(Position(1, 0), Position(1, 6)))
    server = _FakeServer(definition=[target])
    window = _window_with_server(
        tmp_path,
        monkeypatch,
        server,
        {"a.py": "x = 1\n", "b.py": "y = 2\nhelper = 3\n"},
    )
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["F12"])
            app.wait_until(lambda: window.current_path == "b.py", 5)
            app.wait_until(lambda: window._documents["b.py"].caret == (1, 0), 5)
            assert window._documents["b.py"].selection == ((1, 0), (1, 6))
    finally:
        window.close()


def test_a_definition_outside_the_workspace_opens_read_only_and_back_returns(tmp_path_factory, tmp_path, monkeypatch):
    from candide.core.location import Location, Position, Range

    header = tmp_path_factory.mktemp("library") / "lib.py"
    header.write_text("import os\ndef helper(): ...\n", encoding="utf-8")
    target = Location(str(header), Range(Position(1, 4), Position(1, 10)))
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(definition=[target]), {"a.py": "x = 1\n"})
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["F12"])
            app.wait_until(lambda: window.current_path == str(header), 5)
            assert window._documents[str(header)].selection == ((1, 4), (1, 10))
            assert window._tab_title(str(header)) == "lib.py (read-only)"
            window._post(window._going.go_back)
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(window._going.go_forward)
            app.wait_until(lambda: window.current_path == str(header), 5)
    finally:
        window.close()


def _window_with_commands(tmp_path, register):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    core = open_workspace(tmp_path)
    register(core.commands)
    return build_window(core)


def _palette_by_keys(app, window):
    app.press_keys(["Ctrl+Shift+P"])
    app.wait_until(lambda: window.quick_open.open, 5)
    assert window.quick_query.value == ">"


def test_the_palette_runs_the_command_enter_picks(tmp_path):
    def register(commands):
        @commands.command("test.ping")
        def ping():
            """Answers pong."""
            return "pong"

    window = _window_with_commands(tmp_path, register)
    try:
        with prism.headless(window, timeout=10) as app:
            _palette_by_keys(app, window)
            app.type_text("ping")
            app.wait_until(
                lambda: window.quick_results.to_list() == ["test.ping — Answers pong."],
                5,
            )
            app.press_keys(["Enter"])
            app.wait_until(lambda: window.status.value == "test.ping: pong", 5)
        assert window.quick_open.open is False
    finally:
        window.close()


def test_the_palette_lists_the_window_commands_not_those_needing_arguments(tmp_path):
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        with prism.headless(window, timeout=10) as app:
            _palette_by_keys(app, window)
            names = [item.split("  (")[0] for item in window.quick_results.to_list()]
        assert {"File: Save", "Go: Go to File…", "File: Settings…"} <= set(names)
        assert not [name for name in names if name.startswith("facts.query")]
    finally:
        window.close()


def test_a_failing_command_names_its_error_in_the_status(tmp_path):
    def register(commands):
        @commands.command("test.broken")
        def broken():
            raise RuntimeError("no build directory")

    window = _window_with_commands(tmp_path, register)
    try:
        with prism.headless(window, timeout=10) as app:
            _palette_by_keys(app, window)
            app.type_text("broken")
            app.wait_until(lambda: len(window.quick_results.to_list()) == 1, 5)
            app.press_keys(["Enter"])
            app.wait_until(
                lambda: window.status.value == "test.broken failed: no build directory",
                5,
            )
    finally:
        window.close()


def _fake_install(monkeypatch, failure=None, gate=None):
    """tools.install stand-in: the server appears in the tools folder, or the install fails. A
    gate, when given, holds the install until it is set. Returns the requirements installed."""
    calls = []

    def install(requirement, run=subprocess.run):
        calls.append(requirement)
        if gate is not None:
            gate.wait(10)
        if failure is not None:
            raise tools.InstallError(failure)
        server = tools.executable(requirement)
        server.parent.mkdir(parents=True, exist_ok=True)
        server.write_text(
            f"#!{sys.executable}\nimport sys\nsys.stdin.read()\n", encoding="utf-8"
        )
        server.chmod(0o755)

    monkeypatch.setattr(tools, "install", install)
    _without_on_path(monkeypatch, "ty")
    return calls


def _without_on_path(monkeypatch, program):
    """The folders of the PATH that have `program` are left out: one the user installed (~/.local/bin/ty) is not
    this test's."""
    kept = [folder for folder in os.environ.get("PATH", "").split(os.pathsep) if not shutil.which(program, path=folder)]
    monkeypatch.setenv("PATH", os.pathsep.join(kept))


def test_the_news_of_a_server_leaves_by_itself(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.app.NEWS_SECONDS", 0.6)
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.set_status("gopls not found")
            app.wait_until(lambda: window.server.value == "gopls not found", 5)
            window.core.set_status("Python: ty")
            app.wait_until(lambda: window.server.value == "Python: ty", 5)
            app.wait_until(lambda: window.server.value == "", 5)
    finally:
        window.close()


def test_picking_a_missing_server_installs_it_and_switches(tmp_path, monkeypatch):
    _fake_install(monkeypatch)
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        with prism.headless(window, timeout=10) as app:
            window._pick_server("python", "ty")
            app.wait_until(lambda: window.server.value == "Python: ty", 10)
    finally:
        window.close()


def test_a_failed_install_keeps_the_server_and_says_why(tmp_path, monkeypatch):
    _fake_install(monkeypatch, failure="ERROR: boom")
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        with prism.headless(window, timeout=40) as app:
            window._pick_server("python", "ty")
            app.wait_until(
                lambda: window.status.value == "Could not install ty: ERROR: boom", 30
            )
        chosen = server_choice.chosen(window.core.languages.get("python"))
        assert chosen.name == "basedpyright"
    finally:
        window.close()


def test_a_slow_install_does_not_hold_up_other_commands(tmp_path, monkeypatch):
    gate = threading.Event()
    _fake_install(monkeypatch, gate=gate)

    def register(commands):
        commands.command("test.quick")(lambda: "quick")

    window = _window_with_commands(tmp_path, register)
    try:
        with prism.headless(window, timeout=10) as app:
            window._pick_server("python", "ty")
            window._run_command("test.quick")
            app.wait_until(lambda: window.status.value == "test.quick: quick", 5)
    finally:
        gate.set()
        window.close()


def test_a_second_pick_of_an_installing_server_is_ignored(tmp_path, monkeypatch):
    gate = threading.Event()
    calls = _fake_install(monkeypatch, gate=gate)
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        with prism.headless(window, timeout=10) as app:
            window._pick_server("python", "ty")
            window._pick_server("python", "ty")
            assert window.status.value == "Already installing ty\u2026"
            gate.set()
            app.wait_until(lambda: window.server.value == "Python: ty", 10)
        assert calls == ["ty"]
    finally:
        gate.set()
        window.close()


def test_a_switch_keeps_its_own_status_when_the_command_finishes(tmp_path):
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        window.status.value = "Python: ty"
        finished = concurrent.futures.Future()
        finished.set_result(None)

        window._command_done("language.choose_server", finished)

        assert window.status.value == "Python: ty"
    finally:
        window.close()


def test_the_window_commands_have_json_schemas_without_warnings(tmp_path):
    with warnings.catch_warnings():
        warnings.simplefilter("error", pydantic.json_schema.PydanticJsonSchemaWarning)
        window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        assert "window.save" in {info.name for info in window.core.commands.list()}
    finally:
        window.close()


def test_the_window_save_command_saves_from_any_thread(tmp_path):
    window = _window_with_commands(tmp_path, lambda commands: None)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 2\n")
            app.wait_until(lambda: window.current_text == "x = 2\n", 5)
            window.core.commands.run("window.save")
            app.wait_until(
                lambda: (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 2\n", 5
            )
    finally:
        window.close()


def _console_run(app, window, code):
    # The console is a tab behind Problems: these drive its handlers, as Enter would.
    _ask_on_logic_thread(app, window, lambda: window._consoles.submit(code))


def test_the_console_runs_a_line_and_shows_its_value_and_output(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=30) as app:
            _console_run(app, window, "print('hi'); 6 * 7")
            app.wait_until(lambda: window.console_lines.text.endswith("\n42"), 20)
            assert window.console_lines.text.splitlines()[-3:] == [
                ">>> print('hi'); 6 * 7",
                "hi",
                "42",
            ]
            assert window.console_input.value == ""
            _console_run(app, window, "len(core.workspace.files())")
            app.wait_until(lambda: window.console_lines.text.endswith("\n1"), 20)
    finally:
        window.close()


def test_the_console_shows_an_error_and_up_recalls_the_line(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=30) as app:
            _ask_on_logic_thread(app, window, window._consoles.show_scripting)
            app.type_text("1 / 0")
            app.press_keys("Enter")
            app.wait_until(
                lambda: "ZeroDivisionError" in window.console_lines.text,
                20,
            )
            app.press_keys("Up")
            assert window.console_input.value == "1 / 0"
            app.press_keys("Down")
            assert window.console_input.value == ""
    finally:
        window.close()


def test_the_palette_searches_the_files_unsaved_edits_too(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_text("x = 1\nunsaved_name = 2\n")
            app.wait_until(lambda: "unsaved_name" in window.current_text, 5)
            window._post(lambda: window._quick.show("%unsaved"))
            app.wait_until(
                lambda: window.quick_results.to_list() == ["a.py:2  unsaved_name = 2"],
                5,
            )
    finally:
        window.close()


def _centre(layout):
    return layout["panels"]  # the tool panels are folded away


def test_each_open_file_is_a_dock_panel_in_the_start_panels_place(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        assert _centre(window.layout.value) == ["start"]
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            window.open_file("b.py")
            app.wait_until(lambda: _centre(window.layout.value) == ["a.py", "b.py"], 5)
            window.open_files.erase(1)
            window.open_files.erase(0)
            app.wait_until(lambda: _centre(window.layout.value) == ["start"], 5)
            app.wait_until(lambda: window.current_path is None, 5)
    finally:
        window.close()


def test_the_files_a_saved_layout_shows_open_again(tmp_path):
    import json

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    first = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(first, timeout=10) as app:
            first.open_file("a.py")
            first.open_file("b.py")
            app.wait_until(lambda: _centre(first.layout.value) == ["a.py", "b.py"], 5)
    finally:
        first.close()
    saved = json.loads(
        (tmp_path / ".candide" / "layout.kept").read_text(encoding="utf-8")
    )
    assert _centre(saved["layout"]) == ["a.py", "b.py"]

    (tmp_path / "b.py").unlink()  # gone since: it just leaves the layout
    again = build_window(open_workspace(tmp_path))
    try:
        assert again.open_files.to_list() == ["a.py"]
        assert again.current_path == "a.py"
        with prism.headless(again, timeout=10) as app:
            app.wait_until(lambda: _centre(again.layout.value) == ["a.py"], 5)
    finally:
        again.close()


def _fake_build(window, lines, summary="failed in 1.0 s"):
    core = window.core

    def build():
        run = core.output.start("meson compile -C builddir")
        core.output.write(run, lines)
        core.output.finish(run, summary)
        return "built"

    core.commands.command("meson.build")(build)


def test_the_build_menu_builds_and_the_panel_shows_it(tmp_path):
    from candide.plugins.build_model import BuildModel

    (tmp_path / "hello.c").write_text("int x;\n")
    core = open_workspace(tmp_path)
    core.commands.command("meson.outdated")(lambda: [])
    core.commands.command("meson.model")(lambda: BuildModel(tmp_path / "b"))
    window = build_window(core)
    _fake_build(window, ["[1/1] Compiling", "../hello.c:1:3: error: x"])
    try:
        with prism.headless(window, timeout=10) as app:
            app.press_keys(["Ctrl+B"])
            app.wait_until(lambda: window.build_lines.text.endswith("failed in 1.0 s"), 5)
            assert window.build_lines.text.splitlines()[0] == "$ meson compile -C builddir"
            assert window.layout.auto_open == "build"  # unfolded over the files
            app.wait_until(lambda: "built" in window.status.value, 5)
    finally:
        window.close()


def _bar(window):
    from candide.ui import menus

    return [menu for menu in menus.BAR if getattr(window, f"{menu}_there").value]


def _items(window, menu):
    """What the menu shows, and what can be chosen in it."""
    return {item["text"]: item["enabled"] for item in menu_items(window, menu)}


def test_a_python_project_has_no_build_menu(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "test_a.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            assert _bar(window) == ["file_menu", "edit_menu", "view_menu", "go_menu", "run_menu", "debug_menu"]
            assert _items(window, "run_menu")["Run File"] is False
            app.wait_until(lambda: {"Run File", "My Commands\u2026"} <= {*window.run_menu.items}, 5)
            assert "Meson" not in _items(window, "view_menu") and "Output" in _items(window, "view_menu")
            window.open_file("a.py")
            app.wait_until(lambda: _items(window, "run_menu")["Run File"], 5)
            window._menu_bar._view_chosen("Problems")
            app.wait_until(lambda: window.layout.auto_open == "problems", 5)
    finally:
        window.close()


def test_a_first_c_file_brings_switch_header_source(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=20) as app:
            assert "Switch Header/Source" not in _items(window, "go_menu")
            (tmp_path / "a.c").write_text("int x;\n")
            app.wait_until(lambda: "Switch Header/Source" in _items(window, "go_menu"), 15)
    finally:
        window.close()


def test_every_panel_is_in_the_view_menu(tmp_path):
    from candide.ui import menus

    window = _window_with_files(tmp_path, ["a.py", "test_a.py", "meson.build"])
    try:
        shown = {item.text for item in menus.flat(menus.VIEW_MENU)}
        assert {title for _name, title, _build in window.core.panels.entries()} <= shown
    finally:
        window.close()


def test_wipe_and_rebuild_in_the_build_menu_runs_the_wipe_rebuild(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    ran = []
    window.core.commands.command("meson.wipe_rebuild")(lambda: ran.append("wipe") or "rebuilt")
    try:
        with prism.headless(window, timeout=10) as app:
            window._build_chosen("Wipe and Rebuild")
            app.wait_until(lambda: ran == ["wipe"], 5)
    finally:
        window.close()


def test_run_test_lists_the_tests_and_runs_the_chosen_one(tmp_path):
    from candide.plugins.build_model import BuildModel, Test

    window = _window_with_files(tmp_path, ["hello.c"])
    ran = []
    commands = window.core.commands
    commands.command("meson.outdated")(lambda: [])
    commands.command("meson.model")(
        lambda: BuildModel(
            tmp_path / "builddir", tests=(Test("alpha", ()), Test("beta", ()))
        )
    )

    def test_one(name: str) -> str:
        ran.append(name)
        return "ok"

    commands.command("meson.test_one")(test_one)
    try:
        with prism.headless(window, timeout=10) as app:
            window._build_chosen("Run Test…")
            app.wait_until(
                lambda: window.quick_results.to_list() == ["alpha", "beta"], 5
            )
            window.quick_query.value = "bet"
            app.wait_until(lambda: window.quick_results.to_list() == ["beta"], 5)
            window._quick.accept()
            app.wait_until(lambda: ran == ["beta"], 5)
            window._quick.show()  # Go to File again: files, not tests
            app.wait_until(lambda: window.quick_results.to_list() == ["hello.c"], 5)
    finally:
        window.close()


def test_new_build_folder_sets_it_up_with_the_chosen_machine_file(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    calls = []

    def setup(
        name: str,
        buildtype: str = "debug",
        native_files: list[str] | None = None,
        cross_files: list[str] | None = None,
        options: list[str] | None = None,
    ) -> str:
        calls.append((name, buildtype, native_files, cross_files, options))
        return "set up"

    window.core.commands.command("meson.setup")(setup)
    try:
        with prism.headless(window, timeout=10) as app:
            window._build_chosen("New Build Folder…")
            app.wait_until(lambda: window.setup_popup.open, 5)
            assert window.setup_name.value == "build-debug"
            window.setup_name.value = "build-arm"
            window.setup_buildtype.value = "release"
            window.setup_native.replace_all(["/m/gcc.ini"])
            window.setup_options.value = "b_lto=true  werror=true"
            window.setup_go.value += 1  # a click
            app.wait_until(lambda: calls, 5)
            app.wait_until(lambda: not window.setup_popup.open, 5)
    finally:
        window.close()
    assert calls == [
        ("build-arm", "release", ["/m/gcc.ini"], [], ["b_lto=true", "werror=true"])
    ]


def test_new_from_template_writes_a_machine_file_and_adds_it(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])

    def machine_template(name: str) -> str:
        (tmp_path / ".candide").mkdir(exist_ok=True)
        (tmp_path / f".candide/{name}.ini").write_text("[binaries]\n", encoding="utf-8")
        return f".candide/{name}.ini"

    window.core.commands.command("meson.machine_template")(machine_template)
    window.core.commands.command("meson.setup")(lambda name: name)
    try:
        with prism.headless(window, timeout=10) as app:
            window._build_chosen("New Build Folder…")
            app.wait_until(lambda: window.setup_popup.open, 5)
            window.setup_template.value += 1
            app.wait_until(
                lambda: window.setup_native.to_list() == [".candide/build-debug.ini"], 5
            )
            app.wait_until(lambda: window.current_path == ".candide/build-debug.ini", 5)
            _said, out = window._meson.form._row(window.setup_native, ".candide/build-debug.ini")
            out.value += 1
            app.wait_until(lambda: window.setup_native.to_list() == [] and not window.setup_has_native.value, 5)
    finally:
        window.close()


def _blocking_build(window):
    """A meson.build that runs until meson.cancel; counts how many are running at once."""
    import threading

    state = {"running": 0, "most": 0, "stop": threading.Event()}

    def build() -> str:
        state["running"] += 1
        state["most"] = max(state["most"], state["running"])
        state["stop"].wait(10)
        state["running"] -= 1
        return "cancelled"

    window.core.commands.command("meson.build")(build)
    window.core.commands.command("meson.cancel")(lambda: state["stop"].set())
    return state


def test_a_second_build_does_not_wait_behind_the_first(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    state = _blocking_build(window)
    try:
        with prism.headless(window, timeout=15) as app:
            window._build_chosen("Build")
            window._build_chosen("Build")
            app.wait_until(lambda: state["most"] == 2, 5)
            window._build_chosen("Cancel")
            app.wait_until(lambda: state["running"] == 0, 5)
    finally:
        window.close()


def test_the_status_says_how_far_a_build_is(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    state = _blocking_build(window)
    try:
        with prism.headless(window, timeout=15) as app:
            output = window.core.output
            window._build_chosen("Build")
            app.wait_until(lambda: state["running"] == 1, 5)
            run = output.start("ninja")
            output.write(run, ["[3/40] Compiling C object hello.o"])
            app.wait_until(lambda: window.pb_there.value and window.pb_text.value == "3 of 40", 5)
            window._post(lambda: setattr(window.status, "value", "Saved"))
            output.write(run, ["[4/40] Compiling C object other.o"])
            app.wait_until(lambda: window.pb_text.value == "4 of 40", 5)  # beside what was said since
            assert window.status.value == "Saved"
            window._build_chosen("Cancel")
            app.wait_until(lambda: state["running"] == 0, 5)
    finally:
        window.close()


def test_closing_the_window_cancels_a_running_build(tmp_path):
    import time

    window = _window_with_files(tmp_path, ["hello.c"])
    state = _blocking_build(window)
    with prism.headless(window, timeout=15) as app:
        window._build_chosen("Build")
        app.wait_until(lambda: state["running"] == 1, 5)
    start = time.monotonic()
    window.close()
    assert time.monotonic() - start < 5
    assert state["stop"].is_set()


def test_closing_the_window_ends_a_program_that_never_exits(tmp_path):
    import time

    window = _window_with_files(tmp_path, ["forever.py"])
    pidfile = tmp_path / "pid"
    (tmp_path / "forever.py").write_text(
        f"import os, time\nopen({str(pidfile)!r}, 'w').write(str(os.getpid()))\n"
        "while True:\n    time.sleep(1)\n",
        encoding="utf-8",
    )
    window._activated(window.tree_source.id_of("forever.py"))
    with prism.headless(window, timeout=15) as app:
        window._run_chosen("Run File")
        app.wait_until(lambda: pidfile.exists() and pidfile.read_text(), 10)
    pid = int(pidfile.read_text())
    start = time.monotonic()
    window.close()
    assert time.monotonic() - start < 5
    time.sleep(0.3)
    assert not process_alive(pid)


def test_the_build_panel_offers_to_set_up_a_folder_until_there_is_one(tmp_path):
    from candide.plugins.build_model import BuildModel

    window = _window_with_files(tmp_path, ["hello.c"])
    models = [None]
    window.core.commands.command("meson.outdated")(lambda: [])
    window.core.commands.command("meson.model")(lambda: models[-1])
    try:
        with prism.headless(window, timeout=10) as app:
            window._post(window._meson.refresh)
            app.wait_until(lambda: window.meson_missing.value, 5)
            window.meson_setup.value += 1  # a click
            app.wait_until(lambda: window.setup_popup.open, 5)
            models.append(BuildModel(tmp_path / "builddir"))
            window._post(window._meson.refresh)
            app.wait_until(lambda: not window.meson_missing.value, 5)
    finally:
        window.close()


def test_the_meson_panel_shows_the_folder_and_acts_on_it(tmp_path):
    from candide.plugins.build_model import BuildModel, Option, Target

    window = _window_with_files(tmp_path, ["hello.c"])
    calls = []
    commands = window.core.commands
    commands.command("meson.outdated")(lambda: [])
    commands.command("meson.model")(
        lambda: BuildModel(
            tmp_path / "builddir",
            targets=(Target("app", "executable", "app@exe", ("app",)),),
            native_files=("/x/gcc.ini",),
            options=(Option("b_lto", "base", "boolean", False, description="Optimize at link time"),),
        )
    )
    commands.command("meson.configure_all")(lambda values: calls.append(("configure", values)))
    commands.command("meson.build_target")(
        lambda target: calls.append(("build", target))
    )
    try:
        with prism.headless(window, timeout=10) as app:
            window._post(window._meson.refresh)
            app.wait_until(
                lambda: window.meson_folder.value == "native: gcc.ini", 5
            )
            assert [row.label for row in window.meson_targets.rows()] == ["app"]
            options = window.meson_options_source
            assert options.cell_text(0, 0) == "b_lto"
            window.meson_options.selection = [0]
            app.wait_until(lambda: window.meson_option_show.value, 5)
            assert window.meson_option.value == "b_lto: Optimize at link time"

            window._post(lambda: options.set_cell(0, 1, "true"))  # the checkbox, clicked
            app.wait_until(lambda: window.meson_has_changes.value, 5)
            assert window.meson_changes.value == "1 option to change" and calls == []
            window.meson_undo.value += 1
            app.wait_until(lambda: not window.meson_has_changes.value, 5)
            window._post(lambda: options.set_cell(0, 1, "true"))
            app.wait_until(lambda: window.meson_has_changes.value, 5)
            window.meson_apply.value += 1
            app.wait_until(lambda: calls == [("configure", {"b_lto": "true"})], 5)
            window._post(lambda: window.meson_targets_source.activate(window.meson_targets_source.root_at(0)))
            app.wait_until(lambda: ("build", "app") in calls, 5)
    finally:
        window.close()


def _span(path, line, start, end):
    from candide.core.location import Location, Position, Range

    return Location(path, Range(Position(line, start), Position(line, end)))


_TWO_FILES = {"a.py": "def f(): pass\nf()\n", "b.py": "y = 2\né = 3\n"}


def test_f12_on_the_definition_goes_to_the_declaration(tmp_path, monkeypatch):
    server = _FakeServer(
        definition=[_span("a.py", 0, 0, 13)], declaration=[_span("b.py", 1, 2, 3)]
    )
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")  # the caret starts at (0, 0), in the definition
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["F12"])
            app.wait_until(lambda: window.current_path == "b.py", 5)
            app.wait_until(lambda: window._documents["b.py"].caret == (1, 3), 5)
    finally:
        window.close()


def test_ctrl_click_follows_the_symbol_like_f12(tmp_path, monkeypatch):
    server = _FakeServer(definition=[_span("b.py", 1, 2, 3)])
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(lambda: window._going.followed("a.py", (1, 0)))
            app.wait_until(lambda: window.current_path == "b.py", 5)
    finally:
        window.close()


def test_back_and_forward_retrace_the_jumps(tmp_path, monkeypatch):
    server = _FakeServer(definition=[_span("b.py", 1, 2, 3)])
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(1, 1)
            app.wait_until(lambda: window._documents["a.py"].caret == (1, 1), 5)
            app.press_keys(["F12"])
            app.wait_until(lambda: window.current_path == "b.py", 5)
            app.press_keys([default_keys()["window.back"]])
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.wait_until(lambda: window._documents["a.py"].caret == (1, 1), 5)
            app.press_keys([default_keys()["window.forward"]])
            app.wait_until(lambda: window.current_path == "b.py", 5)
    finally:
        window.close()


def test_find_references_lists_them_and_a_row_opens_its_place(tmp_path, monkeypatch):
    server = _FakeServer(references=[_span("a.py", 0, 4, 5), _span("b.py", 1, 2, 3)])
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(lambda: window._documents["a.py"].set_caret(0, 4))
            app.wait_until(lambda: window._documents["a.py"].caret == (0, 4), 5)
            app.press_keys(["Shift+F12"])
            app.wait_until(lambda: window.quick_open.open, 5)
            app.wait_until(lambda: len(window.quick_results.to_list()) == 3, 5)
            assert window.quick_results.to_list()[1].startswith("b.py:2")
            assert window.quick_hint.value == window.status.value == "2 uses of f"
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: window.current_path == "b.py", 5)
            app.wait_until(lambda: window._documents["b.py"].caret == (1, 3), 5)
    finally:
        window.close()


def test_uses_found_after_the_user_went_on_wait_in_the_search_panel(tmp_path, monkeypatch):
    """A server may take many seconds: a list that opens then takes the keys from what is typed."""
    server = _FakeServer(references=[_span("a.py", 0, 4, 5), _span("b.py", 1, 2, 3)])
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    answer = concurrent.futures.Future()
    server.references_async = lambda _place: answer
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(lambda: window._documents["a.py"].set_caret(0, 4))
            app.wait_until(lambda: window._documents["a.py"].caret == (0, 4), 5)
            app.press_keys(["Shift+F12"])
            app.wait_until(lambda: window.status.value.startswith("Looking for the uses of"), 5)
            window._post(lambda: window._documents["a.py"].set_caret(1, 0))
            app.wait_until(lambda: window._documents["a.py"].caret == (1, 0), 5)
            answer.set_result(server._references)
            app.wait_until(lambda: window.se_summary.value == "2 uses of f", 5)
            assert not window.quick_open.open and window.status.value == "2 uses of f: in the Search panel"
            assert [hit.path for hit in window.se_source.hits()] == ["a.py", "b.py"]
    finally:
        window.close()


def test_switch_header_source_opens_the_other_file(tmp_path, monkeypatch):
    server = _FakeServer(header="b.py")
    window = _window_with_server(tmp_path, monkeypatch, server, {**_TWO_FILES, "c.h": ""})
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["Alt+O"])
            app.wait_until(lambda: window.current_path == "b.py", 5)
    finally:
        window.close()


def _symbol(name, kind, path, line, container=""):
    from candide.core.code_model import Symbol

    return Symbol(name, kind, _span(path, line, 0, 1), container)


_SYMBOLS = [
    _symbol("f", "function", "a.py", 0),
    _symbol("run", "method", "a.py", 1, "f"),
    _symbol("runner", "variable", "b.py", 1),
]


def test_go_to_symbol_in_file_lists_this_files_symbols_and_jumps(tmp_path, monkeypatch):
    server = _FakeServer(symbols=_SYMBOLS)
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["Ctrl+Shift+O"])
            app.wait_until(lambda: window.quick_open.open, 5)
            app.wait_until(
                lambda: (
                    window.quick_results.to_list()
                    == ["f  function", "run  method in f"]
                ),
                5,
            )
            window._post(lambda: setattr(window.quick_query, "value", "@ru"))
            app.wait_until(
                lambda: window.quick_results.to_list() == ["run  method in f"], 5
            )
            window._post(lambda: window._quick.open_row(0))
            app.wait_until(lambda: window._documents["a.py"].caret == (1, 0), 5)
    finally:
        window.close()


def test_go_to_symbol_in_project_asks_the_server_and_opens_the_place(
    tmp_path, monkeypatch
):
    server = _FakeServer(symbols=_SYMBOLS)
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            app.press_keys(["Ctrl+Alt+O"])
            app.wait_until(lambda: window.quick_open.open, 5)
            window._post(lambda: setattr(window.quick_query, "value", "#runn"))
            app.wait_until(
                lambda: window.quick_results.to_list() == ["runner  variable  b.py:2"],
                5,
            )
            assert server.symbol_queries[-1] == "runn"
            window._post(lambda: window._quick.open_row(0))
            app.wait_until(lambda: window.current_path == "b.py", 5)
            app.wait_until(lambda: window._documents["b.py"].caret == (1, 0), 5)
    finally:
        window.close()


def _edit(path, line, start, end):
    from candide.core.code_model import TextEdit

    return TextEdit(path, _span(path, line, start, end).range, "")


def test_f2_renames_in_the_open_file_and_on_disk(tmp_path, monkeypatch):
    server = _FakeServer(
        renames=[_edit("a.py", 0, 4, 5), _edit("a.py", 1, 0, 1), _edit("b.py", 0, 0, 1)]
    )
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(0, 4)
            app.wait_until(lambda: window._documents["a.py"].caret == (0, 4), 5)
            app.press_keys(["F2"])
            app.wait_until(lambda: window.rename_popup.open, 5)
            assert window.rename_name.value == "f"
            window._post(lambda: window._renaming.rename("g"))
            app.wait_until(
                lambda: window._documents["a.py"].text == "def g(): pass\ng()\n", 5
            )
            app.wait_until(
                lambda: (tmp_path / "b.py").read_text() == "g = 2\né = 3\n", 5
            )
            assert not window.rename_popup.open
            assert window.status.value == "Renamed 3 places in 2 files"
            assert server.renamed_to == ["g"]
    finally:
        window.close()


def test_a_rename_reaches_a_file_only_a_plugin_holds(tmp_path, monkeypatch):
    """The symbol graph reads files that have no tab: the rename is written to disk."""
    from candide.core.code_model import TextEdit

    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10):
            window.core.documents.open("a.py", lease=True)
            assert "a.py" not in window._documents
            window._changing.apply_edits("a.py", [TextEdit("a.py", _span("a.py", 0, 4, 5).range, "g")])
            assert (tmp_path / "a.py").read_text().startswith("def g()")
    finally:
        window.close()


def test_mixed_edits_to_an_open_file_undo_as_one_step(tmp_path, monkeypatch):
    from candide.core.code_model import TextEdit

    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(1, 2)
            app.wait_until(lambda: window._documents["a.py"].caret == (1, 2), 5)
            edits = [
                TextEdit("a.py", _span("a.py", 0, 0, 3).range, "async def"),
                TextEdit("a.py", _span("a.py", 0, 9, 13).range, "return 1"),
            ]
            window._post(lambda: window._changing.apply_edits("a.py", edits))
            app.wait_until(
                lambda: (
                    window._documents["a.py"].text == "async def f(): return 1\nf()\n"
                ),
                5,
            )
            assert window._documents[
                "a.py"
            ].undo()  # one undo step takes the whole edit back
            assert window._documents["a.py"].text == _TWO_FILES["a.py"]
    finally:
        window.close()


def test_a_refused_rename_says_why_and_changes_nothing(tmp_path, monkeypatch):
    server = _FakeServer(
        renames=[_edit("a.py", 0, 4, 5)], rename_error="cannot rename a builtin"
    )
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(0, 4)
            app.wait_until(lambda: window._documents["a.py"].caret == (0, 4), 5)
            app.press_keys(["F2"])
            app.wait_until(lambda: window.rename_popup.open, 5)
            window._post(lambda: window._renaming.rename("g"))
            app.wait_until(lambda: "cannot rename a builtin" in window.status.value, 5)
            assert window._documents["a.py"].text == "def f(): pass\nf()\n"
    finally:
        window.close()


@pytest.mark.skipif(not prism.has_markdown, reason="PRISM built without Markdown")
def test_a_link_of_the_preview_goes_to_a_heading_or_a_file(tmp_path):
    (tmp_path / "README.md").write_text("# Title\n\n[use](#usage) [more](doc.md)\n\n## Usage\n", encoding="utf-8")
    (tmp_path / "doc.md").write_text("# Doc\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window.open_file("README.md")
            app.wait_until(lambda: window.current_path == "README.md", 5)
            window._post(lambda: window._follow_in_page("README.md", "#usage"))
            app.wait_until(lambda: window._documents["README.md"].caret == (4, 0), 5)
            window._post(lambda: window._follow_in_page("README.md", "#nothing"))
            app.wait_until(lambda: window.status.value == "no nothing in README.md", 5)
            window._post(lambda: window._follow_in_page("README.md", "doc.md#doc"))
            app.wait_until(lambda: window.current_path == "doc.md", 5)
    finally:
        window.close()


@pytest.mark.skipif(not prism.has_markdown, reason="PRISM built without Markdown")
def test_a_markdown_file_shows_rendered_beside_its_editor_and_follows_edits(tmp_path):
    (tmp_path / "README.md").write_text("# Title\n\nSome *text*\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("README.md")
            app.wait_until(lambda: window.current_path == "README.md", 5)
            assert window.rendered("README.md").text.startswith("Title")
            assert "#" not in window.rendered("README.md").text
            window._documents["README.md"].set_text("# Other\n")
            app.wait_until(
                lambda: window.rendered("README.md").text.startswith("Other"), 5
            )
        assert (
            prism._texts(window).count("Preview") == 1
        )  # the button in the editor's corner
        assert "Other" in prism._texts(window)  # the heading rendered beside "# Other"
    finally:
        window.close()


def test_there_is_no_separate_preview_panel_and_code_has_no_preview_button(tmp_path):
    (tmp_path / "README.md").write_text("# Title\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        assert "preview" not in {
            name for name, _title, _build in window.core.panels.entries()
        }
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
        assert "Preview" not in prism._texts(window)
    finally:
        window.close()


def _format_edits():
    from candide.core.code_model import TextEdit

    # "def f(): pass" becomes "def f():\n    pass", and two blank lines before "f()"
    return [
        TextEdit("a.py", _span("a.py", 0, 8, 9).range, "\n    "),
        TextEdit("a.py", _span("a.py", 1, 0, 0).range, "\n\n"),
    ]


def test_shift_alt_f_formats_the_open_file_as_one_undo_step(tmp_path, monkeypatch):
    server = _FakeServer(formats=_format_edits())
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["Shift+Alt+F"])
            app.wait_until(
                lambda: (
                    window._documents["a.py"].text == "def f():\n    pass\n\n\nf()\n"
                ),
                5,
            )
            assert server.format_asks == [("a.py", 4, True)]
            assert window.status.value == "Formatted"
            assert window._documents["a.py"].undo()
            assert window._documents["a.py"].text == _TWO_FILES["a.py"]
    finally:
        window.close()


def test_only_the_selected_lines_are_formatted(tmp_path, monkeypatch):
    server = _FakeServer(formats=_format_edits()[:1])
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(0, 2)
            window._documents["a.py"].set_caret(1, 0, extend=True)  # the second line has nothing of it
            window._post(lambda: window._editor_menu_choice("Format Selection"))
            app.wait_until(lambda: window._documents["a.py"].text == "def f():\n    pass\nf()\n", 5)
            assert server.format_asks == [("a.py", (1, 1))]
    finally:
        window.close()


def test_a_file_edited_while_the_server_formats_is_left_alone(tmp_path, monkeypatch):
    import threading

    gate = threading.Event()
    server = _FakeServer(formats=_format_edits(), format_gate=gate)
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(lambda: window._edit_chosen("Format Document"))
            app.wait_until(lambda: server.format_asks, 5)
            window._documents["a.py"].replace((1, 0), (1, 0), "# ")
            gate.set()
            app.wait_until(lambda: "changed" in window.status.value, 5)
            assert window._documents["a.py"].text == "def f(): pass\n# f()\n"
    finally:
        window.close()


def test_a_file_no_server_formats_says_so(tmp_path, monkeypatch):
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(lambda: window._edit_chosen("Format Document"))
            app.wait_until(
                lambda: window.status.value.startswith("Nothing to format"), 5
            )
            assert window._documents["a.py"].text == _TWO_FILES["a.py"]
    finally:
        window.close()


def test_the_edit_menu_replace_opens_the_replace_row_in_the_current_editor(
    tmp_path, monkeypatch
):
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            document.set_caret(0, 0, False)
            document.set_caret(0, 3, True)
            app.wait_until(lambda: document.selection == ((0, 0), (0, 3)), 5)
            window._edit_chosen("Replace")
            prism._inject_input(["Tab"], "XYZ")
            prism._inject_input(["Ctrl+Alt+Enter"], "")
            app.wait_until(lambda: document.text.startswith("XYZ f(): pass"), 5)
    finally:
        window.close()


def test_the_edit_menu_find_next_steps_the_current_editor(tmp_path, monkeypatch):
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            window._edit_chosen("Find")
            document.open_find("f()")
            app.wait_until(lambda: document.selection == ((0, 4), (0, 7)), 5)
            window._edit_chosen("Find Next")
            app.wait_until(lambda: document.selection == ((1, 0), (1, 3)), 5)
            window._edit_chosen("Find Previous")
            app.wait_until(lambda: document.selection == ((0, 4), (0, 7)), 5)
    finally:
        window.close()


def test_the_edit_menu_folds_the_code_around_the_caret(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    (tmp_path / "a.py").write_text("def f():\n    if x:\n        y\n\ndef g():\n    z\n")
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]

            def closed(label, heads):
                window._post(lambda: window._edit_chosen(label))
                app.wait_until(lambda: [head for head, _count, closed in document.sections if closed] == heads, 5)

            app.wait_until(lambda: len(document.sections) == 3, 5)
            document.set_caret(2, 0)
            app.wait_until(lambda: document.caret == (2, 0), 5)
            closed("Fold", [1])
            closed("Fold", [0, 1])
            closed("Unfold", [1])
            closed("Fold All", [0, 1, 4])
            closed("Unfold All", [])
            assert window.current_text == (tmp_path / "a.py").read_text()
    finally:
        window.close()


def test_what_is_typed_goes_to_every_match_selected_from_the_keyboard(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    (tmp_path / "a.py").write_text("total = 1\nsubtotal = total\n")
    try:
        with prism.headless(window, timeout=20) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            app.press_keys(["Ctrl+D"])
            app.wait_until(lambda: document.selections == [((0, 0), (0, 5))], 5)
            app.press_keys(["Ctrl+D"])
            app.wait_until(lambda: window.caret_place.value == "Ln 2, Col 17 (2 carets)", 5)
            app.type_text("n")
            app.wait_until(lambda: document.text == "n = 1\nsubtotal = n\n", 5)
            app.press_keys(["Escape"])
            app.wait_until(lambda: window.caret_place.value == "Ln 2, Col 13", 5)
            app.press_keys(["Ctrl+Alt+Up"])
            app.wait_until(lambda: window.caret_place.value == "Ln 1, Col 6 (2 carets)", 5)
    finally:
        window.close()


def test_the_edit_menu_edits_lines_with_the_files_own_indentation(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "new.py"])
    (tmp_path / "a.py").write_text("def f():\n  if x:\n    y\n")
    (tmp_path / "new.py").write_text("")
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            document.set_caret(2, 0)
            app.wait_until(lambda: document.caret == (2, 0), 5)

            def edited(label, text):
                window._post(lambda: window._edit_chosen(label))
                app.wait_until(lambda: document.text == text, 5)

            edited("Toggle Comment", "def f():\n  if x:\n    # y\n")
            edited("Toggle Comment", "def f():\n  if x:\n    y\n")
            edited("Move Line Up", "def f():\n    y\n  if x:\n")
            edited("Duplicate Line", "def f():\n    y\n    y\n  if x:\n")
            edited("Delete Line", "def f():\n    y\n  if x:\n")
            document.edit_lines("indent")
            app.wait_until(lambda: document.text == "def f():\n    y\n    if x:\n", 5)
            window._post(lambda: document.set_selections([((0, 0), (3, 0))]))
            app.wait_until(lambda: window.caret_place.value == "Ln 4, Col 1 (3 lines, 25 characters)", 5)
            edited("Sort Lines", "    if x:\n    y\ndef f():\n")
            assert document.selection == ((0, 0), (2, 8))
            edited("Upper Case", "    IF X:\n    Y\nDEF F():\n")
            edited("Undo", "    if x:\n    y\ndef f():\n")
            edited("Join Lines", "    if x: y def f():\n")
            window.open_file("new.py")
            app.wait_until(lambda: window.current_path == "new.py", 5)
            assert window._indents["new.py"].width == 4
            window.core.settings.set("tab_size", 3)
            app.wait_until(lambda: window._indents["new.py"].width == 3, 5)
            assert window._indents["a.py"].width == 4  # as its text is now
    finally:
        window.close()


def test_a_file_the_user_opens_takes_the_keyboard(tmp_path):
    window = _window_with_files(tmp_path, ["a.py", "b.py", "c.py"])
    try:
        with prism.headless(window, timeout=20) as app:

            def typed(path, letter):
                app.wait_until(lambda: window.current_path == path, 5)
                app.type_text(letter)
                app.wait_until(lambda: letter in window._documents[path].text, 5)

            for path, letter in (("a.py", "A"), ("b.py", "B"), ("a.py", "C")):  # a tab again, the last time
                app.press_keys(["Ctrl+P"])
                app.wait_until(lambda: window.quick_open.open, 5)
                app.type_text(path)
                app.wait_until(lambda path=path: path in "".join(window.quick_results.to_list()[:1]), 5)
                app.press_keys(["Enter"])
                typed(path, letter)
            window._post(lambda: window._go_to_line("b.py", 0))
            typed("b.py", "D")
            window._post(lambda: window._go_to_line("c.py", 0, focus=False))  # as an agent does
            app.wait_until(lambda: window.current_path == "c.py", 5)
            app.type_text("E")
            assert "E" not in window._documents["c.py"].text
    finally:
        window.close()


def test_the_edit_menu_find_items_do_nothing_without_a_file(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=10):
            for label in ("Find", "Replace", "Find Next", "Find Previous", "Fold", "Unfold All"):
                window._edit_chosen(label)
            assert window.current_path is None
    finally:
        window.close()


def test_quick_open_lists_a_file_with_a_non_utf8_name(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        window.core.workspace.files = lambda: ["a.py", "caf\udce9.txt"]
        with prism.headless(window, timeout=10) as app:
            window._menu_chosen("Go to File…")
            window.quick_query.value = "caf"
            app.wait_until(lambda: window.quick_results.to_list() == ["caf\ufffd.txt"], 5)
    finally:
        window.close()


def test_the_edit_menu_undoes_and_redoes_the_current_file(tmp_path, monkeypatch):
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].replace((1, 0), (1, 0), "# ")
            window._post(lambda: window._edit_chosen("Undo"))
            app.wait_until(
                lambda: window._documents["a.py"].text == _TWO_FILES["a.py"], 5
            )
            window._post(lambda: window._edit_chosen("Redo"))
            app.wait_until(
                lambda: window._documents["a.py"].text == "def f(): pass\n# f()\n", 5
            )
    finally:
        window.close()


def _actions():
    from candide.core.code_model import CodeAction, TextEdit

    return [
        CodeAction(
            "Add a docstring",
            "refactor",
            False,
            [TextEdit("a.py", _span("a.py", 1, 0, 0).range, "# x\n")],
        ),
        CodeAction(
            "Rename f to g everywhere",
            "quickfix",
            True,
            [
                TextEdit("a.py", _span("a.py", 0, 4, 5).range, "g"),
                TextEdit("a.py", _span("a.py", 1, 0, 1).range, "g"),
            ],
        ),
    ]


def test_ctrl_dot_lists_the_quick_fixes_and_enter_applies_the_first(
    tmp_path, monkeypatch
):
    server = _FakeServer(actions=_actions())
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(0, 4)
            app.wait_until(lambda: window._documents["a.py"].caret == (0, 4), 5)
            app.press_keys(["Ctrl+."])
            app.wait_until(lambda: window.quick_open.open, 5)
            assert window.quick_results.to_list() == [
                "Add a docstring",
                "Rename f to g everywhere",
            ]
            assert server.action_asks[0].path == "a.py"
            app.press_keys(["Down", "Down", "Enter"])  # the first Down selects row 0
            app.wait_until(
                lambda: window._documents["a.py"].text == "def g(): pass\ng()\n", 5
            )
            assert window.status.value == "Rename f to g everywhere"
    finally:
        window.close()


def test_a_fix_the_server_does_itself_is_asked_for_the_selection_and_applied(tmp_path, monkeypatch):
    from candide.core.code_model import CodeAction, ServerCommand, TextEdit

    extract = ServerCommand("extract", (TextEdit("a.py", _span("a.py", 1, 0, 1).range, "h"),))
    actions = [CodeAction("Extract", "refactor", False, [], extract), CodeAction("Refused", "", False, [], ServerCommand("refuse"))]
    server = _FakeServer(actions=actions)
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._documents["a.py"].set_caret(0, 4)
            window._documents["a.py"].set_caret(0, 5, extend=True)
            app.wait_until(lambda: window._documents["a.py"].selection == ((0, 4), (0, 5)), 5)
            window._post(window._changing.quick_fix)
            app.wait_until(lambda: window.quick_results.to_list() == ["Extract", "Refused"], 5)
            asked = server.action_asks[0].range
            assert (asked.start.character, asked.end.character) == (4, 5)
            window._post(lambda: window._quick.open_row(0))
            app.wait_until(lambda: window._documents["a.py"].text == "def f(): pass\nh()\n", 5)
            window._post(window._changing.quick_fix)
            app.wait_until(lambda: window.quick_open.open, 5)
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: window.status.value == "Refused: not here", 5)
    finally:
        window.close()


def test_two_quick_fixes_of_one_title_are_told_apart(tmp_path, monkeypatch):
    first, second = _actions()
    server = _FakeServer(actions=[first, dataclasses.replace(second, title=first.title)])
    window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            app.press_keys(["Ctrl+."])
            app.wait_until(lambda: window.quick_open.open, 5)
            assert window.quick_results.to_list() == ["Add a docstring", "Add a docstring (2)"]
            app.press_keys(["Down", "Down", "Enter"])
            app.wait_until(lambda: window._documents["a.py"].text == "def g(): pass\ng()\n", 5)
    finally:
        window.close()


def test_no_quick_fix_at_the_caret_says_so(tmp_path, monkeypatch):
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(lambda: window._edit_chosen("Quick Fix\u2026"))
            app.wait_until(lambda: window.status.value == "No quick fix here", 5)
            assert not window.quick_open.open
    finally:
        window.close()


# --- the right-click menu on the Files tree ----------------------------------------------------


def _git_repository(root):
    """A repository with a.py committed, then changed on disk."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=root,
        check=True,
        capture_output=True,
        env=env,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=root,
        check=True,
        capture_output=True,
        env=env,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=root,
        check=True,
        capture_output=True,
        env=env,
    )
    (root / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "-A"], cwd=root, check=True, capture_output=True, env=env
    )
    subprocess.run(
        ["git", "commit", "-m", "first"],
        cwd=root,
        check=True,
        capture_output=True,
        env=env,
    )
    (root / "a.py").write_text("x = 1\ny = 3\n", encoding="utf-8")


def test_the_file_tree_menu_offers_its_items_by_the_selected_row(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = 0
            app.wait_until(lambda: window.files.selected == 0, 5)
            assert window._files.menu_items() == ["New file", "New folder", "Show in module map"]
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            assert window._files.menu_items() == [
                "New file",
                "New folder",
                "Rename",
                "Move to\u2026",
                "Delete",
                "-",
                "Copy path",
                "Copy relative path",
                "Compare with\u2026",
                "History of this file",
                "Attach to Agent Prompt",
            ]
            window.tree_source.set_letters({"a.py": "M"})
            assert window._files.menu_items() == [
                "New file",
                "New folder",
                "Rename",
                "Move to\u2026",
                "Delete",
                "-",
                "Copy path",
                "Copy relative path",
                "Compare with\u2026",
                "History of this file",
                "Attach to Agent Prompt",
                "-",
                "Open diff",
                "Stage",
            ]
    finally:
        window.close()


class _RecordingMap:
    """Records what the app asks the module map to show."""

    def __init__(self):
        self.folders = []
        self.map = types.SimpleNamespace(close=lambda: None, leave=lambda: None)

    def show(self, folder=""):
        self.folders.append(folder)

    def build(self, vb):
        pass


def test_the_editor_menu_module_map_opens_the_current_files_folder(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window._modules = _RecordingMap()
            window._go_chosen("Module map")
            assert window._modules.folders == [""]
            window.open_file("src/b.py")
            app.wait_until(lambda: window.current_path == "src/b.py", 5)
            window._go_chosen("Module map")
            assert window._modules.folders == ["", "src"]
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._go_chosen("Module map")
            assert window._modules.folders == ["", "src", ""]
    finally:
        window.close()


def test_the_editor_menu_module_map_opens_the_root_for_an_outside_file(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path.parent / "outside.py").write_text("z = 0\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window._modules = _RecordingMap()
            window.open_file("../outside.py")
            app.wait_until(lambda: window.current_path == "../outside.py", 5)
            window._go_chosen("Module map")
            assert window._modules.folders == [""]
    finally:
        window.close()


def test_new_file_creates_a_file_inside_the_selected_folder(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("src")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("src"), 5
            )
            window._files.menu_choice("New file")
            app.wait_until(lambda: window.file_name_popup.open, 5)
            window._files.name_submitted("c.py")
            app.wait_until(lambda: (tmp_path / "src" / "c.py").exists(), 5)
            app.wait_until(lambda: window.current_file.value == "src/c.py", 5)  # ready to be written
            app.wait_until(lambda: window.files.selected == window.tree_source.id_of("src/c.py"), 5)
    finally:
        window.close()
    assert (tmp_path / "src" / "c.py").read_text(encoding="utf-8") == ""


def test_new_file_at_the_root_creates_in_the_workspace_folder(tmp_path):
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = 0
            app.wait_until(lambda: window.files.selected == 0, 5)
            window._files.menu_choice("New file")
            window._files.name_submitted("a.py")
            app.wait_until(lambda: (tmp_path / "a.py").exists(), 5)
    finally:
        window.close()
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == ""


def test_new_folder_creates_a_folder_inside_the_selected_one(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("src")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("src"), 5
            )
            window._files.menu_choice("New folder")
            window._files.name_submitted("data")
            app.wait_until(lambda: (tmp_path / "src" / "data").is_dir(), 5)
            app.wait_until(lambda: window.tree_source.id_of("src/data") is not None, 5)
            app.wait_until(lambda: window.files.selected == window.tree_source.id_of("src/data"), 5)
            assert window._files.menu_items()[0] == "New file"  # a folder like any other
    finally:
        window.close()


def test_rename_renames_the_selected_file(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Rename")
            app.wait_until(lambda: window.file_name_popup.open, 5)
            assert window.file_name.value == "a.py"
            window._files.name_submitted("a2.py")
            app.wait_until(
                lambda: (
                    (tmp_path / "a2.py").exists() and not (tmp_path / "a.py").exists()
                ),
                5,
            )
    finally:
        window.close()
    assert (tmp_path / "a2.py").read_text(encoding="utf-8") == "x = 1\n"


def test_delete_asks_and_deletes_the_selected_file(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Delete")
            app.wait_until(lambda: window.delete_confirm.open, 5)
            assert window.delete_text.value == "Delete a.py? Its text files can come back: File, Deleted Files."
            window.delete_yes.value += 1
            app.wait_until(lambda: not (tmp_path / "a.py").exists(), 5)
    finally:
        window.close()


def test_delete_of_a_file_gone_meanwhile_says_so(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Delete")
            app.wait_until(lambda: window.delete_confirm.open, 5)
            (tmp_path / "a.py").unlink()
            window.delete_yes.value += 1
            app.wait_until(lambda: "Could not delete a.py" in window.status.value, 5)
    finally:
        window.close()


def test_delete_cancel_keeps_the_file(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Delete")
            app.wait_until(lambda: window.delete_confirm.open, 5)
            window.delete_no.value += 1
            app.wait_until(lambda: not window.delete_confirm.open, 5)
    finally:
        window.close()
    assert (tmp_path / "a.py").exists()


def test_delete_removes_a_folder_with_its_files(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("src")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("src"), 5
            )
            window._files.menu_choice("Delete")
            app.wait_until(
                lambda: (
                    window.delete_text.value == "Delete src? Its text files can come back: File, Deleted Files."
                ),
                5,
            )
            window.delete_yes.value += 1
            app.wait_until(lambda: not (tmp_path / "src").exists(), 5)
    finally:
        window.close()


def test_copy_path_copies_the_absolute_and_the_relative(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr(
        "candide.ui.files_window.copy_text", lambda text: copied.append(text) or True
    )
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Copy path")
            window._files.menu_choice("Copy relative path")
        assert copied == [str(tmp_path / "a.py"), "a.py"]
    finally:
        window.close()


def test_the_file_tree_menu_opens_the_diff_of_a_changed_file(tmp_path):
    _git_repository(tmp_path)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(
                lambda: (
                    window.tree_source.letter_of(window.tree_source.id_of("a.py"))
                    == "M"
                ),
                5,
            )
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Open diff")
            app.wait_until(lambda: "diff:a.py" in window.open_files.to_list(), 5)
    finally:
        window.close()


def test_the_file_tree_menu_stages_the_selected_file(tmp_path):
    _git_repository(tmp_path)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(
                lambda: (
                    window.tree_source.letter_of(window.tree_source.id_of("a.py"))
                    == "M"
                ),
                5,
            )
            window.files.selected = window.tree_source.id_of("a.py")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
            window._files.menu_choice("Stage")
            app.wait_until(
                lambda: (
                    "Staged (1)"
                    in [
                        window.git_rows_source.label(i)
                        for i in range(window.git_rows_source.root_count())
                    ]
                ),
                5,
            )
    finally:
        window.close()


# --- the right-click menus of the editor tabs, the editor and the output panels ---------------


def test_a_right_press_in_the_code_editor_opens_the_context_menu_around_it():
    seen = []

    class Probe(prism.Model):
        source = prism.document("x = 1\n")
        menu = prism.context_menu(["Format Document"])

        def view(self, vb):
            vb.vstack(lambda: (vb.code_editor(self.source), vb.context_menu(self.menu)))

    probe = Probe()
    probe.menu.on_open(lambda: seen.append(True))
    prism._click(probe, "x = 1", right=True)
    assert seen == [True]


def test_the_tab_menu_copies_the_path_of_the_tab_it_is_on(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr(
        "candide.app.copy_text", lambda text: copied.append(text) or True
    )
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        window._open("a.py")
        window._open("b.py")
        assert window._tab_menu("a.py") == [
            "Close saved",
            "Close all",
            "Reopen closed tab",
            "-",
            "Move to the other side",
            "-",
            "Copy path",
            "Copy relative path",
            "Show in Files",
        ]
        window._tab_menu_chosen("a.py", "Copy path")
        window._tab_menu_chosen("a.py", "Copy relative path")
        assert copied == [str(tmp_path / "a.py"), "a.py"]
    finally:
        window.close()


def test_the_tab_menu_close_saved_keeps_a_modified_file_open(tmp_path, monkeypatch):
    window = _window_with_server(tmp_path, monkeypatch, _FakeServer(), _TWO_FILES)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            window.open_file("b.py")
            app.wait_until(lambda: window.current_path == "b.py", 5)
            window._post(
                lambda: window._documents["b.py"].replace((1, 0), (1, 0), "# ")
            )
            app.wait_until(lambda: "b.py" in window._modified, 5)
            window._post(lambda: window._tab_menu_chosen("a.py", "Close saved"))
            app.wait_until(lambda: window.open_files.to_list() == ["b.py"], 5)
    finally:
        window.close()


def test_the_console_menu_clear_empties_the_console(tmp_path):
    window = build_window(open_workspace(tmp_path))
    try:
        window._consoles.kernel_log.write(["1", "2"])
        window._consoles.menu_choice(window.console_lines, window._consoles.kernel_log, "Clear")
        assert window.console_lines.text == ""
    finally:
        window.close()


def test_the_problems_menu_copies_the_selected_problem(tmp_path, monkeypatch):
    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    copied = []
    monkeypatch.setattr("candide.ui.marks_side.copy_text", lambda text: copied.append(text) or True)
    window = build_window(open_workspace(tmp_path))
    facts = [
        Fact("diagnostic", Location("a.py", Range(Position(n, 0), Position(n, 0))), "test", None, f"m{n}") for n in (0, 1)
    ]
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.facts.replace("test", "a.py", facts)
            source = window.problems_source
            app.wait_until(lambda: len(source.all()) == 2, 5)
            row = source.child_at(source.root_at(0), 1)
            window._post(lambda: window.problems.reveal(row))
            app.wait_until(lambda: window.problems.selected == row, 5)
            window._marks.problems_menu_choice("Copy")
            window._marks.problems_menu_choice("Copy all")
        assert copied == ["a.py:2:1: note: m1", "a.py:1:1: note: m0\na.py:2:1: note: m1"]
    finally:
        window.close()


def test_the_editor_menu_runs_the_command_of_its_item(tmp_path, monkeypatch):
    window = build_window(open_workspace(tmp_path))
    seen = []
    try:
        monkeypatch.setattr(window._changing, "format_document", lambda: seen.append("format"))
        monkeypatch.setattr(window._going, "find_references", lambda: seen.append("refs"))
        window._editor_menu_choice("Format Document")
        window._editor_menu_choice("Find References")
        assert seen == ["format", "refs"]
    finally:
        window.close()


def _select_in_a_py(window, app, start, end):
    window.open_file("a.py")
    app.wait_until(lambda: window.current_path == "a.py", 5)
    document = window._documents["a.py"]
    document.set_caret(0, start)
    document.set_caret(0, end, extend=True)
    app.wait_until(lambda: document.selection == ((0, start), (0, end)), 5)


def test_editor_menu_copy_puts_the_selection_on_the_clipboard(tmp_path):
    (tmp_path / "a.py").write_text("x = 12345\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            _select_in_a_py(window, app, 4, 9)
            window._editor_menu_choice("Copy")
            app.wait_until(lambda: prism._clipboard_text() == "12345", 5)
            assert window._documents["a.py"].text == "x = 12345\n"
    finally:
        window.close()


def test_editor_menu_cut_copies_the_selection_and_removes_it(tmp_path):
    (tmp_path / "a.py").write_text("x = 12345\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            _select_in_a_py(window, app, 4, 9)
            window._editor_menu_choice("Cut")
            app.wait_until(lambda: window._documents["a.py"].text == "x = \n", 5)
            app.wait_until(lambda: prism._clipboard_text() == "12345", 5)
            window._documents["a.py"].undo()
            app.wait_until(lambda: window._documents["a.py"].text == "x = 12345\n", 5)
    finally:
        window.close()


def test_editor_menu_paste_inserts_the_clipboard_at_the_caret(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            _select_in_a_py(window, app, 4, 4)
            document = window._documents["a.py"]
            document.open_find("1")
            app.wait_until(lambda: document.selection == ((0, 4), (0, 5)), 5)
            app.press_keys(["Esc"])  # the find bar gives the focus to the editor
            document.set_caret(0, 4)
            prism._set_clipboard_text("9")
            window._editor_menu_choice("Paste")
            app.wait_until(lambda: document.text == "x = 91\n", 5)
    finally:
        window.close()



TOY_URL = "https://kate-editor.org/syntax/toy.xml"


def toy_definition(version: int) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<language name="Toy" section="Sources" extensions="*.toy" version="{version}" priority="0">
  <highlighting>
    <itemDatas>
      <itemData name="Normal" defStyleNum="dsNormal"/>
      <itemData name="Keyword" defStyleNum="dsKeyword"/>
    </itemDatas>
    <list name="kw"><item>kw</item></list>
    <contexts>
      <context name="Normal" attribute="Normal">
        <keyword attribute="Keyword" String="kw"/>
      </context>
    </contexts>
  </highlighting>
</language>
""".encode()


def toy_index(version: int) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<language-definitions>
  <Definition name="Toy" url="{TOY_URL}" version="{version}"/>
</language-definitions>
""".encode()


def serving(site: dict, calls: list):
    """A fetch that serves `site` and records every url asked for."""
    from candide.core.syntax_download import DownloadError

    def fetch(url: str) -> bytes:
        calls.append(url)
        if url not in site:
            raise DownloadError(f"offline: {url}")
        return site[url]

    return fetch


def use_site(monkeypatch, site: dict) -> list:
    from candide.core import syntax_download

    calls: list = []
    monkeypatch.setattr(syntax_download, "fetch_url", serving(site, calls))
    return calls


def window_with_syntax(tmp_path, monkeypatch):
    monkeypatch.setattr(prism, "has_syntax", True)
    return build_window(open_workspace(tmp_path))


@pytest.mark.syntax
def test_kde_definitions_download_in_the_background_and_color_open_editors(tmp_path, monkeypatch):
    from candide.core.syntax_download import default_folder

    if not prism.has_syntax:
        pytest.skip("built without prism-syntax")
    use_site(monkeypatch, {INDEX_URL: toy_index(1), TOY_URL: toy_definition(1)})
    (tmp_path / "a.toy").write_text("kw other\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path), initial="a.toy")
    try:
        assert window.current_language == ""
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.current_language == "Toy", 5)
        assert window.current_language == "Toy"
        assert (default_folder() / "toy.xml").exists()
    finally:
        window.close()


def test_files_written_as_others_have_their_colors(tmp_path, monkeypatch):
    from candide.ui.file_looks import highlight_of

    core = open_workspace(tmp_path)
    monkeypatch.setattr(prism, "has_syntax", True)
    monkeypatch.setattr(prism, "syntax_for", {"x.dts": "Devicetree", "x.ini": "INI", "httpd.conf": "Apache"}.get)
    try:
        assert [highlight_of(core, path) for path in ("boards/one.overlay", "prj.conf", "httpd.conf", "a.unknown")] == ["Devicetree", "INI", "Apache", ""]
    finally:
        core.close()


@pytest.mark.syntax
def test_the_offline_message_shows_when_the_network_fails_with_an_os_error(tmp_path, monkeypatch):
    from candide.core import syntax_download

    if not prism.has_syntax:
        pytest.skip("built without prism-syntax")

    opened = threading.Event()

    def no_route(url: str) -> bytes:
        opened.wait(10)
        raise OSError("no route to host")

    monkeypatch.setattr(syntax_download, "fetch_url", no_route)
    (tmp_path / "a.toy").write_text("kw other\n", encoding="utf-8")
    monkeypatch.setattr(prism, "has_syntax", True)
    window = build_window(open_workspace(tmp_path), initial="a.toy")
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window._path == "a.toy", 10)
            opened.set()
            app.wait_until(
                lambda: window.status.value
                == "Syntax definitions: offline (built-in highlighting)",
                5,
            )
    finally:
        window.close()


@pytest.mark.syntax
def test_an_existing_folder_loads_without_a_download(tmp_path, monkeypatch):
    from candide.core import syntax_download
    from candide.core.syntax_download import default_folder

    if not prism.has_syntax:
        pytest.skip("built without prism-syntax")
    default_folder().mkdir(parents=True)
    use_site(monkeypatch, {INDEX_URL: toy_index(1), TOY_URL: toy_definition(1)})
    syntax_download.download(default_folder())
    calls = use_site(monkeypatch, {INDEX_URL: toy_index(1), TOY_URL: toy_definition(1)})
    (tmp_path / "a.toy").write_text("kw other\n", encoding="utf-8")
    window = window_with_syntax(tmp_path, monkeypatch)
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.toy")
            app.wait_until(lambda: window.current_path == "a.toy", 5)
        assert window.current_language == "Toy"
        assert calls == []
    finally:
        window.close()


@pytest.mark.syntax
def test_a_download_that_the_last_window_cut_short_goes_on(tmp_path, monkeypatch):
    from candide.core.syntax_download import default_folder, is_complete

    if not prism.has_syntax:
        pytest.skip("built without prism-syntax")
    default_folder().mkdir(parents=True)
    (default_folder() / "other.xml").write_bytes(toy_definition(1).replace(b"Toy", b"Other").replace(b".toy", b".other"))
    use_site(monkeypatch, {INDEX_URL: toy_index(1), TOY_URL: toy_definition(1)})
    (tmp_path / "a.toy").write_text("kw other\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path), initial="a.toy")
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.current_language == "Toy" and is_complete(default_folder()), 5)
    finally:
        window.close()


@pytest.mark.syntax
def test_the_update_command_downloads_the_newer_definitions(tmp_path, monkeypatch):
    from candide.core.syntax_download import default_folder

    if not prism.has_syntax:
        pytest.skip("built without prism-syntax")
    default_folder().mkdir(parents=True)
    (default_folder() / "toy.xml").write_bytes(toy_definition(1))
    calls = use_site(monkeypatch, {INDEX_URL: toy_index(2), TOY_URL: toy_definition(2)})
    window = window_with_syntax(tmp_path, monkeypatch)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.commands.run("window.update_syntax")
            app.wait_until(lambda: b'version="2"' in (default_folder() / "toy.xml").read_bytes(), 5)
            app.wait_until(lambda: re.fullmatch(r"\d+ syntax definitions?", window.status.value), 5)  # PRISM keeps those of other tests
        assert TOY_URL in calls
    finally:
        window.close()


@pytest.mark.syntax
def test_a_download_of_the_definitions_that_runs_already_answers_the_one_asked_for(tmp_path, monkeypatch):
    if not prism.has_syntax:
        pytest.skip("built without prism-syntax")
    from candide.core import syntax_download

    calls = use_site(monkeypatch, {INDEX_URL: toy_index(1), TOY_URL: toy_definition(1)})
    go, serve = threading.Event(), syntax_download.fetch_url
    monkeypatch.setattr(syntax_download, "fetch_url", lambda url: go.wait(10) and serve(url))
    window = window_with_syntax(tmp_path, monkeypatch)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.commands.run("window.update_syntax")
            window._post(go.set)
            app.wait_until(lambda: re.fullmatch(r"\d+ syntax definitions?", window.status.value), 5)
        assert calls.count(INDEX_URL) == 1
    finally:
        go.set()
        window.close()


def test_highlight_of_asks_prism_for_a_kde_name_when_no_plugin_has_one(tmp_path, monkeypatch):
    from candide.ui.file_looks import highlight_of

    monkeypatch.setattr(prism, "has_syntax", True)
    monkeypatch.setattr(prism, "syntax_for", lambda name: "Toy" if name == "a.toy" else None)
    core = open_workspace(tmp_path)

    try:
        assert highlight_of(core, "sub/a.toy") == "Toy"
        assert highlight_of(core, "b.txt") == ""
        assert highlight_of(core, "a.py") == "python"
    finally:
        core.close()


def test_hover_shows_the_diagnostic_at_the_spot(tmp_path, monkeypatch):
    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    server = _FakeServer()
    window = _window_with_server(tmp_path, monkeypatch, server, {"a.py": "x = 1\n"})
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(
                lambda: window.core.facts.replace(
                    "lsp:python",
                    "a.py",
                    [
                        Fact(
                            kind="diagnostic",
                            location=Location(
                                "a.py", Range(Position(0, 0), Position(0, 1))
                            ),
                            source="lsp:python",
                            version=0,
                            message="bad type",
                            data={"severity": "error"},
                        )
                    ],
                )
            )

            def hover():
                return window._hover("a.py", 0, 0)

            app.wait_until(
                lambda: "bad type" in (_ask_on_logic_thread(app, window, hover) or ""),
                5,
            )
    finally:
        window.close()


def test_the_gutter_hover_shows_the_line_diagnostics(tmp_path, monkeypatch):
    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    server = _FakeServer()
    window = _window_with_server(
        tmp_path, monkeypatch, server, {"a.py": "x = 1\ny = 2\n"}
    )
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            window._post(
                lambda: window.core.facts.replace(
                    "lsp:python",
                    "a.py",
                    [
                        Fact(
                            kind="diagnostic",
                            location=Location(
                                "a.py", Range(Position(1, 2), Position(1, 3))
                            ),
                            source="lsp:python",
                            version=0,
                            message="bad type",
                            data={"severity": "error"},
                        )
                    ],
                )
            )

            def gutter(block):
                return lambda: window._gutter_hover("a.py", block)

            app.wait_until(
                lambda: "bad type"
                in (_ask_on_logic_thread(app, window, gutter(1)) or ""),
                5,
            )
            assert _ask_on_logic_thread(app, window, gutter(0)) is None
    finally:
        window.close()


def test_the_run_menu_lists_its_entries():
    from candide.ui import menus

    assert [item.text for item in menus.flat(menus.RUN_MENU)] == [
        "Run File",
        "Run Target…",
        "Run Selected Lines",
        "Send Request",
        "Simulate",
        "Run Again",
        "Run Options…",
        "My Commands\u2026",
        "Show Its Window…",
        "Run All Tests",
        "Run Failed Tests",
        "Run Test at Cursor",
        "Find Memory Errors\u2026",
        "Prove Assertions",
        "New Test Bench",
        "Time It…",
        "Profile File",
        "Profile Target…",
        "Profile a Running Program…",
        "Profile Compile Time",
        "What Fills a Program…",
        "Stack of a Program…",
        "Python Environment…",
        "Choose Python Environment\u2026",
        "Stop",
    ]


def test_the_run_menu_runs_the_shown_file_into_the_run_panel(tmp_path):
    import sys

    window = _window_with_files(tmp_path, ["hello.py"])
    try:
        window._activated(window.tree_source.id_of("hello.py"))
        with prism.headless(window, timeout=10) as app:
            window._run_chosen("Run File")
            app.wait_until(lambda: window.run_lines.text.endswith("exited with code 0"), 10)
            assert window.run_lines.text.splitlines()[0] == f"$ {sys.executable} -u hello.py"
            assert window.layout.auto_open == "run"  # unfolded over the files
    finally:
        window.close()


def test_a_deeply_nested_layout_file_falls_back_to_the_default(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / "layout.kept").write_text("[" * 500_000, encoding="utf-8")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        assert window.layout.value == core.panels.default_layout("start")[0]
    finally:
        window.close()


def test_a_double_click_on_a_folder_opens_it_and_no_tab(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        window._activated(window.tree_source.id_of("src"))
        assert window.current_path is None
        assert window.open_files.to_list() == []
    finally:
        window.close()


def test_the_console_copy_all_gives_the_text_without_the_tones(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr("candide.ui.console_window.copy_text", copied.append)
    window = build_window(open_workspace(tmp_path))
    try:
        window._consoles.kernel_log.write_rows([(">>> 1 / 0", "muted"), ("ZeroDivisionError", "error")])
        window._consoles.menu_choice(window.console_lines, window._consoles.kernel_log, "Copy all")
        assert copied == [">>> 1 / 0\nZeroDivisionError"]
    finally:
        window.close()


GCC_LINE = "\x1b[01m\x1b[Khello.c:1:3:\x1b[m\x1b[K \x1b[01;31m\x1b[Kerror: \x1b[m\x1b[Kx"


def _spans(document):
    return [span for block in range(len(document.text.splitlines())) for span in document.spans(block)]


def _link_targets(document):
    return [span[3] for span in _spans(document) if span[2] == "link"]


def test_build_output_link_opens_the_file_at_the_line(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            run = window.core.output.start("meson compile")
            window.core.output.write(run, [GCC_LINE])
            app.wait_until(lambda: _link_targets(window.build_lines), 5)
            target = _link_targets(window.build_lines)[0]
            assert target == "hello.c:0:2"
            window._post(lambda: window._open_link(target))
            app.wait_until(lambda: window.current_path == "hello.c", 5)
            app.wait_until(lambda: window._documents["hello.c"].caret == (0, 2), 5)
    finally:
        window.close()


def test_a_link_opens_at_the_editors_column_of_the_same_error(tmp_path):
    from candide.plugins.compiler_output import diagnostics

    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            source = '\tauto s = "é"; int z = nope;'
            (tmp_path / "hello.c").write_text(source + "\n", encoding="utf-8")
            found = diagnostics([f"hello.c:1:{len(source.expandtabs(8)) - 4}: error: x", f"    1 | {source.expandtabs(8)}",
                                 "      | " + " " * (len(source.expandtabs(8)) - 5) + "^~~~"], tmp_path, tmp_path)
            window.core.facts.replace("meson.build", "hello.c", found)
            window._post(lambda: window._open_link(f"hello.c:0:{len(source.expandtabs(8)) - 5}"))
            byte = len(source[: source.index("nope")].encode())
            app.wait_until(lambda: "hello.c" in window._documents and window._documents["hello.c"].caret == (0, byte), 5)
    finally:
        window.close()


def test_a_note_opens_at_the_editors_column_by_what_is_printed_under_it(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=20) as app:
            source = '\tauto s = "é"; int z = nope;'
            (tmp_path / "hello.c").write_text(source + "\n", encoding="utf-8")
            shown, at = source.expandtabs(8), len(source[: source.index("nope")].encode())
            for column, under in ((shown.index("nope"), [f"    1 | {shown}", "      | " + " " * shown.index("nope") + "^~~~"]), (at, [])):
                run = window.core.output.start("gcc hello.c", channel="run")
                window.core.output.write(run, [f"hello.c:1:{column + 1}: note: declared here", *under])
                app.wait_until(lambda: _link_targets(window.run_lines) == [f"hello.c:0:{column}"], 5)
                said = window.run_lines.text
                window._post(lambda: window._open_link(f"hello.c:0:{column}", said))
                app.wait_until(lambda: "hello.c" in window._documents and window._documents["hello.c"].caret == (0, at), 5)
                window._post(lambda: window._documents["hello.c"].set_caret(0, 0))
                app.wait_until(lambda: window._documents["hello.c"].caret == (0, 0), 5)
            window._post(lambda: window._open_link("hello.c:0:5", "hello.c(1,6): note: letters"))
            app.wait_until(lambda: window._documents["hello.c"].caret == (0, 5), 5)
    finally:
        window.close()


def test_run_traceback_link_opens_the_file(tmp_path):
    window = _window_with_files(tmp_path, ["hello.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            run = window.core.output.start("python hello.py", channel="run")
            window.core.output.write(run, ['  File "hello.py", line 1, in <module>'])
            app.wait_until(lambda: _link_targets(window.run_lines), 5)
            target = _link_targets(window.run_lines)[0]
            window._post(lambda: window._open_link(target))
            app.wait_until(lambda: window.current_path == "hello.py", 5)
    finally:
        window.close()


def test_a_target_that_is_not_a_place_is_ignored_with_a_message(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            window._post(lambda: window._open_link("http://x"))
            app.wait_until(lambda: "http://x" in window.status.value, 5)
            assert window.current_path is None
    finally:
        window.close()


def _show_build_panel(window) -> None:
    """The Build panel unfolded, tall enough for a line in the test snapshot."""
    window.layout.auto_hidden = [
        {**entry, "size": 560.0} if entry["name"] == "build" else entry for entry in window.layout.auto_hidden
    ]
    window.layout.auto_open = "build"


def test_clicking_a_link_in_the_build_panel_opens_the_file_at_the_line(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        window.let_in_panel("build")
        window._consoles.build_log.write([GCC_LINE])
        _show_build_panel(window)
        prism._click(window, "hello.c:1:3")
        assert window.current_path == "hello.c"
        assert window._documents["hello.c"].caret == (0, 2)
    finally:
        window.close()


def test_a_wrap_command_shows_in_the_wraps_log_and_not_in_the_build_log(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            build = window.core.output.start("meson compile")
            wrap = window.core.output.start("meson wrap status", channel="wraps")
            window.core.output.write(wrap, ["wrap noise"])
            window.core.output.write(build, ["compiling"])
            window.core.output.finish(wrap, "wrap done", "muted")
            app.wait_until(lambda: "wrap done" in window.wraps_lines.text, 5)
            assert window.wraps_lines.text.splitlines() == ["$ meson wrap status", "wrap noise", "wrap done"]
            assert window.build_lines.text.splitlines() == ["$ meson compile", "compiling"]
    finally:
        window.close()


def test_a_colour_left_open_by_a_cell_does_not_colour_the_next_cell_echo(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=30) as app:
            window._consoles.kernel_log.write(["\x1b[31mred left open"])
            app.wait_until(lambda: "red left open" in window.console_lines.text, 5)  # written from this thread: posted
            _console_run(app, window, "1")
            app.wait_until(lambda: len(window.console_lines.text.splitlines()) >= 3, 20)
            assert window.console_lines.text.splitlines()[1] == ">>> 1"
            assert [s for s in window.console_lines.spans(1) if s[2].startswith("ansi_")] == []
    finally:
        window.close()


def test_a_wrap_command_does_not_hide_the_rest_of_a_build(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            build = window.core.output.start("meson compile")
            window.core.output.write(build, ["compiling"])
            wrap = window.core.output.start("meson wrap status", channel="wraps")
            window.core.output.write(wrap, ["wrap noise"])
            window.core.output.write(build, ["linking"])
            window.core.output.finish(build, "done", "muted")
            app.wait_until(lambda: "done" in window.build_lines.text, 5)
            assert window.build_lines.text.splitlines() == ["$ meson compile", "compiling", "linking", "done"]
    finally:
        window.close()


def test_a_link_outside_the_workspace_opens_read_only(tmp_path_factory, tmp_path):
    header = tmp_path_factory.mktemp("include") / "lib.h"
    header.write_text("#pragma once\nint x;\n", encoding="utf-8")
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            window._post(lambda: window._open_link(f"{header}:1:4"))
            app.wait_until(lambda: window.current_path == str(header), 5)
            assert window._documents[str(header)].caret == (1, 4)
            assert str(header) in window._library
            window._post(lambda: window._open_link("/nowhere/lib.h:0:0"))
            app.wait_until(lambda: "cannot be shown" in window.status.value, 5)
    finally:
        window.close()


def test_output_is_decoded_off_the_ui_thread(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    threads = []

    class Recorder:
        def __init__(self, inner):
            self._inner = inner

        def append(self, *args, **kwargs):
            threads.append(threading.get_ident())
            return self._inner.append(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    window._consoles.build_log._document = Recorder(window._consoles.build_log._document)
    try:
        with prism.headless(window, timeout=10) as app:
            writer = threading.Thread(
                target=lambda: window.core.output.write(window.core.output.start("t"), ["x"])
            )
            writer.start()
            writer.join()
            app.wait_until(lambda: threads, 5)
            assert threads[-1] == writer.ident
    finally:
        window.close()


def test_copy_all_is_plain_text(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr("candide.ui.console_window.copy_text", copied.append)
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.output.write(window.core.output.start("t"), [GCC_LINE])
            app.wait_until(lambda: "error" in window.build_lines.text, 5)
            window._consoles.menu_choice(window.build_lines, window._consoles.build_log, "Copy all")
            assert copied == ["$ t\nhello.c:1:3: error: x"]
    finally:
        window.close()


def test_the_output_menu_clears_and_the_next_output_shows(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.output.write(window.core.output.start("t"), ["a"])
            app.wait_until(lambda: window.build_lines.text == "$ t\na", 5)
            window._consoles.menu_choice(window.build_lines, window._consoles.build_log, "Clear")
            app.wait_until(lambda: window.build_lines.text == "", 5)
    finally:
        window.close()


def test_console_traceback_is_coloured_and_linked(tmp_path):
    window = _window_with_files(tmp_path, ["a.py"])
    try:
        with prism.headless(window, timeout=30) as app:
            _console_run(app, window, "1 / 0")
            app.wait_until(lambda: "ZeroDivisionError" in window.console_lines.text, 20)
            assert any(span[2] not in ("dim", "link") for span in _spans(window.console_lines))
            assert not any("<ipython-" in target for target in _link_targets(window.console_lines))
    finally:
        window.close()


def test_run_links_try_the_run_working_directory_before_the_root(tmp_path):
    window = _window_with_files(tmp_path, ["x.py", "sub/x.py"])
    try:
        with prism.headless(window, timeout=10) as app:
            run = window.core.output.start("python x.py", channel="run", cwd=tmp_path / "sub")
            window.core.output.write(run, ['  File "x.py", line 3, in <module>'])
            app.wait_until(lambda: _link_targets(window.run_lines), 5)
            assert _link_targets(window.run_lines) == ["sub/x.py:2:0"]
    finally:
        window.close()


def test_run_links_use_the_root_before_any_run(tmp_path):
    window = _window_with_files(tmp_path, ["x.py", "sub/x.py"])
    try:
        assert window._consoles.run_bases() == [window.core.workspace.root]
    finally:
        window.close()


def test_only_start_and_finish_post_a_reveal(tmp_path):
    window = _window_with_files(tmp_path, ["hello.c"])
    posted = []
    window._post = posted.append
    try:
        window._consoles.output_arrived(OutputEvent(1, "lines", lines=("a",)))
        posted.clear()  # the first line takes the hint of the empty panel away
        window._consoles.output_arrived(OutputEvent(1, "lines", lines=("b",)))
        assert posted == []
        window._consoles.output_arrived(OutputEvent(1, "finish", summary="done"))
        assert len(posted) == 1
    finally:
        window.close()


def test_the_output_menu_copies_the_selection(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr("candide.ui.console_window.copy_text", copied.append)
    window = _window_with_files(tmp_path, ["hello.c"])
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.output.write(window.core.output.start("t"), ["hello world"])
            app.wait_until(lambda: "hello world" in window.build_lines.text, 5)
            window.build_lines.set_caret(1, 0)
            window.build_lines.set_caret(1, 5, extend=True)
            app.wait_until(lambda: window.build_lines.selection == ((1, 0), (1, 5)), 5)
            window._consoles.menu_choice(window.build_lines, window._consoles.build_log, "Copy")
            assert copied == ["hello"]
    finally:
        window.close()


def test_show_in_files_opens_the_folders_above_a_file_and_brings_the_files_panel_back(tmp_path):
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "deep.py").write_text("x = 1\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.layout.closed = [*window.layout.closed, "files"]
            node = window.tree_source.id_of("src/pkg/deep.py")
            window._tab_menu_chosen("src/pkg/deep.py", "Show in Files")
            app.wait_until(lambda: window.files.selected == node, 5)
            assert window.files.is_expanded(window.tree_source.id_of("src"))
            assert window.files.is_expanded(window.tree_source.id_of("src/pkg"))
            assert [r.label for r in window.files.rows() if r.selected] == ["deep.py"]
            app.wait_until(lambda: "files" not in window.layout.closed, 5)
    finally:
        window.close()


TWO_BLOCKS = (
    "# Notes\n\n```mermaid\nflowchart LR\nA[A] --> B[B]\n```\n\ntext\n\n"
    "```mermaid\nflowchart LR\nC[C] --> D[D]\n```\n"
)


def _core_with_diagrams(root):
    from candide.plugins import diagrams, symbol_graph

    core = open_workspace(root)
    if core.symbol_graph is None:
        symbol_graph.activate(core)
    if core.diagrams is None:
        diagrams.activate(core)
    return core


def _tabs(window):
    return window.open_files.to_list()


def _wait_for_tab(app, window, key):
    app.wait_until(lambda: key in _tabs(window), 10)


def test_opening_an_mmd_file_opens_its_file_tab_and_its_diagram_tab(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA[A] --> B[B]\n", encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("d.mmd")
            _wait_for_tab(app, window, "diagram:d.mmd")
            assert "d.mmd" in _tabs(window)
            assert window.core.diagrams.current("d.mmd").path == "d.mmd"
            assert window._tab_title("diagram:d.mmd") == "◇ d.mmd"
            app.wait_until(lambda: window.current_file.value == "diagram:d.mmd", 10)
    finally:
        window.close()


_FLOW, _PIE = "flowchart LR\nA[Alone] --> B[Below]\n", 'pie title Pets\n"Cats" : 1\n"Dogs" : 3\n'


@pytest.mark.parametrize(("sources", "chart"), [((_FLOW, _PIE), True), ((_PIE, _FLOW), False)])
def test_a_chart_and_a_diagram_take_each_others_place_in_a_tab(tmp_path, sources, chart):
    window = build_window(_core_with_diagrams(tmp_path))
    key = "diagram:agent:diagram"
    try:
        with prism.headless(window, timeout=30) as app:
            for source in sources:
                assert window.core.commands.run("diagram.show", source=source)["status"] == "ok"
                _wait_for_tab(app, window, key)
                page = window._diagram_tabs._page(key)
                app.wait_until(lambda: page.shown.value == (source == _PIE), 10)
        texts = prism._texts(window)
        assert ("Pie chart, drawn as bars, the largest first" in texts) == chart
        assert any("Dogs" in text for text in texts) == chart
    finally:
        window.close()


def test_a_second_diagram_opens_a_second_tab_and_the_first_stays(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA[A] --> B[B]\n", encoding="utf-8")
    (tmp_path / "e.mmd").write_text("flowchart LR\nX[X] --> Y[Y]\n", encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("d.mmd")
            window.open_file("e.mmd")
            _wait_for_tab(app, window, "diagram:e.mmd")
            assert "diagram:d.mmd" in _tabs(window)
            assert window.core.diagrams.current("d.mmd") is not None
    finally:
        window.close()


def test_a_markdown_pages_diagram_keeps_its_tab_when_one_comes_above(tmp_path):
    block = "```mermaid\nflowchart LR\n%s\n```\n"
    page = tmp_path / "d.md"
    page.write_text(block % "A --> B")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window._post(lambda: window._show_diagram_file("d.md", 0))
            _wait_for_tab(app, window, "diagram:d.md#1")
            page.write_text(block % "N --> M" + block % "A --> B")
            app.wait_until(lambda: window._tab_title("diagram:d.md#1") == "◇ d.md #2", 10)
            window._post(lambda: window._show_diagram_file("d.md", 0))
            _wait_for_tab(app, window, "diagram:d.md#1.2")
            assert window._tab_title("diagram:d.md#1.2") == "◇ d.md #1" and "diagram:d.md#1" in _tabs(window)
            window._post(lambda: window._show_diagram_file("d.md", 1))
            app.wait_until(lambda: window.current_file.value == "diagram:d.md#1", 10)
            assert len([key for key in _tabs(window) if key.startswith("diagram:")]) == 2
    finally:
        window.close()


def test_a_diagram_an_agent_shows_opens_an_agent_diagram_tab(tmp_path):
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.commands.run("diagram.show", source="flowchart LR\nA --> B\n")
            _wait_for_tab(app, window, "diagram:agent:diagram")
            assert window._tab_title("diagram:agent:diagram") == "◇ agent diagram"
            window.core.commands.run("diagram.show", source="flowchart LR\nA --> B\n", name="auth")
            _wait_for_tab(app, window, "diagram:agent:auth")
            window.core.commands.run("diagram.show", source="flowchart LR\nA --> C\n", name="auth")
            app.wait_until(lambda: window.core.diagrams.current("agent:auth").source.endswith("C\n"), 10)
            assert _tabs(window).count("diagram:agent:auth") == 1
    finally:
        window.close()


def test_a_click_in_a_diagram_tab_is_the_selection_the_agent_reads(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA[A] --> B[B]\n", encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("d.mmd")
            _wait_for_tab(app, window, "diagram:d.mmd")
            tab = window._diagram_tabs.tab("diagram:d.mmd")
            app.wait_until(lambda: "A" in tab._card_ids, 10)
            tab.clicked(tab.card_id("A"))
            assert window.core.commands.run("diagram.selection")["id"] == "A"
    finally:
        window.close()


def test_making_a_diagram_tab_current_focuses_it_and_closing_it_forgets_it(tmp_path):
    (tmp_path / "d.mmd").write_text("flowchart LR\nA[A] --> B[B]\n", encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("d.mmd")
            _wait_for_tab(app, window, "diagram:d.mmd")
            window.core.commands.run("diagram.show", source="flowchart LR\nP --> Q\n")
            _wait_for_tab(app, window, "diagram:agent:diagram")
            window.current_file.value = "diagram:d.mmd"
            app.wait_until(lambda: window.core.diagrams.current().diagram == "d.mmd", 10)
            window.open_files.erase(_tabs(window).index("diagram:d.mmd"))
            app.wait_until(lambda: window.core.diagrams.current("d.mmd") is None, 10)
            assert window.core.diagrams.current("agent:diagram") is not None
    finally:
        window.close()


def test_the_agents_reshow_brings_its_tab_forward_and_a_click_elsewhere_moves_the_focus(tmp_path):
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            run = window.core.commands.run
            run("diagram.show", source="flowchart LR\nA --> B\n", name="a")
            _wait_for_tab(app, window, "diagram:agent:a")
            run("diagram.show", source="flowchart LR\nX --> Y\n", name="b")
            _wait_for_tab(app, window, "diagram:agent:b")
            window.current_file.value = "diagram:agent:a"
            app.wait_until(lambda: window.core.diagrams.current().diagram == "agent:a", 10)
            run("diagram.show", source="flowchart LR\nX --> Z\n", name="b")
            app.wait_until(lambda: window.current_file.value == "diagram:agent:b", 10)
            window.current_file.value = "diagram:agent:a"
            tab = window._diagram_tabs.tab("diagram:agent:a")
            app.wait_until(lambda: "A" in tab._card_ids, 10)
            tab.clicked(tab.card_id("A"))
            assert run("diagram.selection")["id"] == "A"
    finally:
        window.close()


def _caret_in_markdown(window, app, line):
    window.open_file("n.md")
    app.wait_until(lambda: window.current_path == "n.md", 5)
    window._documents["n.md"].set_caret(line, 0)
    app.wait_until(lambda: window._documents["n.md"].caret == (line, 0), 5)


def test_show_diagram_uses_the_block_under_the_caret(tmp_path):
    (tmp_path / "n.md").write_text(TWO_BLOCKS, encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            asked = []
            real = window.core.diagrams.show_file
            window.core.diagrams.show_file = lambda *args: (asked.append(args), real(*args))[1]
            _caret_in_markdown(window, app, 10)
            window._go_chosen("Show diagram")
            app.wait_until(lambda: asked, 5)
            assert asked == [("n.md", 1)]
    finally:
        window.close()


def test_show_diagram_outside_any_block_says_so(tmp_path):
    (tmp_path / "n.md").write_text(TWO_BLOCKS, encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            _caret_in_markdown(window, app, 0)
            window._go_chosen("Show diagram")
            assert window.status.value == "Put the caret in a mermaid block"
            assert window.core.diagrams.current() is None
    finally:
        window.close()


def test_a_broken_diagram_puts_its_first_error_in_the_status(tmp_path):
    (tmp_path / "bad.mmd").write_text("not a diagram at all\n", encoding="utf-8")
    window = build_window(_core_with_diagrams(tmp_path))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("bad.mmd")
            # Waits for the error itself: a read can still see "No file open" from before the
            # posted open, and waiting for "anything but the file name" stopped on it.
            app.wait_until(lambda: window.status.value.startswith("line "), 10)
            assert window.status.value.startswith("line 1: unknown diagram type")
    finally:
        window.close()


def _answers_within(window, seconds: float, until, timeout: float = 20) -> None:
    """The window goes on answering while `until` is not yet true."""
    deadline = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < deadline
        answered, asked = threading.Event(), time.monotonic()
        window._post(answered.set)
        assert answered.wait(timeout) and time.monotonic() - asked < seconds
        time.sleep(0.01)


def test_the_facts_of_thousands_of_files_do_not_hold_the_window(tmp_path):
    """What configuring a big C++ project does: every file's includes, then a flood of warnings."""
    core = open_workspace(tmp_path)
    window = build_window(core)
    names = [f"src/{i}.hpp" for i in range(3000)]
    place = Range(Position(0, 0), Position(0, 1))
    try:
        with prism.headless(window, timeout=60):
            applied, real = [], window._marks.apply_facts_changes
            window._marks.apply_facts_changes = lambda: applied.append(1) or real()
            core.facts.replace_files("imports", {name: [Fact("uses", Location(name, place), "imports", None)] for name in names})
            assert applied == [] and not window._facts_waiting
            core.facts.replace_files("build", {name: [Fact("diagnostic", Location(name, place), "build", 1, "w")] for name in names})
            _answers_within(window, 1.0, lambda: len(window.problems_source.files()) == 3000)
    finally:
        window.close()


def test_a_failure_while_showing_facts_does_not_stop_the_rest(tmp_path, monkeypatch):
    window = build_window(open_workspace(tmp_path))
    try:
        monkeypatch.setattr("candide.ui.marks_side._FACTS_AT_ONCE", 1)
        posted = []
        monkeypatch.setattr(window, "_post", lambda call, **_: posted.append(call) or True)
        window._marks.facts_changed("a.py")
        window._marks.facts_changed("b.py")
        monkeypatch.setattr(window._marks, "show_problems", lambda: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            window._marks.apply_facts_changes()
        again = [call for call in posted if call == window._marks.apply_facts_changes]
        assert len(again) == 2 and list(window._facts_waiting) == ["b.py"]
    finally:
        window.close()


def test_the_download_of_the_syntax_definitions_is_not_said_with_no_file_open(tmp_path, monkeypatch):
    """The Start page says nothing of what downloads; the file whose colours wait for it is told."""
    (tmp_path / "a.py").write_text("x = 1\n")
    window = build_window(open_workspace(tmp_path))
    started, go = threading.Event(), threading.Event()
    monkeypatch.setattr("candide.ui.syntax_side.prism.has_syntax", True)
    monkeypatch.setattr("candide.ui.syntax_side.default_folder", lambda: tmp_path / "syntax")
    monkeypatch.setattr("candide.ui.syntax_side.is_complete", lambda folder: False)
    monkeypatch.setattr("candide.ui.syntax_side.download", lambda folder: started.set() or go.wait(20))
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: setattr(window.status, "value", "the Start page"))
            window._post(window._syntax.update_syntax)
            assert started.wait(10)  # the download runs, and says nothing with no file open
            go.set()
            app.wait_until(lambda: not window._syntax_downloads, 10)
            assert window.status.value == "the Start page"

            window._post(lambda: window._open("a.py"))
            app.wait_until(lambda: window._path == "a.py", 10)
            started.clear()
            go.clear()  # else the download is over, and no longer said, before it is looked at
            window._post(window._syntax.update_syntax)
            assert started.wait(10)
            app.wait_until(lambda: window.status.value == "Downloading syntax definitions\u2026", 10)
            go.set()
            app.wait_until(lambda: not window._syntax_downloads, 10)
    finally:
        window.close()
