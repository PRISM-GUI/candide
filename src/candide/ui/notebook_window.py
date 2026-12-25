"""The tabs of Jupyter notebooks: the whole notebook as a page, and under it the editor of the chosen cell.

simplify: one editor for the chosen cell, below. An editor in the place of each cell needs of PRISM's Python package a
scroll area and a code editor as tall as its text."""

from __future__ import annotations

import bisect
import concurrent.futures
import hashlib
import logging
import os
import pathlib
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

import prism

from candide.core import notebook as nb
from candide.core import page_pictures
from candide.core.files import read_regular, write_bytes_atomic
from candide.core.notebook_kernel import HELPER, Kernel
from candide.core.notebook_session import Session
from candide.core.trust import Trust
from candide.core.workspace import project_python
from candide.plugins.run import python_env
from candide.ui import notebook_page
from candide.ui.github_window import open_web
from candide.ui.new_project import _field
from candide.ui.terminal_window import project_environment

_LOGGER = logging.getLogger(__name__)
_SOON = 0.12  # seconds: what comes within them is drawn once
_MOST_DELETED = 50
_MOST_PICTURES = 200
_KIND_WORDS = {"code": "code", "markdown": "text", "raw": "raw text"}


def is_notebook(path: str) -> bool:
    return path.lower().endswith(".ipynb")


def kernel_command(root: pathlib.Path) -> list[str]:
    return [str(project_python(root)), "-I", str(HELPER)]


@dataclass
class _Tab:
    path: str
    secret: str
    page: object
    code: object
    about: object
    state: object
    note: object
    note_there: object
    book: nb.Notebook | None = None  # None: not read, or closed since
    session: Session | None = None
    chosen: dict | None = None
    digest: str = ""  # of the file as last read or written
    headers: dict[int, int] = field(default_factory=dict)  # a cell's place -> its line in the page
    as_source: set[str] = field(default_factory=set)  # texts that would hide the cells after them
    pictures: dict[str, object] = field(default_factory=dict)  # those the page has
    deleted: list[tuple[int, dict]] = field(default_factory=list)
    wanted: list[dict] = field(default_factory=list)  # the cells last asked to run
    gave: int = 0
    drawing: bool = False
    loading: bool = False
    sizes: list[float] = field(default_factory=lambda: [70.0, 30.0])


