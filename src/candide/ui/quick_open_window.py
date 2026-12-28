"""The quick-open popup: files, places in them, commands, text, symbols, or whatever a command offers to pick from."""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import threading

from candide.core.place import place_of
from candide.ui import go_to_place
from candide.ui.editor_lsp import answer_of
from candide.ui.menus import is_in_menus
from candide.ui.palette import IN_WORDS, command_query, label, matching as matching_actions, runnable
from candide.ui.project_files import ProjectFiles
from candide.ui.quick_open import displayable, moved, rank
from candide.ui.search import Wanted, find, hit_label, pattern_of, text_query
from candide.ui.symbols import definitions_first, file_query, matching, symbol_label, workspace_query

_LOGGER = logging.getLogger(__name__)
_WAYS = "A file, or file:line. Or start with:\n> actions   @ symbols of this file   # symbols of the project   % text"
_KEYS = "Enter takes the first, or the one the arrows chose"
_PICK = "Type to narrow the list; Enter takes the first, or the one the arrows chose"
_NOTHING = "Nothing matches"
_STARTING = "The language server is still reading the project: what it finds comes here"
_MAYBE_MORE = "The language server is still reading the project: there may be more"
_AGAIN = 1.0  # seconds between two questions to a server that starts


class QuickOpenSide:
    """Held by the window, `w`: its quick_open, quick_query and quick_results fields."""

    def __init__(self, window):
        self.w = window
        self._actions: list = []  # what each row does when chosen
        self._labels: list[str] = []
        # The rows a command offers (a target, a test, a folder) instead of files.
        self.choices: list[tuple[str, object]] | None = None
        self._title = ""  # what is asked, over the rows
        self._menus: dict[str, list[tuple[str, object]]] = {}  # what a right click on some of them offers
        self._menu: dict[str, object] = {}  # the one that is open
        self._search: concurrent.futures.Future | None = None
        self._searcher = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="candide-search"
        )
        self.files = ProjectFiles(window, self._searcher)
        self._lists_files = False
        window.quick_query.observe(lambda _text: self._refresh())
        window.quick_query.on_submit(lambda _text: self.accept())
        window.quick_query.on_key(self._key)
        window.quick_results.observe_click(self.open_row)
        window.quick_menu.on_open(self._right_clicked)
        window.quick_menu.on_choice(self._menu_choice)

    def close(self) -> None:
        self._searcher.shutdown(wait=True, cancel_futures=True)

    def build(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.w.quick_query),
                vb.widget(self.w.quick_hint),
                vb.list(self.w.quick_results, selectable=True),
                vb.context_menu(self.w.quick_menu),
            )
        )

    def show(self, query: str = "") -> None:
        self._open(query, None, "")
        self.files.look(self._refresh_untouched)

    def choose(self, rows: list[tuple[str, object]], title: str = "", menus: dict[str, list[tuple[str, object]]] | None = None) -> None:
        """Picks among `rows`, each a label and what choosing it calls. `title`: what is asked. `menus`: what a right
        click on a row offers, by its label."""
        self._open("", rows, title, menus)

    def _open(self, query: str, choices: list[tuple[str, object]] | None, title: str, menus: dict | None = None) -> None:
        self.choices, self._title, self._menus = choices, title, menus or {}
        self.w.quick_query.value = query
        self._refresh()
        self.w.quick_open.open = True

    def accept(self) -> None:
        """Opens the selected result, or the best one; Enter in the field calls it."""
        selected = self.w.quick_results.selected
        self.open_row(0 if selected is None else selected)

    def open_row(self, index) -> None:
        if index is None or index >= len(self._actions):
            return
        self.w.quick_open.open = False
        self._actions[index]()

    def _right_clicked(self) -> list[str]:
        row = self.w.quick_results.selected
        self._menu = dict(self._menus.get(self._labels[row], [])) if row is not None and row < len(self._labels) else {}
        return list(self._menu)

    def _menu_choice(self, label: str) -> None:
        if (act := self._menu.get(label)) is not None:
            self.w.quick_open.open = False
            act()

    def _key(self, key: str) -> bool:
        row = moved(self.w.quick_results.selected, key, len(self._actions))
        if row is not None:
            self.w.quick_results.selected = row
        return True

    def _refresh(self) -> None:
        query = self.w.quick_query.value
        self._lists_files = False
        if self.choices is not None:
            actions = dict(self.choices)
            labels = rank(list(actions), query, recent=list(actions))  # in the order given, until something is typed
            self._show_rows(labels, [actions[label] for label in labels])
        elif (search := command_query(query)) is not None:
            self._show_commands(search)
        elif (needle := text_query(query)) is not None:
            self._search_text(query, needle)
        elif (needle := file_query(query)) is not None:
            self._symbols_in_file(query, needle)
        elif (needle := workspace_query(query)) is not None:
            self._symbols_in_project(query, needle)
        elif (place := place_of(query)) is not None:
            rows = go_to_place.rows(self.w, query, place)
            self._show_rows([label for label, _go in rows], [go for _label, go in rows])
        else:
            self._lists_files = True
            paths = self.files.ranked(query, self.w._recent)
            self._show_rows(paths, [functools.partial(self.w._see, path) for path in paths])

    def _refresh_untouched(self) -> None:
        """What git ignores is known: the rows change unless the arrows chose one."""
        if self._lists_files and self.w.quick_open.open and self.w.quick_results.selected in (None, 0):
            self._refresh()

    def _show_rows(self, labels: list[str], actions: list, none: str = _NOTHING) -> None:
        self._actions, self._labels = actions, labels
        self.w.quick_hint.value = self._said() if labels else none
        self.w.quick_results.replace_all([displayable(text) for text in labels])
        self.w.quick_results.selected = 0 if labels else None  # what Enter takes

    def _said(self) -> str:
        """Over the rows: what is asked, or how to ask."""
        if self.choices is not None:
            return self._title or _PICK
        return _KEYS if self.w.quick_query.value else _WAYS

    def _show_commands(self, search: str) -> None:
        """The menus' items first, in their words, then what no menu has: the Git pane's, then the commands."""
        others = [info for info in runnable(self.w.core.commands.list()) if not (is_in_menus(info.name) or info.name.startswith("git."))]
        others.sort(key=lambda info: info.name not in IN_WORDS)
        actions = dict([*self.w._menu_bar.actions(), *self.w._own_commands.actions(), *self.w._git.actions(), *(self.w._github.actions() if self.w._github is not None else [])])
        actions |= {label(info, self.w._keys.get(info.name, "")): self.w._command_action(info.name) for info in others}
        labels = matching_actions(list(actions), search)
        self._show_rows(labels, [actions[text] for text in labels])

    def _search_text(self, query: str, needle: str) -> None:
        self._show_rows([], [], none="Searching…")
        if self._search is not None:
            self._search.cancel()  # not started yet: the newer query replaces it
        self._search = self._searcher.submit(lambda: find(self.w._search.texts(), pattern_of(Wanted(needle))))
        self._search.add_done_callback(
            lambda future: self.w._post(lambda: self._searched(query, future))
        )

    def _searched(self, query: str, future) -> None:
        if future.cancelled() or self.w.quick_query.value != query:
            return  # a newer query has its own search
        try:
            hits = future.result()
        except Exception as error:
            _LOGGER.exception("find in files failed")
            self.w.status.value = f"Find in files failed: {error}"
            return
        self._show_rows(
            [hit_label(hit) for hit in hits],
            [functools.partial(self.w._go_to_hit, hit) for hit in hits],
        )

    def _symbols_in_file(self, query: str, needle: str) -> None:
        if self.w._path is None:
            self._show_rows([], [], none="No file is open")
            return
        self.w.core.code_model.document_symbols_async(self.w._path).add_done_callback(
            lambda future: self.w._post(
                lambda: self._symbols_found(query, matching(answer_of(future) or [], needle))
            )
        )

    def _symbols_in_project(self, query: str, needle: str) -> None:
        if not needle.strip():
            self._show_rows([], [], none="Type a part of the symbol's name")
            return
        self.w.core.code_model.workspace_symbols_async(needle.strip()).add_done_callback(
            lambda future: self.w._post(lambda: self._found_in_project(query, answer_of(future) or []))
        )

    def _found_in_project(self, query: str, symbols: list) -> None:
        self._symbols_found(query, definitions_first(symbols, (workspace_query(query) or "").strip()), place=True)
        if self.w.quick_query.value != query or not self.w.core.code_model.settling:
            return
        self.w.quick_hint.value = _MAYBE_MORE if symbols else _STARTING
        if not symbols:
            self._ask_later(query)

    def _ask_later(self, query: str) -> None:
        def ask() -> None:
            if self.w.quick_open.open and self.w.quick_query.value == query:
                self._refresh()

        later = threading.Timer(_AGAIN, lambda: self.w._post(ask))
        later.daemon = True
        later.start()

    def _symbols_found(self, query: str, symbols: list, place: bool = False) -> None:
        if self.w.quick_query.value != query:
            return  # a newer query asked again
        here = self.w._here()
        self._show_rows(
            [symbol_label(symbol, place) for symbol in symbols],
            [functools.partial(self.w._going.jump_to, here, symbol.location, "") for symbol in symbols],
        )
