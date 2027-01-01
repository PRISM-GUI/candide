"""The Search panel: text searched for in the project's files, as it is typed."""

from __future__ import annotations

import concurrent.futures
import functools
import itertools
import logging
import threading
import time

from candide.ui import hints, panel_icons
from candide.ui.clipboard import copy_text
from candide.ui.context_menus import selected_text
from candide.ui.editor_keys import undone_apart
from candide.core.edits import changed_span
from candide.plugins.git_facts import WORDS as NOTE_WORDS
from candide.ui.search import (
    BadPattern,
    Hit,
    Wanted,
    files_in,
    hits_in,
    pattern_of,
    put_back,
    replace_on_disk,
    replaced,
    replacer_of,
    workspace_texts,
)
from candide.ui.search_view import replace_question, summary

PANEL = "search"
LIMIT = 5000  # lines
_SHOW_EVERY = 0.3  # seconds
_LOGGER = logging.getLogger(__name__)


class SearchSide:
    """Held by the window, `w`: its se_* fields."""

    def __init__(self, window):
        self.w = window
        self._stop = threading.Event()  # of the search that runs or waits
        self._worker = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-search-panel")
        window.se_source.open = window._go_to_hit
        window.se_rows.observe_activate(window.se_source.activate)
        for field in (window.se_query, window.se_where, window.se_case, window.se_words, window.se_regex):
            field.observe(lambda _value: self.refresh())
        window.se_query.on_submit(lambda _text: self.refresh())
        self._given: tuple[list[Hit], str] | None = None  # places found otherwise, shown until something is searched for
        self._found_with: Wanted | None = None  # what the rows shown were searched with
        self._forget_replacement()
        window.se_undo.observe(lambda _clicks: self._undo())
        window.se_replace.observe(lambda _clicks: self._ask_replace())
        window.se_replace_with.on_submit(lambda _text: self._ask_replace())
        window.se_replace_yes.observe(lambda _clicks: self._replace())
        window.se_replace_no.observe(lambda _clicks: setattr(window.se_replace_popup, "open", False))
        window.se_replacing.observe(lambda _clicks: setattr(window.se_replace_row, "value", bool(window.se_replacing.checked)))
        window.se_menu.on_open(self._menu)
        window.se_menu.on_choice(self._chosen)
        window.core.panels.add(PANEL, "Search", self.build, area="bottom", icon=panel_icons.SEARCH)

    def close(self) -> None:
        self._stop.set()
        self._worker.shutdown(wait=True, cancel_futures=True)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.se_query), vb.widget(w.se_case), vb.widget(w.se_words), vb.widget(w.se_regex),
                        vb.widget(w.se_replacing), vb.widget(w.se_where), vb.widget(w.se_summary),
                    )
                ),
                vb.visible_if(
                    w.se_replace_row, lambda: vb.hstack(lambda: (
                        vb.widget(w.se_replace_with), vb.widget(w.se_replace),
                        vb.visible_if(w.se_can_undo, lambda: vb.widget(w.se_undo)),
                    ))
                ),
                vb.tree(w.se_rows, detail=False),
                vb.when_empty(w.se_hint),
                vb.context_menu(w.se_menu),
            )
        )

    def build_question(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.widget(w.se_replace_text), vb.hstack(lambda: (vb.spacer(), vb.widget(w.se_replace_no), vb.widget(w.se_replace_yes, focus_on_open=True)))))

    def show(self, where: str | None = None, replacing: bool = False) -> None:
        """The panel, ready to type in. The text selected in the editor is searched for."""
        if text := self._selection():
            self.w.se_query.value = text
        if where is not None:
            self.w.se_where.value = where
        if replacing:
            self.w.se_replacing.checked = self.w.se_replace_row.value = True
        self.w._reveal_panel(PANEL)
        (self.w.se_replace_with if replacing and text else self.w.se_query).focus()

    def show_notes(self) -> None:
        """The TODO, FIXME and HACK notes of the project, a search like another: narrowed, stepped through."""
        w = self.w
        w.se_regex.checked = w.se_words.checked = w.se_case.checked = True
        w.se_where.value = ""
        w.se_query.value = "|".join(NOTE_WORDS)
        self.refresh()  # the words may be there already, with other options
        w._reveal_panel(PANEL)

    def show_places(self, hits: list[Hit], said: str) -> None:
        """Lines found otherwise, the uses of a name: they stay until the next search."""
        self._given = hits, said
        self.w.se_query.value = ""
        self.refresh()

    def _selection(self) -> str:
        document = self.w._documents.get(self.w._path)
        if document is None:
            return ""
        text = selected_text(document.text, document.selection)
        return "" if "\n" in text else text

    def refresh(self) -> None:
        w = self.w
        self._stop.set()  # a newer search takes its place
        wanted = Wanted(w.se_query.value, bool(w.se_case.checked), bool(w.se_words.checked), bool(w.se_regex.checked))
        self._found_with = None
        w.se_hint.value = "" if w.se_query.value or self._given else hints.SEARCH
        try:
            pattern = pattern_of(wanted)
        except BadPattern as error:
            w.se_summary.value = str(error)
            return
        if pattern is None:
            self._show(*(self._given or ([], "")))
            return
        self._given = None
        self._stop = stop = threading.Event()
        where = w.se_where.value
        w.se_summary.value = "Searching\u2026"
        search = w._rings.follow(PANEL, self._worker.submit(self._look, pattern, where, stop))
        search.add_done_callback(lambda future: w._post(functools.partial(self._found, wanted, stop, future)))

    def _look(self, pattern, where: str, stop: threading.Event) -> list[Hit]:
        """On the worker: every hit, those found so far shown now and then."""
        hits: list[Hit] = []
        shown = time.monotonic()
        for path, text in self.texts(where):
            if stop.is_set():
                break
            hits += itertools.islice(hits_in([(path, text)], pattern), LIMIT - len(hits))
            if len(hits) >= LIMIT:
                break
            if hits and time.monotonic() - shown > _SHOW_EVERY:
                self.w._post(functools.partial(self._found_so_far, stop, list(hits)))
                shown = time.monotonic()
        return hits

    def _found_so_far(self, stop: threading.Event, hits: list[Hit]) -> None:
        if not stop.is_set():
            self._show(hits, f"{summary(hits, LIMIT)}, searching\u2026")

    def texts(self, where: str = ""):
        """The texts of the files `where` asks for. Any thread."""
        workspace, git = self.w.core.workspace, self.w._git.git
        ignored = git.ignored() if git is not None else ()
        return workspace_texts(workspace.root, files_in(workspace.files(), where, ignored), self.w.core.documents.texts().get)

    def _found(self, wanted: Wanted, stop: threading.Event, future) -> None:
        if stop.is_set():
            return
        try:
            hits = future.result()
        except BadPattern as error:
            self._show([], str(error))
        except Exception as error:
            _LOGGER.exception("the search failed")
            self._show([], f"The search failed: {error}")
        else:
            self._found_with = wanted
            self._show(hits, summary(hits, LIMIT))

    def _show(self, hits: list[Hit], said: str) -> None:
        w = self.w
        w.se_source.show(hits)
        w.se_rows.refresh()
        w.se_rows.expand_all(w.se_source.files())
        w.se_summary.value = said

    def _ask_replace(self) -> None:
        w, hits = self.w, self.w.se_source.hits()
        if self._found_with is None or not hits:
            w.status.value = "Search for something to replace first"
        elif len(hits) >= LIMIT:
            w.status.value = "Too many places to replace at once: ask for something narrower"
        else:
            w.se_replace_text.value = replace_question(hits, w._documents, self._found_with.needle, w.se_replace_with.value)
            w.se_replace_popup.open = True

    def _replace(self) -> None:
        """In the open files as an edit, one undo step each; in the others on disk."""
        w, wanted = self.w, self._found_with
        w.se_replace_popup.open = False
        if wanted is None:
            return
        self._forget_replacement()
        try:
            pattern, new = pattern_of(wanted), replacer_of(wanted, w.se_replace_with.value)
            lines: dict[str, set[int]] = {}
            for hit in w.se_source.hits():
                lines.setdefault(hit.path, set()).add(hit.line)
            opened = {path: lines.pop(path) for path in list(lines) if path in w._documents}
            count = sum(self._replace_in(path, pattern, asked, new) for path, asked in opened.items())
        except BadPattern as error:
            w.status.value = str(error)
            return
        work = w._rings.follow(PANEL, self._worker.submit(replace_on_disk, w.core.workspace.root, lines, pattern, new))
        work.add_done_callback(lambda future: w._post(functools.partial(self._replaced, count, future)))

    def _replace_in(self, path: str, pattern, lines: set[int], new) -> int:
        document = self.w._documents[path]
        old = document.text
        text, count = replaced(old, pattern, lines, new)
        if (span := changed_span(old, text)) is not None:
            with undone_apart(document):
                document.replace(*span)
            self._edited[path] = document.text
        return count

    def _replaced(self, count: int, future) -> None:
        done = future.result()
        self._written = done.files
        self.w.se_can_undo.value = bool(self._edited or done.files)
        self._say(f"Replaced {count + done.count}", done.failed)

    def _say(self, said: str, left: list[str]) -> None:
        self.w.status.value = f"{said}; left as they were: {', '.join(left)}" if left else said
        self.refresh()

    def _undo(self) -> None:
        """Takes the last replacement back, in the files nobody changed since."""
        w, left = self.w, []
        for path, text in self._edited.items():
            document = w._documents.get(path)
            if document is None or document.text != text or not document.undo():
                left.append(path)
        work = w._rings.follow(PANEL, self._worker.submit(put_back, w.core.workspace.root, self._written))
        work.add_done_callback(
            lambda future: w._post(lambda: self._say("The replacement is undone", left + future.result()))
        )
        self._forget_replacement()

    def _forget_replacement(self) -> None:
        self._edited: dict[str, str] = {}  # the open files' texts just after the replacement
        self._written: dict[str, tuple[bytes, bytes]] = {}
        self.w.se_can_undo.value = False

    def _menu(self) -> list[str] | None:
        return None if self.w.se_rows.selected is None else ["Copy", "Copy all", "-", "Leave out"]

    def _chosen(self, label: str) -> None:
        source, selected = self.w.se_source, self.w.se_rows.selected
        if label == "Copy all":
            copy_text(source.text())
        elif selected is None:
            return
        elif label == "Copy":
            copy_text(source.text_of(selected))
        elif label == "Leave out":
            source.leave_out(selected)
            self.w.se_rows.selected = None
            self.w.se_rows.refresh()
            self.w.se_summary.value = summary(source.hits(), LIMIT)
