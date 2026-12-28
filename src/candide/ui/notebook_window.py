"""The tabs of Jupyter notebooks: one cell above another, each edited in its place, its results below it."""

from __future__ import annotations

import concurrent.futures
import hashlib
import itertools
import logging
import pathlib
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import prism
from prism import icons

from candide.core import notebook as nb
from candide.core.code_model import TextEdit
from candide.core.conflicts import Conflict, find
from candide.core.files import read_regular, write_bytes_atomic
from candide.core.facts import Fact
from candide.core.notebook import is_notebook
from candide.core.location import Location, byte_to_utf16, utf16_to_byte
from candide.core.notebook_code import Code, code_name, code_of, edits_in_cells, ipython_lines, notebook_of, problems_in_cells
from candide.core.notebook_merge import Kept, side_taken, take_side
from candide.core.imports_read import imported
from candide.core.kernelspecs import Kernelspec
from candide.core.notebook_kernel import Kernel
from candide.core.notebook_session import Session
from candide.core.trust import Trust
from candide.ui import notebook_kernels, panel_icons
from candide.ui.at_caret import AtCaret
from candide.ui.block_pictures import BlockPictures
from candide.ui.cell_looks import CellLooks
from candide.ui.cell_results import cell_of
from candide.ui.cells_as_one import CellsAsOne
from candide.ui.diagnostic_hover import diagnostic_rows, hover_text
from candide.ui.editor_lsp import answer_of, line_of, location_at
from candide.ui.notebook_cells import Acts, CellView, Look
from candide.ui.notebook_kernels import state_of
from candide.ui.rename import word_at

_LOGGER = logging.getLogger(__name__)
_SOON = 0.12  # seconds: what comes within them is drawn once
_MOST_DELETED = 50
EDIT = "Edit"
# Of the chosen cell, small, in its corner: what each does (a label of the menu, but EDIT), its icon and its words.
_TOOLS = (
    ("Run Cell", panel_icons.RUN, "Run this cell (Ctrl+Enter); Shift+Enter also goes to the next one"),
    ("Interrupt", panel_icons.STOP, "Stop what runs"),
    (EDIT, icons.edit, "Edit this text (or double-click it, or Enter)"),
    ("Show Text", icons.check, "Show it as it reads (Shift+Enter)"),
    ("Move Cell Up", icons.arrow_up, "Move this cell up"),
    ("Move Cell Down", icons.arrow_down, "Move this cell down"),
    ("Insert Cell Below", icons.add, "A new cell below"),
    ("Delete Cell", icons.trash, "Delete this cell (Undo Delete Cell, in the right-click menu, brings it back)"),
)
_TOOLS_OF = {"code": ("Run Cell",), "running": ("Interrupt",), "reading": (EDIT,), "editing": ("Show Text",)}
_KIND_WORDS = {"code": "code", "markdown": "text", "raw": "raw text"}


