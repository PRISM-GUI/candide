"""What `candide` shows when started without a folder (from a desktop launcher, say): Open Folder…,
Clone from GitHub… and the recent folders. Choosing one ends this window's run; `candide.__main__` then opens it."""

from __future__ import annotations

import pathlib
import queue
from collections.abc import Callable

import prism

from candide.agents.door import Client
from candide.core.recent import RecentFolders
from candide.core.registry import Entry, entries, open_elsewhere, the_folder
from candide.core.settings import SettingsStore, user_only
from candide.plugins.github import GitHub
from candide.ui import panel_icons
from candide.ui.at_work import AtWorkList, AtWorkRows
from candide.ui.clone_form import CloneForm
from candide.ui.file_icons import FOLDER
from candide.ui.first_steps import FirstSteps
from candide.ui.meson_panel import Rows
from candide.ui.code_font import CodeFont
from candide.ui.settings_window import KEYMAPS, THEMES, apply_look


def shown(folder: pathlib.Path) -> str:
    """`folder` as the list shows it: under the home folder, from `~`."""
    home = pathlib.Path.home()
    if folder == home:
        return "~"
    return f"~/{folder.relative_to(home).as_posix()}" if folder.is_relative_to(home) else str(folder)


def start_window(recent: RecentFolders, **how) -> StartWindow:
    """A window with its own list of folders: PRISM's trees are declared on the class. `how`: StartWindow's."""

    class Window(StartWindow):
        at_work_rows = AtWorkRows()
        at_work = prism.tree_field(at_work_rows)
        recent_rows = Rows()
        recent = prism.tree_field(recent_rows)

    return Window(recent, **how)


