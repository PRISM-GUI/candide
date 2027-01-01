"""Where the panels and the open files were: read when the window opens, written when they change.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import json

import prism

from candide.core.files import read_json, write_atomic
from candide.core.panels import BOTTOM_SIZE, holds, panel_names

MAX_LAYOUT_BYTES = 1_000_000
LAYOUT_VERSION = 7  # 7: the Agents panel on the right; 6: the Symbol graph panel in the bottom group; 5: the Changes panel on the right
# The panel standing in for the open files while none is open; each file is a panel of its own.
START = "start"
_SIDES = ("left", "right", "top", "bottom")
_PLACE_NUMBERS = ("x", "y", "width", "height")


class KeptLayout:
    def __init__(self, window):
        self.w = window

    def reset_layout(self) -> None:
        _, folded = self.w.core.panels.default_layout(START)
        files = self.w.open_files.to_list()
        self.w.layout.floating = []
        self.w.layout.closed = self.w.core.panels.held_back
        self.w.layout.auto_open = ""
        self.w.layout.auto_hidden = folded
        shown_one = files.index(self.w.current_file.value) if self.w.current_file.value in files else 0
        self.w.layout.value = prism.dock_group(*(files or [START]), active=shown_one)

    def closed_with_held_back(self, layout: dict, places: dict) -> list[str]:
        """The dock would put a panel it is told nothing of among the files. One that the user docked or let float stays."""
        panels = self.w.core.panels
        for name in panels.held_back:
            if name in places["floating"] or holds(layout, name):
                panels.let_in(name)
        places["auto_hidden"] = [entry for entry in places["auto_hidden"] if entry["name"] not in panels.held_back]
        places["auto_open"] = "" if places["auto_open"] in panels.held_back else places["auto_open"]
        return [*(name for name in places["closed"] if name not in panels.held_back), *panels.held_back]

    def initial_layout(self) -> tuple[dict, dict]:
        """The saved arrangement and where the other panels went, else the default with none."""
        persist_dir = self.w.core.persist_dir
        if persist_dir is not None:
            path = persist_dir / "layout.kept"
            if path.is_file():
                payload = read_json(path, MAX_LAYOUT_BYTES, allow_symlink=False)
                # A name the app no longer has (a deleted file, a plugin's panel) just leaves
                # the layout: the dock drops it.
                if (
                    isinstance(payload, dict)
                    and payload.get("version") == LAYOUT_VERSION
                    and _valid_layout(payload.get("layout"))
                ):
                    self.w._saved_carets = _valid_carets(payload.get("carets"))
                    self.w.debug_bar.place = _valid_place(payload.get("debug_bar"))
                    self.w._saved_current = payload.get("current")
                    places, layout, panels = _saved_places(payload), payload["layout"], self.w.core.panels
                    for entry in places["auto_hidden"]:  # as high as they were opened, until 0.0.13
                        entry["size"] = max(entry["size"], BOTTOM_SIZE) if entry["side"] == "bottom" and not payload.get("sized") else entry["size"]
                    if not payload.get("tools_apart"):  # saved when a new panel could land among the files
                        layout = panels.out_of_documents(layout)
                    places["floating"] = [name for name in places["floating"] if name not in panels.left_out]
                    layout = panels.without_left_out(layout)
                    layout = panels.with_documents(layout, self.w.core.workspace.files(), START)
                    layout, folded = panels.placed(
                        layout, places["auto_hidden"], {*places["closed"], *places["floating"]}
                    )
                    return layout, {**places, "auto_hidden": folded}
        self.w._saved_carets, self.w._saved_current = {}, None
        layout, folded = self.w.core.panels.default_layout(START)
        return layout, {**_saved_places({}), "auto_hidden": folded}

    def saved_files(self) -> list[str]:
        """Those the saved layout shows; the one opened last is the current one."""
        return sorted(set(panel_names(self.w.layout.value)) & set(self.w.core.workspace.files()), key=lambda path: path == self.w._saved_current)

    def save_layout(self) -> None:
        if self.w.core.persist_dir is not None:
            write_atomic(self.w.core.persist_dir / "layout.kept", self.layout_text())

    def layout_text(self) -> str:
        return json.dumps(
            {
                "version": LAYOUT_VERSION,
                "tools_apart": True,
                "sized": True,
                "layout": self.w.layout.value,
                "auto_hidden": self.w.layout.auto_hidden,
                "closed": [name for name in self.w.layout.closed if name not in self.w.core.panels.held_back],
                "floating": self.w.layout.floating,
                "auto_open": self.w.layout.auto_open,
                "places": self.w.layout.places,
                "current": self.w.current_file.value,
                "debug_bar": self.w.debug_bar.place,
                "carets": {path: self.w._documents[path].caret for path in self.w.open_files.to_list() if path in self.w._documents},
            }
        )


def _valid_layout(node) -> bool:
    """The shape of a saved layout; the names in it are the dock's to check."""
    if not isinstance(node, dict):
        return False
    if not isinstance(node.get("panels"), list) or not all(
        isinstance(name, str) for name in node["panels"]
    ):
        return False
    if not isinstance(node.get("active"), int):
        return False
    if not isinstance(node.get("vertical"), bool):
        return False
    if not isinstance(node.get("sizes"), list):
        return False
    parts = node.get("parts")
    return isinstance(parts, list) and all(_valid_layout(part) for part in parts)