@dataclass
class _Tab:
    path: str
    names: object  # of the views, from the top
    about: object
    state: object
    note: object
    note_there: object
    other_side: object  # takes it, for what both sides of a merge changed
    may_take: object
    show_failed: object  # goes to the cell that stopped the run, when another is chosen
    failed_there: object
    find: object
    find_there: object
    found: object
    tools: dict[str, object]  # the buttons of the chosen cell, by what they do
    book: nb.Notebook | None = None  # None: not read, or closed since
    session: Session | None = None
    chosen: dict | None = None
    digest: str = ""  # of the file as last read or written
    views: dict[int, CellView] = field(default_factory=dict)  # by the cell's identity
    deleted: list[tuple[int, dict]] = field(default_factory=list)
    wanted: list[dict] = field(default_factory=list)  # the cells last asked to run
    picked: bool = False  # `kernel` is the user's choice: else the notebook's
    kernel: Kernelspec | None = None  # None: the project's Python
    at_hand: bool = False  # the user ran the cells and has typed nothing since
    profiled: tuple[dict, pathlib.Path] | None = None  # the cell being profiled, and where the kernel writes it
    asked: object = None  # the question the keyboard went to
    gave: int = 0
    drawing: bool = False
    edits: int = 0  # so far
    brought: nb.Notebook | None = None  # edits that were not saved, once the file is read
    last_found: tuple[int, int, int, int, int] = (-1, 0, 0, 0, 0)  # cell, document, line, its first and last byte

    @property
    def view(self) -> CellView:
        """The chosen cell's."""
        return self.views[id(self.chosen)]

    def in_order(self) -> list[CellView]:
        return [self.views[id(cell)] for cell in self.book.cells]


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
        self._views: dict[str, CellView] = {}
        self._spare: list[CellView] = []  # their cells are gone
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-notebook")  # one: saves stay in order
        self._pictures = BlockPictures(window)
        self._stopped = False
        self._kernels: list[Kernelspec] = []
        self._place = AtCaret(window.core.code_model, window._post)
        self._deaf = window.core.facts.observe(lambda path: window._post(lambda: self._facts_changed(path)), kinds=("cell_diagnostic",))
        self._actions: dict[str, Callable[[_Tab], None]] = {
            "Run Cell": self._run_chosen,
            "Run Cell and Go Down": self._run_and_go_down,
            "Run Cells Above": lambda tab: self._run_by_hand(tab, tab.book.cells[: tab.book.index(tab.chosen)]),
            "Run All Cells": lambda tab: self._run_by_hand(tab, tab.book.cells),
            "Profile Cell": self._profile,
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
        self._keys: dict[str, Callable[[_Tab], None]] = {
            "Shift+Enter": self._run_and_go_down,
            "F12": lambda _tab: self.go_to_definition(),
            "Ctrl+F": self._open_find,
            "Cmd+F": self._open_find,
            "F3": lambda tab: self._find(tab, 1),
            "Shift+F3": lambda tab: self._find(tab, -1),
        }
        window.notebook_cell_menu.on_choice(self.act)

    # What it looks like

    def build_tab(self, vb, path: str) -> None:
        tab = self._tabs[path]
        vb.vstack(
            lambda: (
                vb.visible_if(tab.note_there, lambda: vb.widget(tab.note)),
                vb.visible_if(tab.may_take, lambda: vb.hstack(lambda: (vb.widget(tab.other_side), vb.spacer()))),
                vb.hstack(lambda: (vb.widget(tab.about), vb.spacer(), vb.widget(tab.state), vb.visible_if(tab.failed_there, lambda: vb.widget(tab.show_failed)))),
                vb.visible_if(tab.find_there, lambda: vb.hstack(lambda: (vb.widget(tab.find), vb.widget(tab.found)))),
                vb.vstack(lambda: self._build_cells(vb, tab)),
            )
        )

    def _build_cells(self, vb, tab: _Tab) -> None:
        cells = lambda: vb.each(tab.names, lambda part, name: self._views[name].build(part))
        vb.scroll(cells, scrollbar="always")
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
            self._look_for_kernels()
            self._submit(self._read, path, then=lambda done: self._opened(tab, done, focus))
        elif focus:
            tab.view.enter()
        return path

    def go_to_line(self, path: str, line: int) -> None:
        """A line of an open notebook's file: its cell."""
        tab = self._tabs[path]
        self._submit(self._place_in, path, line, then=lambda done: self._go_to_place(tab, done))

    def _place_in(self, path: str, line: int) -> tuple[int, int | None] | None:
        return nb.place_of(read_regular(self._file(path), nb.MOST_BYTES, allow_symlink=False).decode(errors="replace"), line)

    def _go_to_place(self, tab: _Tab, done: concurrent.futures.Future) -> None:
        place = done.result() if done.exception() is None else None
        if tab.book is not None and place is not None and place[0] < len(tab.book.cells):
            self._go_to_source(tab, tab.book.cells[place[0]], place[1])

    def place(self) -> tuple[str, int, int, int] | None:
        """Of the caret in the notebook in front: its path, the cell from 1, the line and the character."""
        tab = self.shown()
        if tab is None or tab.book is None or tab.chosen is None:
            return None
        line, byte = tab.view.code.caret
        return tab.path, tab.book.index(tab.chosen) + 1, line, byte_to_utf16(line_of(tab.view.code.text, line), byte)

    def go_to_cell(self, path: str, at: int, line: int, character: int = 0) -> None:
        tab = self.read_tab(path)
        if tab is not None and at < len(tab.book.cells):
            self._go_to_source(tab, tab.book.cells[at], line, character)

    def go_to_number(self, path: str, number: int, line: int) -> None:
        """To a line of the cell that has this number now."""
        tab = self.read_tab(path)
        cell = next((cell for cell in tab.book.cells if cell.get("execution_count") == number), None) if tab is not None else None
        if cell is None:
            self.w.status.value = f"No cell of {path} is In[{number}] any more" if tab is not None else f"{path} is not open"
        else:
            self.go_to_cell(path, tab.book.index(cell), line)

    def _go_to_source(self, tab: _Tab, cell: dict, line: int | None, character: int = 0) -> None:
        self._go_to(tab, cell)
        if line is not None and tab.view.editing.value:
            tab.view.code.jump_to(line, utf16_to_byte(line_of(tab.view.code.text, line), character))

    def _key(self, path: str) -> str:
        return self._file(path).relative_to(self._root).as_posix()

    def _make_tab(self, path: str) -> _Tab:
        self._made += 1
        make = lambda what, made: self.w.new_field(made, f"notebook_{self._made}_{what}")
        tab = _Tab(
            path,
            make("cells", prism.list_field([])),
            *(make(what, prism.label("")) for what in ("about", "state")),
            make("note", prism.label("", wrap=True)),
            make("note_there", prism.field(False)),
            make("other_side", prism.button("Take the Other Side", primary=False, tooltip="Of what both sides changed beside the text of the cells. The cells stay as they are")),
            make("may_take", prism.field(False)),
            make("show_failed", prism.button("Show It", primary=False, flat=True, tooltip="Goes to the cell that failed")),
            make("failed_there", prism.field(False)),
            make("find", prism.text_field("", placeholder="Find in the notebook")),
            make("find_there", prism.field(False)),
            make("found", prism.label("")),
            {act: make(f"tool{at}", prism.button(icon, flat=True, tooltip=words)) for at, (act, icon, words) in enumerate(_TOOLS)},
        )
        tab.about.value = "Reading\u2026"
        tab.find.on_submit(lambda *_: self._find(tab, 1))
        tab.other_side.observe(lambda _clicks: self._take_other_side(tab))
        tab.show_failed.observe(lambda _clicks: self._show_failed(tab))
        for act, tool in tab.tools.items():
            tool.observe(lambda _clicks, act=act: self._use_tool(tab, act))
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
        if tab.brought is not None:
            self._bring(tab, tab.brought)
        self.w._current_changed(self.w.current_file.value)
        if focus:
            tab.view.enter()

    def _open_as_text(self, path: str, error: Exception, focus: bool) -> None:
        w = self.w
        del self._tabs[path]
        front = w.current_file.value == path
        if path in (names := w.open_files.to_list()):
            w.open_files.erase(names.index(path))
        self._as_text.add(path)  # closing the tab forgot it
        w._open(path, recent=False, focus=focus and front)
        if path in w._documents:  # else the status bar says already why it cannot be shown
            reason = getattr(error, "strerror", None) or error
            w._post(lambda: setattr(w.status, "value", f"{path} opens as text: {reason}"))

    def open_again(self, path: str) -> None:
        """As cells, a file that was open as text because it could not be read."""
        if path in self._as_text and path in (names := self.w.open_files.to_list()):
            self.w.open_files.erase(names.index(path))
        self._as_text.discard(path)
        self.w._open(path)

    def _show_book(self, tab: _Tab, book: nb.Notebook, digest: str) -> None:
        at = tab.book.index(tab.chosen) if tab.book is not None and tab.chosen is not None else 0
        if not book.cells:
            book.cells.append(nb.new_cell(book))
        tab.book, tab.digest, tab.deleted, tab.wanted = book, digest, [], []
        if tab.session is None:
            tab.session = Session(lambda hear: self._start_kernel(tab, hear), self.w._post, lambda: self._session_changed(tab))
        tab.chosen = book.cells[min(at or 0, len(book.cells) - 1)]
        self._draw(tab)

    def edits_of(self, path: str) -> int | None:
        """How often it was changed; any thread."""
        tab = self.read_tab(path)
        return tab.edits if tab is not None else None

    def frozen(self, path: str) -> nb.Notebook | None:
        tab = self.read_tab(path)
        return tab.book.frozen() if tab is not None else None

    @staticmethod
    def data_of(book: nb.Notebook | None) -> bytes | None:
        """Any thread."""
        return nb.write(book) if book is not None else None

    def bring_back(self, path: str, data: bytes) -> None:
        """Edits that were not saved, over the notebook as its file has it. ValueError when they are no notebook."""
        book = nb.read(data)
        path = self.open(path, focus=False)
        tab = self._tabs[path]
        if tab.book is None:
            tab.brought = book
        else:
            self._bring(tab, book)

    def _bring(self, tab: _Tab, book: nb.Notebook) -> None:
        self._show_book(tab, book, tab.digest)
        tab.brought = None
        self._touched(tab)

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
        self.w._kept.saved(tab.path)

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
        self.w._looks.forget(code_name(tab.path))
        self.w.core.documents.close(code_name(tab.path))
        self._list_problems(tab, [])
        self._spare += tab.views.values()
        tab.book, tab.chosen, tab.views = None, None, {}
        tab.names.replace_all([])

    def moved(self, old: str, new: str) -> None:
        """The file has another name now, and its tab with it."""
        tab = self._tabs.pop(old)
        self.w._looks.forget(code_name(old))
        self.w.core.documents.close(code_name(old))
        self._list_problems(tab, [])
        tab.path = new
        self._tabs[new] = tab
        if tab.book is not None:
            self._tell_code(tab)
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
        self._deaf()
        self._place.left()
        for tab in self._tabs.values():
            if tab.session is not None:
                tab.session.stop()
        self._pictures.close()
        self._worker.shutdown(wait=True)  # a save begun is finished

    def _submit(self, call: Callable, *args, then: Callable[[concurrent.futures.Future], None]) -> None:
        if not self._stopped:
            self._worker.submit(call, *args).add_done_callback(lambda done: self.w._post(lambda: then(done)))

    # The cells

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
        there = {id(cell) for cell in tab.book.cells}
        self._spare += [view for cell, view in tab.views.items() if cell not in there]
        tab.views = {cell: view for cell, view in tab.views.items() if cell in there}
        states = self._states(tab)
        for cell in tab.book.cells:
            look = self._look(tab, cell, states.get(id(cell), ""))
            if id(cell) in tab.views:
                tab.views[id(cell)].show(look)
            else:
                self._give_view(tab, cell, look)
        if (names := [view.name for view in tab.in_order()]) != tab.names.to_list():
            tab.names.replace_all(names)
        self._tell_code(tab)
        self._tell(tab)

    def _give_view(self, tab: _Tab, cell: dict, look: Look) -> None:
        view = self._spare.pop() if self._spare else self._make_view()
        tab.views[id(cell)] = view
        view.take(cell, look, editing=not nb.source_of(cell).strip() or bool(find(nb.source_of(cell))))

    def _make_view(self) -> CellView:
        acts = Acts(
            chosen=self._chosen_in,
            typed=self._typed,
            moved=self._moved,
            pressed=self._pressed,
            edit=self._edit_text,
            pressed_in=self._pressed_in,
            build_tools=self._build_tools,
            show_page=lambda view, block, page: self._pictures.show(self._tab_of(view).path, block, page),
            open_place=self._open_place,
            bases=lambda view: [self._file(self._tab_of(view).path).parent, self._root],
            complete=self._complete,
            completed=self._completed,
            about=self._about,
            hover=self._hover,
            answer=self._answer,
            ask_agent=self._ask_agent,
        )
        view = CellView(self.w, f"cell{len(self._views)}", acts)
        self._views[view.name] = view
        return view

    def _look(self, tab: _Tab, cell: dict, state: str = "") -> Look:
        question = tab.session.question if cell is tab.session.running else None
        about = {"note": self._said_by_git(tab, cell.get("id")), "may_ask": self.w._git.may_ask_agent(tab.path)}
        return Look(tab.book.language, self._markdown, state, chosen=cell is tab.chosen, question=question, **about)

    def _said_by_git(self, tab: _Tab, cell: object = "") -> str:
        """Of a cell by its name, else of the notebook."""
        return self.w._git.said_beside(tab.path, tab.book).get(cell, "") if isinstance(cell, str) else ""

    def _sides_taken(self, tab: _Tab) -> list[tuple[Kept, int]]:
        """Of what both sides of a merge changed beside the cells' text: whose it has now, 0 or 1."""
        sides = ((kept, side_taken(tab.book, kept)) for kept in self.w._git.beside(tab.path))
        return [(kept, side) for kept, side in sides if side is not None]

    def _take_other_side(self, tab: _Tab) -> None:
        """The second one's, or back to the first's when it is all there."""
        if tab.book is None or not (taken := self._sides_taken(tab)):
            return
        side, before = (0 if all(side for _kept, side in taken) else 1), self._kernel_of(tab)
        for kept, _side in taken:
            take_side(tab.book, kept, side)
        tab.picked = tab.picked and not any(kept.what == "kernel" for kept, _side in taken)
        if self._kernel_of(tab) != before:
            tab.session.stop()
        self._touched(tab)
        self.w._menu_bar.refresh()
        self._session_changed(tab)

    def show_again(self, path: str) -> None:
        if (tab := self.read_tab(path)) is not None:
            self._draw(tab)

    def _ask_agent(self, view: CellView, conflict: Conflict) -> None:
        if (tab := self._tab_of(view)) is not None:
            number, name = tab.book.index(view.cell) + 1, view.cell.get("id")
            self.w._git.conflicts.ask_about_cell(tab.path, (number, name if isinstance(name, str) else ""), view.code.text, conflict)

    def _states(self, tab: _Tab) -> dict[int, str]:
        running = {} if tab.session.running is None else {id(tab.session.running): "running"}
        return {id(cell): "waiting" for cell in tab.session.waiting} | running

    def _tab_of(self, view: CellView) -> _Tab | None:
        """None for a view that is not in use."""
        return next((tab for tab in self._tabs.values() if tab.views.get(id(view.cell)) is view), None)

    def draw_again(self) -> None:
        """The window became light, or dark."""
        for path, tab in self._tabs.items():
            self._pictures.draw_again(path, [block for view in tab.views.values() for block in view.results.blocks.values()])

    def _open_place(self, view: CellView, target: str, said: str) -> None:
        """That an error names: a line of a cell, or of a file."""
        if (place := cell_of(target)) is not None and (tab := self._tab_of(view)) is not None:
            self.go_to_number(tab.path, *place)
        else:
            self.w._open_link(target, said)

    def _chosen_in(self, view: CellView) -> None:
        """The keyboard came to it."""
        if (tab := self._tab_of(view)) is not None:
            self._choose(tab, view.cell)

    def _choose(self, tab: _Tab, cell: dict) -> None:
        if cell is tab.chosen:
            return
        before, tab.chosen = tab.chosen, cell
        if id(before) in tab.views:
            tab.views[id(before)].code.end_call_hint()
        states = self._states(tab)
        for each in (before, cell):
            if (view := tab.views.get(id(each))) is not None:
                view.show(self._look(tab, each, states.get(id(each), "")))
        self._tell(tab)

    def _go_to(self, tab: _Tab, cell: dict, from_below: bool = False) -> None:
        """The cells are drawn first: it may be a new one."""
        tab.chosen = cell
        self._draw(tab)
        tab.view.enter(from_below)

    def _pressed_in(self, view: CellView, clicks: int) -> None:
        """With the mouse, on its text or beside: beside it, the keyboard comes to the cell too."""
        tab = self._tab_of(view)
        if tab is None or tab.book is None:
            return
        if view.cell is not tab.chosen:
            self._choose(tab, view.cell)
            view.take_keyboard()
        if clicks == 2 and view.is_text and not view.editing.value:
            self._edit_text(view)

    def _build_tools(self, view: CellView, vb, state: str) -> None:
        """In the corner of the chosen cell."""
        if (tab := self._tab_of(view)) is not None:
            shown = [tab.tools[act] for act in (*_TOOLS_OF.get(state, ()), "Move Cell Up", "Move Cell Down", "Insert Cell Below", "Delete Cell")]
            vb.card(lambda: vb.hstack(*shown))

    def _use_tool(self, tab: _Tab, act: str) -> None:
        if tab.book is None:
            return
        if act == EDIT:
            self._edit_text(tab.view)
            return
        self._actions["Run Cell" if act == "Show Text" else act](tab)
        tab.view.take_keyboard()

    def _edit_text(self, view: CellView) -> None:
        if (tab := self._tab_of(view)) is not None:
            self._choose(tab, view.cell)
            view.edit(self._look(tab, view.cell))

    # What the language server knows of a cell's code

    def _complete(self, view: CellView, line: int, byte: int) -> list:
        code, tab = self._told_code(view), self._tab_of(view)
        own = self.w._snippets.offered(tab.book.language, view.code, line, byte) if tab is not None and tab.book is not None else []
        known = [*own, *(self.w._lsp.completions(code[0], view.code, code[1] + line, byte) if code else [])]
        return self.w._kernel_names.with_those_of(tab.session, known, view.code, view.code.text, line, byte) if tab is not None and not view.is_text else known

    def _completed(self, view: CellView, item: tuple) -> None:
        tab = self._tab_of(view)
        if tab is not None and tab.book is not None:
            self.w._imports.taken(code_name(tab.path), item, lambda: code_of(tab.book.cells).text, self.edit_cells)

    def _about(self, view: CellView, item: tuple) -> str:
        code = self._told_code(view)
        return self.w._lsp.about(code[0], view.code, item) if code else ""

    def _hover(self, view: CellView, line: int, byte: int) -> str | None:
        code = self._told_code(view)
        said = self.w._lsp.hover(code[0], view.code, code[1] + line, byte) if code else None
        return hover_text(diagnostic_rows(view.problems), line, byte_to_utf16(line_of(view.code.text, line), byte), said)

    def go_to_definition(self) -> bool:
        """Of the name at the caret, when a notebook is in front."""
        if (here := self.place_in_code()) is not None:
            asked = self.w.core.code_model.definition_async(here)
            asked.add_done_callback(lambda future: self.w._post(lambda: self._show_definition(here, answer_of(future) or [])))
        return self.shown() is not None

    def name_at_caret(self) -> tuple[Location, str] | None:
        """For a language server: where it is in the cells' code, and the word, "" between two."""
        tab = self.shown()
        code = self._told_code(tab.view) if tab is not None and tab.book is not None else None
        if code is None:
            return None
        name, first = code
        line, byte = tab.view.code.caret
        return location_at(name, self.w.core.documents.get(name).text, first + line, byte), word_at(line_of(tab.view.code.text, line), byte)

    def place_in_code(self) -> Location | None:
        """Of the caret, when a notebook is in front."""
        at = self.name_at_caret()
        return at[0] if at is not None else None

    def edit_cells(self, edits: list[TextEdit]) -> list[TextEdit]:
        """What a language server changes in the cells of open notebooks; what it changes elsewhere is given back."""
        tabs = self._read_as_code()
        for name, tab in tabs.items():
            inside = edits_in_cells([edit for edit in edits if edit.path == name], code_of(tab.book.cells).first_lines)
            for cell, own in inside.items():
                if cell in tab.views:
                    tab.views[cell].edit_code(own)
        return [edit for edit in edits if edit.path not in tabs]

    def not_read(self, word: str) -> int:
        """Lines of the notebook in front that have it and are IPython's, not Python."""
        tab = self.shown()
        return ipython_lines(tab.book.cells, word) if tab is not None and tab.book is not None else 0

    def _show_definition(self, here: Location, found: list[Location]) -> None:
        in_the_cells = [place for place in found if place.path == here.path]
        self.w._going.jump_to(here, next(iter(in_the_cells or found), None), "No definition found")

    def go_to_code(self, place: Location) -> bool:
        """To a place of the cells' code; whether it is one."""
        if (path := notebook_of(place.path)) is None:
            return False
        self.w._open(path)
        if (at := self._in_cell(place)) is not None:
            tab, cell, line = at
            self._go_to_source(tab, cell, line, place.range.start.character)
        return True

    def _in_cell(self, place: Location) -> tuple[_Tab, dict, int] | None:
        """The cell of an open notebook that a place of its code is in, and the line there."""
        tab = self._read_as_code().get(place.path)
        first_lines = code_of(tab.book.cells).first_lines if tab is not None else {}
        line = place.range.start.line
        cells = [cell for cell in tab.book.cells if first_lines.get(id(cell), line + 1) <= line] if tab is not None else []
        return (tab, cells[-1], line - first_lines[id(cells[-1])]) if cells else None

    def _read_as_code(self) -> dict[str, _Tab]:
        """The open notebooks whose cells a language server has, by the name it knows their code by."""
        return {code_name(path): tab for path, tab in self._tabs.items() if tab.book is not None and tab.book.language == "python"}

    def once(self, places: list) -> list:
        """Places or changes without those in the file of an open notebook: the server has its cells too, as they are now."""
        shown = {tab.path for tab in self._read_as_code().values()}
        return [place for place in places if getattr(place, "path", "") not in shown]

    def said_of(self, place: Location) -> str | None:
        """For a list: the cell, the line and its text; None for what is no cell's code."""
        if (at := self._in_cell(place)) is None:
            return None
        tab, cell, line = at
        return f"{tab.path}, cell {tab.book.index(cell) + 1}:{line + 1}  {line_of(nb.source_of(cell), line).strip()}"

    def _moved(self, view: CellView) -> None:
        tab = self._tab_of(view)
        if tab is not None and view.cell is tab.chosen:
            self.w._post(lambda: self._look_at_caret(tab))  # once the edit that moved it is told

    def _look_at_caret(self, tab: _Tab) -> None:
        if (cells := self._cells_as_one(tab)) is not None:
            self._place.moved(code_name(tab.path), cells)

    def say_call(self) -> bool:
        """Of the notebook in front. False when the caret is in no call."""
        tab = self.shown()
        cells = self._cells_as_one(tab) if tab is not None else None
        return cells is not None and self._place.say_call(code_name(tab.path), cells)

    def _cells_as_one(self, tab: _Tab) -> CellsAsOne | None:
        """None while a text is the chosen cell."""
        code = self._tell_code(tab) if tab.book is not None and tab.chosen["cell_type"] == "code" else None
        if code is None or any(cell not in tab.views for cell in code.first_lines):
            return None
        return CellsAsOne(code.text, {first: tab.views[cell].code for cell, first in code.first_lines.items()}, code.first_lines[id(tab.chosen)])

    def _told_code(self, view: CellView) -> tuple[str, int] | None:
        """The name the language server has the notebook's code under, as it is now, and the cell's first line in it."""
        tab = self._tab_of(view)
        code = self._tell_code(tab) if tab is not None and view.cell["cell_type"] == "code" else None
        return None if code is None else (code_name(tab.path), code.first_lines[id(view.cell)])

    def _tell_code(self, tab: _Tab) -> Code | None:
        """To the language server: the cells' code as it is now."""
        if tab.book.language != "python":
            self.w.core.documents.close(code_name(tab.path))
            return None
        documents, name, code = self.w.core.documents, code_name(tab.path), code_of(tab.book.cells)
        known = documents.get(name)
        if known is None:
            documents.open_text(name, "python", code.text)
            self._look_again(tab, after=0.0)
        elif known.text != code.text:
            self.w._lsp.forget()
            documents.change(name, code.text)
            self._look_again(tab)
        return code

    def settings_changed(self) -> None:
        for tab in self._tabs.values():
            for view in tab.views.values():
                view.follow_settings()
            self._look_again(tab, after=0.0)

    def _look_again(self, tab: _Tab, after: float | None = None) -> None:
        """What the language server knows of the code may have changed."""
        if tab.book is not None and self.w.core.documents.get(code_name(tab.path)) is not None:
            self.w._looks.look(code_name(tab.path), CellLooks(lambda: self._code_cells(tab)), self.w.core.settings.current.code_hints, after)

    def _code_cells(self, tab: _Tab) -> list[tuple[int, object]]:
        """The first line of each in the code, and what shows it. Empty while the server knows another text than theirs."""
        code = code_of(tab.book.cells) if tab.book is not None else None
        known = self.w.core.documents.get(code_name(tab.path))
        if code is None or known is None or known.text != code.text:
            return []
        return [(first, tab.views[cell].code) for cell, first in code.first_lines.items() if cell in tab.views]

    def _facts_changed(self, path: str) -> None:
        tab = next((tab for tab in self._tabs.values() if code_name(tab.path) == path and tab.book is not None), None)
        if tab is None or self._stopped:
            return
        problems = problems_in_cells(self.w.core.facts.of(path, "cell_diagnostic"), code_of(tab.book.cells).first_lines)
        for cell, found in problems.items():
            if cell in tab.views:
                tab.views[cell].show_problems(found)
        self._look_again(tab)
        self._list_problems(tab, [
            replace(each, location=Location(tab.path, each.location.range), data={**(each.data or {}), "cell": number})
            for number, cell in enumerate(tab.book.cells, 1) for each in problems.get(id(cell), ())
        ])

    def _list_problems(self, tab: _Tab, problems: list[Fact]) -> None:
        self.w.problems_source.set_file(tab.path, problems)
        self.w._marks.show_problems()

    def _pressed(self, view: CellView, doc, key: str) -> bool:
        """A key in a cell that is not its editor's."""
        tab = self._tab_of(view)
        if tab is None:
            return False
        if (act := self._keys.get(key)) is not None:
            self._choose(tab, view.cell)
            act(tab)
            return True
        if key == "Enter" and view.is_text and not view.editing.value:
            self._edit_text(view)
            return True
        if key == "Esc" and tab.find_there.value:
            tab.find_there.value = False
            return True
        if key == "Esc" and view.is_text and view.editing.value and nb.source_of(view.cell).strip():
            view.read(self._look(tab, view.cell, ""))
            view.enter()
            return True
        return key in ("Up", "Down") and view.leaves(doc, key) and self._step(tab, view, doc, key)

    def _step(self, tab: _Tab, view: CellView, doc, key: str) -> bool:
        """To the cell above or below; from its results up to its code."""
        up = key == "Up"
        if up and doc is not view.docs()[0]:
            view.enter(from_below=True)
            return True
        at = tab.book.index(view.cell) + (-1 if up else 1)
        if not 0 <= at < len(tab.book.cells):
            return False
        self._go_to(tab, tab.book.cells[at], from_below=up)
        return True

    # Finding in all the cells

    def _open_find(self, tab: _Tab) -> None:
        tab.find_there.value = True
        tab.find.focus()

    def _find(self, tab: _Tab, by: int) -> None:
        """The next place, or the one before, from the caret; the first again after the last."""
        words = tab.find.value
        if tab.book is None or not words:
            return
        places = [(cell, *place) for cell, view in enumerate(tab.in_order()) for place in _places(view, words)]
        tab.found.value = "Not found" if not places else ""
        if not places:
            return
        here = self._caret_place(tab)
        later = [place for place in places if (place > here if by > 0 else place < here)]
        place = (later or places)[0 if by > 0 else -1]
        cell, at, line, begin, end = place
        tab.found.value = f"{places.index(place) + 1} of {len(places)}"
        self._choose(tab, tab.book.cells[cell])
        doc = tab.view.docs()[at]
        doc.set_caret(line, begin)
        doc.set_caret(line, end, extend=True)
        doc.focus()
        tab.last_found = place

    def _caret_place(self, tab: _Tab) -> tuple[int, int, int, int, int]:
        """Where the last one was found, while its cell is still the chosen one."""
        at = tab.book.index(tab.chosen)
        return tab.last_found if tab.last_found[0] == at else (at, -1, 0, 0, 0)

    def _tell(self, tab: _Tab) -> None:
        session, at = tab.session, tab.book.index(tab.chosen)
        kind = tab.chosen["cell_type"]
        tab.about.value = f"Cell {(at or 0) + 1} of {len(tab.book.cells)}, {_KIND_WORDS.get(kind, kind)}"
        kernel = self._kernel_of(tab)
        state = state_of(session, kernel.title if kernel is not None else tab.book.language[:20].capitalize())
        failed = tab.book.index(session.failed) if session.failed is not tab.chosen else None
        tab.state.value = state if failed is None else f"{state}: cell {failed + 1} failed"
        tab.failed_there.value = failed is not None
        note = f"The project's Python has no {session.missing}, which running a notebook needs." if session.missing else session.trouble
        beside = self._sides_taken(tab)
        by_git = self._said_by_git(tab) or ("both sides changed more than the text of a cell: its title says what was kept" if beside else "")
        tab.may_take.value = bool(beside)
        note = "\n".join(filter(None, [by_git[:1].upper() + by_git[1:], note]))
        tab.note.value = note
        tab.note_there.value = bool(note)

    def _show_failed(self, tab: _Tab) -> None:
        if tab.book is not None and tab.book.index(tab.session.failed) is not None:
            self._go_to(tab, tab.session.failed)

    def _typed(self, view: CellView) -> None:
        if (tab := self._tab_of(view)) is not None:
            nb.set_source(view.cell, view.code.text)
            tab.at_hand = False
            self._touched(tab)
            self.w._suggestions.typed(tab.path, view.code, lambda: "" if view.is_text else self._code_above(tab, view))

    def _code_above(self, tab: _Tab, view: CellView) -> str:
        """That of the cells before it."""
        cells = tab.book.cells if tab.book is not None else []
        return code_of(itertools.takewhile(lambda cell: cell is not view.cell, cells)).text

    def _touched(self, tab: _Tab) -> None:
        tab.edits += 1
        self.w._modified.add(tab.path)
        if self.w.current_file.value == tab.path:
            self.w._refresh_status()
        self._draw_soon(tab)

    # What the menu does

    def session_of(self, path: str) -> Session | None:
        return self._tabs[path].session if path in self._tabs else None

    def shown(self) -> _Tab | None:
        """The notebook in front."""
        return self.read_tab(self.w.current_file.value)

    def act(self, label: str) -> None:
        if (tab := self.shown()) is None:
            return
        if label in self._actions:
            self._actions[label](tab)
        elif label in (kernels := notebook_kernels.by_label(self._kernels)):
            self._pick_kernel(tab, kernels[label])

    def _run_chosen(self, tab: _Tab) -> None:
        """Of a text: it shows as it reads."""
        tab.view.read(self._look(tab, tab.chosen))
        if tab.chosen["cell_type"] == "code":
            self._run_by_hand(tab, [tab.chosen])

    def _profile(self, tab: _Tab) -> None:
        """Runs the chosen cell, in its kernel, and shows where its time went."""
        why = self._cannot_run(tab) or self._cannot_profile(tab)
        if why:
            self.w.status.value = why
            return
        cell = tab.chosen
        self._submit(self.w.core.profiler.for_cell, then=lambda done: self._run_profiled(tab, cell, done))

    def _cannot_profile(self, tab: _Tab) -> str:
        if tab.chosen["cell_type"] != "code":
            return "Choose a cell with code to profile it"
        if self._kernel_of(tab) is not None:
            return "Only the kernel of the project's Python can be profiled"
        if tab.profiled is not None or tab.session.waits(tab.chosen):
            return "This cell runs already" if tab.profiled is None else "A cell is being profiled"
        return ""

    def _run_profiled(self, tab: _Tab, cell: dict, done: concurrent.futures.Future) -> None:
        if done.exception() is not None:
            self.w.status.value = f"Not profiled: {done.exception()}"
        elif tab.book is not None and not self._cannot_profile(tab):
            tab.wanted, tab.at_hand = [cell], True
            tab.profiled = (cell, done.result())
            tab.session.profile(cell, str(done.result()))

    def _read_profile(self, tab: _Tab) -> None:
        """Once the cell has run, however it ended."""
        cell, out = tab.profiled
        if tab.session.waits(cell):
            return
        tab.profiled = None
        name = f"Cell {cell['execution_count'] or ''}".strip() + f" of {tab.path}"
        self._submit(self.w.core.profiler.cell, out, name, tab.path, then=self._told_profile)

    def _told_profile(self, done: concurrent.futures.Future) -> None:
        self.w.status.value = str(done.exception() or done.result())

    def _run_by_hand(self, tab: _Tab, cells: list[dict]) -> None:
        tab.at_hand = True
        self.run(tab, cells)

    def _run_and_go_down(self, tab: _Tab) -> None:
        self._run_chosen(tab)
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
            view = tab.views[id(cell)] = tab.views.pop(id(old))
            view.take(cell, self._look(tab, cell), editing=old is tab.chosen)
        if old is tab.chosen:
            tab.chosen = cell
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
        if tab.book.language != "python" and self._kernel_of(tab) is None:
            self._look_for_kernels()  # it may have been installed since
            return notebook_kernels.why_none(tab.book.language, self._kernels)
        return ""

    # Its kernel

    def _look_for_kernels(self) -> None:
        self._submit(notebook_kernels.look, self._root, then=self._kernels_found)

    def _kernels_found(self, done: concurrent.futures.Future) -> None:
        self._kernels = done.result() if done.exception() is None else []
        self.w._menu_bar.refresh()
        if (tab := self.shown()) is not None:
            self._tell(tab)

    def _kernel_of(self, tab: _Tab) -> Kernelspec | None:
        return tab.kernel if tab.picked else notebook_kernels.asked_by(tab.book, self._kernels)

    def kernel_items(self) -> list[dict]:
        """Of the menu, for the notebook in front."""
        if (tab := self.shown()) is None:
            return []
        current = self._kernel_of(tab)
        there = current is not None or tab.book.language == "python"
        kernels = notebook_kernels.by_label(self._kernels)
        return [{"text": "Kernel", "items": [{"text": label, "checked": there and spec == current} for label, spec in kernels.items()]}]

    def _pick_kernel(self, tab: _Tab, spec: Kernelspec | None) -> None:
        if tab.picked and tab.kernel == spec:
            return
        same = self._kernel_of(tab) == spec
        tab.picked, tab.kernel = True, spec
        if not same:
            tab.session.stop()
        if notebook_kernels.write_choice(tab.book, spec):
            self._touched(tab)
        self.w._menu_bar.refresh()
        self._session_changed(tab)

    def _restart(self, tab: _Tab) -> None:
        if why := self._cannot_run(tab):
            self.w.status.value = why
        else:
            tab.session.restart()

    def _start_kernel(self, tab: _Tab, hear: Callable[[dict], None]) -> Kernel:
        return notebook_kernels.start(self.w.core, self._file(tab.path).parent, hear, self._kernel_of(tab))

    def _imports(self, tab: _Tab) -> tuple[str, ...]:
        return imported((code_of([cell]).text for cell in tab.book.cells), [self._file(tab.path).parent])

    def _session_changed(self, tab: _Tab) -> None:
        if tab.book is None or self._stopped:
            return
        self.w._memory.changed(tab.path)
        if tab.session.gave != tab.gave:
            tab.gave = tab.session.gave
            self._touched(tab)
        if tab.profiled is not None:
            self._read_profile(tab)
        if tab.session.missing and tab.wanted and self.w._python is not None:
            wanted, tab.wanted = tab.wanted, []
            package = "ipykernel" if self._kernel_of(tab) is None else "jupyter_client"
            self.w._python.offer_package(package, lambda: self.run(tab, wanted))
        elif tab.session.not_found and tab.wanted and self.w._python is not None and self._kernel_of(tab) is None:
            modules, tab.session.not_found, cells = tab.session.not_found, (), tab.wanted
            self.w._python.lacks("This needs", modules, lambda: self.run(tab, cells), lambda: (self._restart(tab), self.run(tab, cells)), lambda: self._imports(tab))
        self._tell(tab)
        if tab.session.question is not tab.asked:
            self._ask(tab)
        else:
            self._draw_soon(tab)

    def _ask(self, tab: _Tab) -> None:
        """The keyboard goes to the answer when the user ran the cell, and is not typing somewhere else in the notebook."""
        tab.asked = tab.session.question
        self._draw(tab)
        if tab.asked is not None and tab.at_hand and self.shown() is tab and id(tab.session.running) in tab.views:
            tab.views[id(tab.session.running)].results.focus_answer()

    def _answer(self, view: CellView, text: str) -> None:
        tab = self._tab_of(view)
        if tab is not None and view.cell is tab.session.running and tab.session.question is not None:
            tab.session.answer(text)
            if tab.at_hand:
                tab.view.code.focus()


def _places(view: CellView, words: str) -> list[tuple[int, int, int, int]]:
    """Where the words are in what a cell shows: document, line, first and last byte."""
    looked_for = re.compile(re.escape(words), re.IGNORECASE)
    return [
        (at, number, *(len(line[:column].encode()) for column in found.span()))
        for at, doc in enumerate(view.docs())
        for number, line in enumerate(doc.text.split("\n"))
        for found in looked_for.finditer(line)
    ]


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
