"""The start window's list of the projects at work in the background: how each one is, and stopping it."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass

import prism

from candide.agents.door import Client, DoorError, Gone
from candide.agents.project_calls import how_it_is
from candide.core.registry import Entry
from candide.ui import panel_icons
from candide.ui.file_icons import FOLDER
from candide.ui.prism_features import prism_has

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


_STOP_TIP = "Stop this project and its agents: you are asked first"


class AtWorkLines:
    """A line for each project: its link opens it, its button stops it. Lines, not a tree: a tree takes its share of
    the window whatever its rows, and these are few.

    simplify: the lines do not scroll; many projects at work push Recent folders down. A PRISM list whose height follows
    its rows (asked of PRISM) is the way out."""

    def __init__(self, window) -> None:
        self._make = window.new_field
        self._places = self._make(prism.list_field([]), "at_work_places")
        self._links: list = []
        self._stops: list = []
        self._stoppable: list = []
        self.projects: list[AtWork] = []
        self.open: Callable[[AtWork], None] = lambda project: None
        self.stop: Callable[[AtWork], None] = lambda project: None

    def show(self, projects: list[AtWork], place: Callable) -> None:
        self.projects = list(projects)
        for at, each in enumerate(self.projects):
            self._line(at)
            self._links[at].text = each.entry.folder.name
            self._links[at].note = f"{each.how}  {place(each.entry.folder.parent)}"
            self._stoppable[at].value = each.how != _SILENT
        if len(self._places.to_list()) != len(self.projects):
            self._places.replace_all([str(at) for at in range(len(self.projects))])

    def shown(self) -> list[tuple[str, str]]:
        """Each line's project and how it is."""
        return [(self._links[at].text, self._links[at].note.partition("  ")[0]) for at in range(len(self.projects))]

    def link(self, at: int):
        return self._links[at]

    def stop_button(self, at: int):
        return self._stops[at]

    def can_stop(self, at: int) -> bool:
        return self._stoppable[at].value

    def _line(self, at: int) -> None:
        if at < len(self._links):
            return
        link = self._make(prism.command_link("", icon=FOLDER), f"at_work_line_{at}")
        stop = self._make(prism.button("Stop", primary=False, tooltip=self._stop_tip(at)), f"at_work_stop_{at}")
        link.observe(lambda _clicks: self._chosen(at, self.open))
        stop.observe(lambda _clicks: self._chosen(at, self.stop))
        self._links.append(link)
        self._stops.append(stop)
        self._stoppable.append(self._make(prism.field(False), f"at_work_stoppable_{at}"))

    def _stop_tip(self, at: int):
        """Read as the pointer rests: a line shows another project after a change. A PRISM 0.1.19 tooltip is fixed."""
        if not prism_has("live_tooltips"):
            return _STOP_TIP
        return lambda: self.stop_tip(at)

    def stop_tip(self, at: int) -> str | None:
        return f"Stop {self.projects[at].entry.folder.name}'s agents: you are asked first" if at < len(self.projects) else None

    def _chosen(self, at: int, act: Callable[[AtWork], None]) -> None:
        if at < len(self.projects):
            act(self.projects[at])

    def build(self, vb) -> None:
        vb.each(self._places, lambda part, at: part.hstack(lambda: (
            part.card(lambda: part.hstack(lambda: (part.widget(self._links[int(at)]), part.widget(self._stops[int(at)], visible=self._stoppable[int(at)])))),
            part.spacer(),
        )))


class AtWorkList:
    """Looks at the projects every few seconds, off the window's thread, until `close`."""

    def __init__(self, window, entries: Callable[[], list[Entry]], client: Callable[..., Client] = Client):
        self.w = window
        self._entries, self._client = entries, client
        self._shown: list[AtWork] = []
        self._asked: AtWork | None = None  # to stop, once the user confirms
        self._again = threading.Event()
        self._closed = False
        self.lines = AtWorkLines(window)
        self.lines.open = lambda project: window.open(project.entry.folder)
        self.lines.stop = self._ask_stop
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
        client = self._client(entry, seconds=seconds)
        try:
            return client.call(name, seconds=seconds)
        finally:
            client.close()

    def _show(self, found: list[AtWork]) -> None:
        if found == self._shown:
            return
        self._shown = found
        self.lines.show(found, self.w.shown)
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