def _valid_auto_hidden(entries) -> list[dict]:
    """The side-bar panels of a saved layout that make sense; the rest (a hand edit, another
    version) are dropped rather than failing the window."""
    if not isinstance(entries, list):
        return []
    return [
        {
            "name": entry["name"],
            "side": entry["side"],
            "size": float(entry.get("size", 0.0))
            if isinstance(entry.get("size", 0.0), (int, float))
            else 0.0,
            "mates": [m for m in entry.get("mates", []) if isinstance(m, str)]
            if isinstance(entry.get("mates", []), list)
            else [],
            "beside": entry["beside"] if isinstance(entry.get("beside"), str) else "",
        }
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("name"), str)
        and entry.get("side") in _SIDES
    ]


def _saved_places(payload: dict) -> dict:
    """The parts of a saved layout beside the docked tree: where each panel not in it went."""
    auto_open = payload.get("auto_open")
    return {
        "auto_hidden": _valid_auto_hidden(payload.get("auto_hidden")),
        "closed": _valid_names(payload.get("closed")),
        "floating": _valid_names(payload.get("floating")),
        "auto_open": auto_open if isinstance(auto_open, str) else "",
        "places": _valid_places(payload.get("places")),
    }


def _valid_names(entries) -> list[str]:
    return (
        [name for name in entries if isinstance(name, str)]
        if isinstance(entries, list)
        else []
    )


def _valid_carets(carets) -> dict[str, tuple[int, int]]:
    """Where the caret of each file was: (line, byte)."""
    if not isinstance(carets, dict):
        return {}
    return {
        path: (at[0], at[1])
        for path, at in carets.items()
        if isinstance(at, list) and len(at) == 2 and all(type(number) is int and 0 <= number < 1 << 31 for number in at)
    }


def _valid_places(entries) -> list[dict]:
    """The floating panels' cards of a saved layout that make sense; the rest are dropped."""
    if not isinstance(entries, list):
        return []
    return [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("name"), str)
        and all(_is_number(entry.get(key, 0)) for key in _PLACE_NUMBERS)
    ]


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_place(said: object) -> tuple[float, float]:
    """Of the bar over the code; the file could be anyone's."""
    if isinstance(said, list) and len(said) == 2 and all(type(part) in (int, float) and 0 <= part <= 1 for part in said):
        return said[0], said[1]
    return 0.5, 0.0