class StartWindow(prism.Model):
    """Made by `start_window`, which adds `recent`, `recent_rows`, `at_work` and `at_work_rows`."""

    heading = prism.label("Candide", heading=True)
    open_button = prism.command_link("Open Folder…", "a project on this computer", icon=FOLDER)
    several = prism.command_link("Several Projects…", "one window to talk to the agents of all of them", icon=panel_icons.AGENTS)
    recent_title = prism.label("Recent folders")
    has_recent = prism.field(False)
    message = prism.label("", wrap=True)
    has_message = prism.field(False)
    at_work_title = prism.label("At work in the background")
    has_at_work = prism.field(False)
    stop_popup = prism.popup(modal=True, width=360)
    stop_text = prism.label("")
    stop_go = prism.button("Stop")
    stop_cancel = prism.button("Cancel", primary=False)
    cl_open = prism.command_link("Clone from GitHub…", "one of your repositories, or any address", icon=panel_icons.GITHUB)
    cl_popup = prism.popup(modal=True, width=560)
    cl_query = prism.text_field("", placeholder="Search your repositories, or type an address")
    cl_list = prism.list_field([])
    cl_message = prism.label("")
    cl_parent = prism.label("")
    cl_into = prism.button("Change…", primary=False)
    cl_go = prism.button("Clone")
    cl_cancel = prism.button("Cancel", primary=False)
    cl_idle = prism.field(True)
    fs_there = prism.field(False)
    fs_title = prism.label("First time here? Choose the look and the keys you know. Both can change later, in File > Settings.", wrap=True)
    fs_theme = prism.choice(list(THEMES.values()))
    fs_keymap = prism.choice(list(KEYMAPS.values()))
    fs_agents = prism.label("", wrap=True)
    calls = prism.channel(0)

    def __init__(
        self,
        recent: RecentFolders,
        choose_files: Callable | None = None,
        quit: Callable[[], None] | None = None,
        github: GitHub | None = None,
        entries: Callable[[], list[Entry]] = entries,
        client: Callable[..., Client] = Client,
        settings: SettingsStore | None = None,
        first: bool = False,
    ):
        super().__init__()
        self.chosen: pathlib.Path | None = None
        self.wants_manager = False
        self.entries = entries
        self._folders = recent.folders()
        self.choose_files = choose_files or prism.choose_files
        self._quit = quit or prism.quit
        self.recent_rows.show_noted(
            [(folder.name or str(folder), shown(folder.parent), FOLDER) for folder in self._folders],
            [lambda folder=folder: self.open(folder) for folder in self._folders],
        )
        self.recent.refresh()
        self.has_recent.value = bool(self._folders)
        self.message.observe(lambda said: setattr(self.has_message, "value", bool(said)))
        self.message.value = "" if self._folders else "No recent folders yet"
        self.open_button.observe(lambda _clicks: self.choose_files(self.picked, kind="folder", title="Open Folder"))
        self.several.observe(lambda _clicks: self._several())
        self.recent.observe_selection(lambda rows: rows and self._open_recent(rows[0]))
        self._posted: queue.SimpleQueue = queue.SimpleQueue()
        self.calls.observe(lambda _value: self._run_posted())
        settings = settings or user_only()
        self._first = FirstSteps(self, settings, first)
        self.post(lambda: apply_look(settings.current, compact=False))
        self.post(lambda: CodeFont().show(settings.current.font))
        parent = self._folders[0].parent if self._folders else pathlib.Path.home()
        self._clone = CloneForm(self, parent, github)
        self._at_work = AtWorkList(self, lambda: self.entries(), client)

    def view(self, vb):
        vb.vstack(lambda: self._column(vb))
        vb.popup(self.cl_popup, self._clone.build)
        vb.popup(self.stop_popup, self._stop_question)

    def _stop_question(self, vb) -> None:
        vb.vstack(lambda: (
            vb.widget(self.stop_text),
            vb.hstack(lambda: (vb.spacer(), vb.widget(self.stop_cancel), vb.widget(self.stop_go))),
        ))

    def _column(self, vb) -> None:
        vb.widget(self.heading)
        vb.visible_if(self.has_message, lambda: vb.widget(self.message))
        for line in (self.open_button, self.cl_open, self.several):
            vb.widget(line)
        self._first.build(vb)
        vb.visible_if(
            self.has_at_work,
            lambda: vb.vstack(lambda: (vb.widget(self.at_work_title), vb.tree(self.at_work, detail=False))),
        )
        vb.visible_if(
            self.has_recent,
            lambda: vb.vstack(lambda: (vb.widget(self.recent_title), vb.tree(self.recent, detail=False, filter=True))),
        )

    def shown(self, folder: pathlib.Path) -> str:
        return shown(folder)

    def post(self, call: Callable[[], None]) -> None:
        """Any thread: runs `call` on the logic thread."""
        self._posted.put(call)
        self.calls.send(0)

    def _run_posted(self) -> None:
        while not self._posted.empty():
            self._posted.get()()

    def close(self) -> None:
        self._at_work.close()
        self._clone.close()

    def picked(self, paths: list[str], error: str) -> None:
        """The folder dialog's answer: no path when cancelled, `error` when there is no dialog."""
        if error:
            self.message.value = error
        elif paths:
            self.open(pathlib.Path(paths[0]))

    def _several(self) -> None:
        self.wants_manager = True
        self._quit()

    def folder_dropped(self, paths: list[str], _x: float, _y: float) -> None:
        dropped = pathlib.Path(paths[0]) if paths else None
        if dropped is not None and dropped.is_dir():
            self.open(dropped)
        else:
            self.message.value = "Drop a project's folder to open it"

    def _open_recent(self, row: int) -> None:
        self.recent.selected = None  # to be clicked again
        self.recent_rows.activate(row)

    def open(self, folder: pathlib.Path) -> None:
        name = the_folder(folder)
        if any(entry.folder == name and not (entry.background or entry.starting) for entry in self.entries()):  # one in the background shows its window
            self.message.value = f"{open_elsewhere(folder.name)}: go on there, or close it first"
            return
        self.chosen = folder
        self._quit()