class NotebookSide:
    """Held by the window, `w`. Its thread only."""

    def __init__(self, window, markdown: str):
        """`markdown`: the name of its colours in an editor."""
        self.w = window
        self._markdown = markdown
        self._root = window.core.workspace.root
        self._tabs: dict[str, _Tab] = {}
        self._as_text: set[str] = set()  # open, and no notebooks for all their name says
        self._made = 0
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-notebook")  # one: saves stay in order
        self._painter = concurrent.futures.ThreadPoolExecutor(2, thread_name_prefix="candide-notebook-pictures")
        self._stopped = False
        self._actions: dict[str, Callable[[_Tab], None]] = {
            "Run Cell": lambda tab: self.run(tab, [tab.chosen]),
            "Run Cell and Go Down": self._run_and_go_down,
            "Run All Cells": lambda tab: self.run(tab, tab.book.cells),
            "Insert Cell Above": lambda tab: self._insert(tab, 0),
            "Insert Cell Below": lambda tab: self._insert(tab, 1),
            "Move Cell Up": lambda tab: self._move(tab, -1),
            "Move Cell Down": lambda tab: self._move(tab, 1),
            "Change to Text": lambda tab: self._change_kind(tab, "markdown"),
            "Change to Code": lambda tab: self._change_kind(tab, "code"),
            "Delete Cell": self._delete,
            "Undo Delete Cell": self._undelete,
            "Interrupt": lambda tab: tab.session.interrupt(),
            "Restart Kernel": self._restart,
            "Clear All Results": self._clear,
        }
        for menu in (window.notebook_menu, window.notebook_cell_menu):
            menu.on_choice(self.act)

    # What it looks like

    def build_tab(self, vb, path: str) -> None:
        tab = self._tabs[path]
        vb.vstack(
            lambda: (
                vb.visible_if(tab.note_there, lambda: vb.widget(tab.note)),
                vb.split(
                    [lambda: self._build_page(vb, tab), lambda: self._build_cell(vb, tab)],
                    sizes=tab.sizes,
                    on_resize=lambda sizes: setattr(tab, "sizes", list(sizes)),
                    vertical=True,
                ),
            )
        )

    def _build_page(self, vb, tab: _Tab) -> None:
        vb.text_editor(tab.page, read_only=True)
        vb.context_menu(self.w.notebook_cell_menu)

    def _build_cell(self, vb, tab: _Tab) -> None:
        vb.hstack(lambda: (vb.widget(tab.about), vb.spacer(), vb.widget(tab.state)))
        vb.code_editor(tab.code, minimap=False)
        vb.context_menu(self.w.notebook_cell_menu)

    # Opening, saving and closing

    def takes(self, path: str) -> bool:
        return prism.has_markdown and is_notebook(path) and self._key(path) not in self._as_text

    def named(self, path: str) -> str | None:
        """A notebook of the project as its tab is named; None when there is none."""
        try:
            key = self._key(path)
        except OSError:
            return None
        return key if is_notebook(key) and (self._root / key).is_file() else None

    def read_tab(self, path: str) -> _Tab | None:
        """The notebook of this name once it is read."""
        tab = self._tabs.get(path)
        return tab if tab is not None and tab.book is not None else None

    def has(self, path: str) -> bool:
        return path in self._tabs

    def open(self, path: str, focus: bool = True) -> str:
        """A file of the project; its name there."""
        path = self._key(path)
        tab = self._tabs.get(path) or self._make_tab(path)
        self.w._open_tool_tab(path)
        if tab.book is None:
            self._submit(self._read, path, then=lambda done: self._opened(tab, done, focus))
        elif focus:
            tab.code.focus()
        return path

    def _key(self, path: str) -> str:
        return self._file(path).relative_to(self._root).as_posix()

    def _make_tab(self, path: str) -> _Tab:
        self._made += 1
        make = lambda what, made: _field(self.w, made, f"notebook_{self._made}_{what}")
        tab = _Tab(
            path,
            f"nb-{secrets.token_hex(16)}",
            self.w.new_document("Reading\u2026"),
            self.w.new_document(""),
            *(make(what, prism.label("")) for what in ("about", "state")),
            make("note", prism.label("", wrap=True)),
            make("note_there", prism.field(False)),
        )
        tab.code.set_close_pairs(self.w.core.settings.current.close_pairs)
        tab.page.set_link_click(lambda target: self._follow(tab, target))
        tab.page.observe_caret(lambda at: self._pointed(tab, at[0]))
        tab.code.observe(lambda *_: self._typed(tab))
        self._tabs[path] = tab
        return tab

    def _read(self, path: str) -> tuple[nb.Notebook, str]:
        data = read_regular(self._file(path), nb.MOST_BYTES, allow_symlink=False)
        return nb.read(data), _digest(data)

    def _file(self, path: str) -> pathlib.Path:
        """OSError for a link that leads out of the project."""
        file = (self._root / path).resolve()
        if not file.is_relative_to(self._root):
            raise OSError("it is a link to a file outside the project")
        return file

    def _opened(self, tab: _Tab, done: concurrent.futures.Future, focus: bool) -> None:
        if self._tabs.get(tab.path) is not tab or tab.book is not None:
            return
        try:
            book, digest = done.result()
        except (OSError, ValueError) as error:
            self._open_as_text(tab.path, error, focus)
            return
        self._show_book(tab, book, digest)
        self.w._current_changed(self.w.current_file.value)
        if focus:
            tab.code.focus()

    def _open_as_text(self, path: str, error: Exception, focus: bool) -> None:
        w = self.w
        self._as_text.add(path)
        del self._tabs[path]
        front = w.current_file.value == path
        if path in (names := w.open_files.to_list()):
            w.open_files.erase(names.index(path))
        self._as_text.add(path)  # closing the tab forgot it
        w._open(path, recent=False, focus=focus and front)
        if path in w._documents:  # else the status bar says already why it cannot be shown
            reason = getattr(error, "strerror", None) or error
            w._post(lambda: setattr(w.status, "value", f"{path} opens as text: {reason}"))

    def _show_book(self, tab: _Tab, book: nb.Notebook, digest: str) -> None:
        at = tab.book.index(tab.chosen) if tab.book is not None and tab.chosen is not None else 0
        if not book.cells:
            book.cells.append(nb.new_cell(book))
        tab.book, tab.digest, tab.deleted, tab.wanted = book, digest, [], []
        if tab.session is None:
            tab.session = Session(lambda hear: self._start_kernel(tab, hear), self.w._post, lambda: self._session_changed(tab))
        self._choose(tab, book.cells[min(at or 0, len(book.cells) - 1)])
        self._draw(tab)

    def save(self, path: str) -> bool:
        """Whether it is a notebook's; it is written in the background."""
        tab = self._tabs.get(path)
        if tab is None or tab.book is None:
            return False
        self.w._modified.discard(path)
        self.w._refresh_status()
        self._submit(self._write, tab, tab.book.frozen(), then=lambda done: self._saved(tab, done))
        return True

    def write(self, path: str) -> None:
        """Before the window closes: waited for, after the saves already begun. OSError when it cannot be written."""
        self._worker.submit(self._write, self._tabs[path], self._tabs[path].book).result()
        self.w._modified.discard(path)

    def _write(self, tab: _Tab, book: nb.Notebook) -> None:
        data, file = nb.write(book), self._file(tab.path)
        permissions = file.stat().st_mode & 0o777 if file.exists() else 0o644
        tab.digest = _digest(data)  # before the watcher sees the file
        write_bytes_atomic(file, data, permissions)

    def _saved(self, tab: _Tab, done: concurrent.futures.Future) -> None:
        if (error := done.exception()) is not None:
            self.w._modified.add(tab.path)
            self.w._refresh_status()
            self.w.status.value = f"cannot save {tab.path}: {getattr(error, 'strerror', None) or error}"

    def files_changed(self, paths: set[str]) -> None:
        for tab in [tab for path, tab in self._tabs.items() if path in paths and tab.book is not None]:
            self._submit(self._read, tab.path, then=lambda done, tab=tab: self._read_again(tab, done))

    def _read_again(self, tab: _Tab, done: concurrent.futures.Future) -> None:
        if done.exception() is not None or tab.book is None:
            return  # gone, or being written: what is shown stays
        book, digest = done.result()
        if digest == tab.digest:
            return
        if tab.path in self.w._modified or tab.session.busy:
            self.w.status.value = f"{tab.path} changed on the disk too: saving writes over that"
            return
        self._show_book(tab, book, digest)

    def tabs_closed(self, names: set[str]) -> set[str]:
        self._as_text &= names
        for path, tab in self._tabs.items():
            if path not in names and tab.book is not None:
                self._closed(tab)
        return names - self._tabs.keys()

    def _closed(self, tab: _Tab) -> None:
        if tab.path in self.w._modified or tab.session.alive:
            kept = " and ".join(["unsaved edits"] * (tab.path in self.w._modified) + ["a kernel"] * tab.session.alive)
            self.w._post(lambda: setattr(self.w.status, "value", f"{tab.path} is closed with {kept}: open it again to find them"))
            return
        tab.book = tab.chosen = None
        tab.pictures = {}
        tab.page.set_text("")

    def moved(self, old: str, new: str) -> None:
        """The file has another name now, and its tab with it."""
        tab = self._tabs.pop(old)
        tab.path = new
        self._tabs[new] = tab
        if old in self.w._modified:
            self.w._modified.discard(old)
            self.w._modified.add(new)
        if old in (names := self.w.open_files.to_list()):
            self.w._open_tool_tab(new)
            self.w.open_files.erase(names.index(old))

    def paths(self) -> list[str]:
        return list(self._tabs)

    def running(self) -> list[str]:
        return [path for path, tab in self._tabs.items() if tab.session is not None and tab.session.busy]

    @property
    def busy(self) -> bool:
        return bool(self.running())

    def close(self) -> None:
        self._stopped = True
        for tab in self._tabs.values():
            if tab.session is not None:
                tab.session.stop()
        self._painter.shutdown(wait=False, cancel_futures=True)
        self._worker.shutdown(wait=True)  # a save begun is finished

    def _submit(self, call: Callable, *args, then: Callable[[concurrent.futures.Future], None]) -> None:
        if not self._stopped:
            self._worker.submit(call, *args).add_done_callback(lambda done: self.w._post(lambda: then(done)))

    # The page and the chosen cell

    def _draw_soon(self, tab: _Tab) -> None:
        if tab.drawing:
            return
        tab.drawing = True
        timer = threading.Timer(_SOON, lambda: self.w._post(lambda: self._draw(tab)))
        timer.daemon = True
        timer.start()

    def _draw(self, tab: _Tab) -> None:
        tab.drawing = False
        if tab.book is None or self._stopped:
            return
        cells = tab.book.cells
        page = self._readable_page(tab, cells)
        self._load_pictures(tab, page)
        self._mark_chosen(tab)
        self._tell(tab)

    def _readable_page(self, tab: _Tab, cells: list[dict]) -> notebook_page.Page:
        """A text cell that hides the cells after it is shown as it is written."""
        for _again in range(3):
            page = self._page(tab, cells)
            hiding = notebook_page.swallowing(cells, tab.headers) if len(tab.headers) < len(cells) else ()
            if not hiding:
                return page
            tab.as_source |= {nb.source_of(cells[at]) for at in hiding}
        tab.as_source |= {nb.source_of(cell) for cell in cells if cell["cell_type"] == "markdown"}
        return self._page(tab, cells)

    def _page(self, tab: _Tab, cells: list[dict]) -> notebook_page.Page:
        """simplify: all of it again at each change. Draw the changed cells alone once a long notebook makes typing lag."""
        as_source = {at for at, cell in enumerate(cells) if nb.source_of(cell) in tab.as_source} if tab.as_source else ()
        page = notebook_page.page_of(cells, tab.book.language, tab.secret, self._states(tab), as_source)
        tab.page.set_text(page.text, markdown=True)
        tab.headers = notebook_page.headers(tab.page.text, tab.page.spans, tab.secret)
        return page

    def _states(self, tab: _Tab) -> dict[int, str]:
        waiting = {tab.book.index(cell): "waiting" for cell in tab.session.waiting}
        running = {} if tab.session.running is None else {tab.book.index(tab.session.running): "running"}
        return {at: state for at, state in (waiting | running).items() if at is not None}

    def _load_pictures(self, tab: _Tab, page: notebook_page.Page) -> None:
        named = {address: None for address in tab.page.images() if not address.startswith("nb-") and not page_pictures.is_web(address)}
        wanted = dict([*page.pictures.items(), *named.items()][:_MOST_PICTURES])
        for address in tab.pictures.keys() - wanted.keys():
            tab.page.set_image(address, None)
        new = {address: picture for address, picture in wanted.items() if address not in tab.pictures}
        tab.pictures = wanted
        for address, picture in new.items():
            self._painter.submit(self._give_picture, tab, address, picture)

    def _give_picture(self, tab: _Tab, address: str, picture: notebook_page.Picture | None) -> None:
        try:
            if picture is None:
                image = page_pictures.load(address, self._root / tab.path, self._root)
            else:
                image = page_pictures.image_of(picture.content())
            if not self._stopped:
                tab.page.set_image(address, image.data, image.scale)
        except (OSError, ValueError) as error:  # its words show
            _LOGGER.info("no picture for %s in %s: %s", address, tab.path, error)

    def _follow(self, tab: _Tab, target: str) -> None:
        at = notebook_page.cell_at(target, tab.secret)
        if at is None:
            open_web(target)
        elif tab.book is not None and at < len(tab.book.cells):
            self._choose(tab, tab.book.cells[at])
            tab.code.focus()

    def _pointed(self, tab: _Tab, line: int) -> None:
        """The caret came to a line of the page: its cell is the chosen one."""
        places = sorted(tab.headers.items(), key=lambda found: found[1])
        at = bisect.bisect_right([line for _cell, line in places], line) - 1
        if tab.book is not None and 0 <= at and places[at][0] < len(tab.book.cells):
            self._choose(tab, tab.book.cells[places[at][0]])

    def _choose(self, tab: _Tab, cell: dict) -> None:
        if cell is tab.chosen:
            return
        tab.chosen = cell
        self._load_code(tab)
        self._mark_chosen(tab)
        self._tell(tab)

    def _load_code(self, tab: _Tab) -> None:
        tab.loading = True
        try:
            tab.code.set_text(nb.source_of(tab.chosen))
        finally:
            tab.loading = False
        kind = tab.chosen["cell_type"]
        tab.code.set_language(tab.book.language if kind == "code" else self._markdown if kind == "markdown" else "")

    def _go_to(self, tab: _Tab, cell: dict) -> None:
        """The page is drawn first: the cell may be a new one."""
        self._choose(tab, cell)
        self._draw(tab)
        if (line := tab.headers.get(tab.book.index(cell))) is not None:
            tab.page.jump_to(line, 0)
        tab.code.focus()

    def _mark_chosen(self, tab: _Tab) -> None:
        at = tab.book.index(tab.chosen)
        first = tab.headers.get(at)
        tab.page.set_line_changes([(first, 1, "modified")] if first is not None else [], tint=True)

    def _tell(self, tab: _Tab) -> None:
        session, at = tab.session, tab.book.index(tab.chosen)
        kind = tab.chosen["cell_type"]
        tab.about.value = f"Cell {(at or 0) + 1} of {len(tab.book.cells)}, {_KIND_WORDS.get(kind, kind)}"
        tab.state.value = _state_of(session, tab.book.language)
        note = f"The project's Python has no {session.missing}, which running a notebook needs." if session.missing else session.trouble
        tab.note.value = note
        tab.note_there.value = bool(note)

    def _typed(self, tab: _Tab) -> None:
        if tab.loading or tab.chosen is None:
            return
        nb.set_source(tab.chosen, tab.code.text)
        self._touched(tab)

    def _touched(self, tab: _Tab) -> None:
        self.w._modified.add(tab.path)
        if self.w.current_file.value == tab.path:
            self.w._refresh_status()
        self._draw_soon(tab)

    # What the menu does

    def shown(self) -> _Tab | None:
        """The notebook in front."""
        return self.read_tab(self.w.current_file.value)

    def act(self, label: str) -> None:
        if (tab := self.shown()) is not None:
            self._actions[label](tab)

    def _run_and_go_down(self, tab: _Tab) -> None:
        self.run(tab, [tab.chosen])
        at = tab.book.index(tab.chosen)
        if at + 1 == len(tab.book.cells):
            self._insert(tab, 1)
        else:
            self._go_to(tab, tab.book.cells[at + 1])

    def _insert(self, tab: _Tab, below: int) -> None:
        cell = nb.new_cell(tab.book)
        self.add(tab, tab.book.index(tab.chosen) + below, cell)
        self._go_to(tab, cell)

    def _move(self, tab: _Tab, by: int) -> None:
        cells, at = tab.book.cells, tab.book.index(tab.chosen)
        if 0 <= at + by < len(cells):
            cells.insert(at + by, cells.pop(at))
            self._touched(tab)
            self._go_to(tab, tab.chosen)

    def _change_kind(self, tab: _Tab, kind: str) -> None:
        if tab.chosen["cell_type"] != kind:
            self.replace(tab, tab.book.index(tab.chosen), nb.source_of(tab.chosen), kind)
            self._go_to(tab, tab.chosen)

    def _delete(self, tab: _Tab) -> None:
        self.remove(tab, tab.book.index(tab.chosen))
        self._go_to(tab, tab.chosen)

    def _undelete(self, tab: _Tab) -> None:
        if tab.deleted:
            at, cell = tab.deleted.pop()
            self.add(tab, min(at, len(tab.book.cells)), cell)
            self._go_to(tab, cell)

    def _clear(self, tab: _Tab) -> None:
        for cell in tab.book.cells:
            if cell["cell_type"] == "code" and cell is not tab.session.running:
                cell["outputs"], cell["execution_count"] = [], None
        self._touched(tab)

    # Changes of the cells: the page and the editor follow, the keyboard stays where it is

    def add(self, tab: _Tab, at: int, cell: dict) -> None:
        tab.book.cells.insert(at, cell)
        self._touched(tab)

    def remove(self, tab: _Tab, at: int) -> None:
        cells = tab.book.cells
        cell = cells.pop(at)
        tab.session.forget(cell)
        tab.deleted = [*tab.deleted, (at, cell)][-_MOST_DELETED:]
        if not cells:
            cells.append(nb.new_cell(tab.book))
        if cell is tab.chosen:
            self._choose(tab, cells[min(at, len(cells) - 1)])
        self._touched(tab)

    def replace(self, tab: _Tab, at: int, source: str, kind: str) -> None:
        old = tab.book.cells[at]
        cell = old if kind == old["cell_type"] else nb.of_kind(old, kind)
        nb.set_source(cell, source)
        if cell is not old:
            tab.session.forget(old)
            tab.book.cells[at] = cell
        if old is tab.chosen:
            tab.chosen = cell
            self._load_code(tab)
        self._touched(tab)

    # Running

    def run(self, tab: _Tab, cells: list[dict]) -> str:
        """Why nothing runs, or empty."""
        if (why := self._cannot_run(tab)):
            self.w.status.value = why
            return why
        tab.wanted = list(cells)
        tab.session.run(tab.wanted)
        return ""

    def _cannot_run(self, tab: _Tab) -> str:
        if not Trust().trusts(self._root):
            self.w._git.ask_trust()
            return "A notebook runs programs: trust this folder first"
        if tab.book.language != "python":
            return f"Candide runs Python notebooks only: this one is in {tab.book.language[:20]}"
        return ""

    def _restart(self, tab: _Tab) -> None:
        if why := self._cannot_run(tab):
            self.w.status.value = why
        else:
            tab.session.restart()

    def _start_kernel(self, tab: _Tab, hear: Callable[[dict], None]) -> Kernel:
        environment = {**python_env(self.w.core), **project_environment(project_python(self._root), os.environ)}
        return Kernel(kernel_command(self._root), self._file(tab.path).parent, hear, environment)

    def _session_changed(self, tab: _Tab) -> None:
        if tab.book is None or self._stopped:
            return
        if tab.session.gave != tab.gave:
            tab.gave = tab.session.gave
            self._touched(tab)
        if tab.session.missing and tab.wanted and self.w._python is not None:
            wanted, tab.wanted = tab.wanted, []
            self.w._python.offer_package("ipykernel", lambda: self.run(tab, wanted))
        self._tell(tab)
        self._draw_soon(tab)


def _state_of(session: Session, language: str) -> str:
    language = language[:20].capitalize()
    if not session.alive:
        return f"{language}, not started"
    if not session.ready:
        return f"{language}, starting"
    if session.running is None:
        return f"{language}, idle"
    return f"{language}, running" + (f", {len(session.waiting)} waiting" if session.waiting else "")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
