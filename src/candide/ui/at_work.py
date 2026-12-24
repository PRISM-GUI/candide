"""The start window's list of the projects at work in the background: how each one is, and stopping it."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.agents.door import Client, DoorError, Gone
from candide.agents.project_calls import how_it_is
from candide.core.registry import Entry
from candide.ui import panel_icons
from candide.ui.file_icons import FOLDER
from candide.ui.meson_panel import Rows

_LOGGER = logging.getLogger(__name__)
_ANSWER_SECONDS = 2.0  # one that is stuck
_STOP_SECONDS = 10.0  # its window may take 5 to say whether something would be lost
_AGAIN_SECONDS = 2.0
_SILENT = "not answering"
_MOST_AT_ONCE = 8


@dataclass(frozen=True)
class AtWork:
    entry: Entry
    how: str


class AtWorkRows(Rows):
    """`Rows` whose button stops the project."""

    def __init__(self) -> None:
        super().__init__()
        self._projects: list[AtWork] = []
        self.stop: Callable[[AtWork], None] = lambda project: None

    def show_projects(self, projects: list[AtWork], open_: Callable, place: Callable) -> None:
        self._projects = projects
        self.show_noted(
            [(each.entry.folder.name, f"{each.how}  {place(each.entry.folder.parent)}", FOLDER) for each in projects],
            [lambda folder=each.entry.folder: open_(folder) for each in projects],
        )

    def actions(self, node: int) -> list[str]:
        return [] if self._projects[node].how == _SILENT else [panel_icons.STOP]

    def run_action(self, node: int, _index: int) -> None:
        self.stop(self._projects[node])


class AtWorkList:
    """Looks at the projects every few seconds, off the window's thread, until `close`."""

    def __init__(self, window, entries: Callable[[], list[Entry]], client: Callable[..., Client] = Client):
        self.w = window
        self._entries, self._client = entries, client
        self._shown: list[AtWork] = []
        self._asked: AtWork | None = None  # to stop, once the user confirms
        self._again = threading.Event()
        self._closed = False
        window.at_work_rows.stop = self._ask_stop
        window.at_work.observe_selection(lambda rows: rows and window.at_work_rows.activate(rows[0]))
        window.stop_go.observe(lambda _clicks: self._stop())
        window.stop_cancel.observe(lambda _clicks: self._answered())
        threading.Thread(target=self._look, name="candide-at-work", daemon=True).start()

    def close(self) -> None:
        self._closed = True
        self._again.set()

    def _look(self) -> None:
        with concurrent.futures.ThreadPoolExecutor(_MOST_AT_ONCE, "candide-at-work") as pool:
            while not self._closed:
                self._again.clear()
                try:
                    found = list(pool.map(self._how, [each for each in self._entries() if each.background]))
                    self.w.post(lambda found=found: self._show(found))
                except Exception:
                    _LOGGER.exception("cannot look at the projects at work")
                self._again.wait(_AGAIN_SECONDS)

    def _how(self, entry: Entry) -> AtWork:
        try:
            return AtWork(entry, how_it_is(self._call(entry, "state")))
        except DoorError:
            return AtWork(entry, _SILENT)

    def _call(self, entry: Entry, name: str, seconds: float = _ANSWER_SECONDS):
        client = self._client(entry, seconds=_ANSWER_SECONDS)
        try:
            return client.call(name, seconds=seconds)
        finally:
            client.close()

    def _show(self, found: list[AtWork]) -> None:
        if found == self._shown:
            return
        self._shown = found
        self.w.at_work_rows.show_projects(found, self.w.open, self.w.shown)
        self.w.at_work.refresh()
        self.w.has_at_work.value = bool(found)

    def _ask_stop(self, project: AtWork) -> None:
        self._asked = project
        busy = "" if project.how == "idle" else " Its agent is not done."
        self.w.stop_text.value = f"Stop {project.entry.folder.name}?{busy}"
        self.w.stop_popup.open = True

    def _answered(self) -> AtWork | None:
        asked, self._asked = self._asked, None
        self.w.stop_popup.open = False
        return asked

    def _stop(self) -> None:
        if (project := self._answered()) is not None:
            self.w.message.value = f"Stopping {project.entry.folder.name}…"
            threading.Thread(target=self._end, args=(project.entry,), name="candide-stop", daemon=True).start()

    def _end(self, entry: Entry) -> None:
        name = entry.folder.name
        try:
            said = "" if self._call(entry, "quit", _STOP_SECONDS) else f"{name} has something to lose: it asks you in its window"
        except Gone:
            said = ""
        except DoorError as error:
            said = f"Cannot stop {name}: {error}"
        self.w.post(lambda: setattr(self.w.message, "value", said))
        self._again.set()
