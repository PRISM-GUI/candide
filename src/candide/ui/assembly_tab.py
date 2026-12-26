"""The Assembly tab: what the compiler makes of some lines of a C or C++ file (its assembly, the code with its macros replaced, what the
optimizer did and could not do), beside them and kept up to date while the user types. A line chosen on one side lights up the other. A second result, made with other flags or another
compiler, stands beside the first with what differs marked."""

from __future__ import annotations

import concurrent.futures
import os
import shlex
import threading
import time

import prism

from candide.core.assembly import Listing, Place, differences, moved
from candide.core.edits import changed_span
from candide.core.panels import beside, in_one_group
from candide.plugins.assembly import Answer, Asked, NoAssembly, Stop, installed_compilers
from candide.ui.context_menus import selected_lines

ASSEMBLY_KEY = "assembly:"  # its tab among the files; no file in the workspace is named so
AS_PROJECT = "As the project"
PROJECT_COMPILER = "Its compiler"
LEVELS = [AS_PROJECT, "-O0", "-O1", "-O2", "-O3", "-Os", "-Og"]
VIEWS = {"Assembly": "assembly", "Macros replaced": "macros", "Optimizer": "optimizer"}
_COMPILING = "Compiling\u2026"
_PAUSE = 0.6  # seconds without a key before compiling again; as long as the last compile took, when that is more


class _Column:
    """One result, and what it is made with."""

    def __init__(self, window, number: int, level: str):
        def field(name, descriptor):
            return window.new_field(descriptor, f"as_{name}_{number}")

        self.level = field("level", prism.choice(LEVELS, default=level))
        self.compiler = field("compiler", prism.choice([PROJECT_COMPILER], default=PROJECT_COMPILER))
        self.flags = field("flags", prism.text_field("", placeholder="More flags, or a compiler"))
        self.note = field("note", prism.label("", wrap=True))
        self.document = window.new_document("")
        self.listing = Listing()
        self.answer: Answer | None = None  # to the last compile that went well
        self.stop, self.seconds = Stop(), 0.0
        self.made_with = self.choices()

    def choices(self) -> tuple[str | None, str | None]:
        return self.level.value, self.compiler.value

    def asked(self, path: str, text: str, lines: tuple[int, int], function: bool, again: bool, view: str) -> Asked:
        """ValueError when a quote is left open in the flags."""
        more = shlex.split(self.flags.value)
        typed = more.pop(0) if more and not more[0].startswith("-") else ""
        chosen = "" if self.compiler.value in (None, PROJECT_COMPILER) else self.compiler.value
        level = "" if self.level.value in (None, AS_PROJECT) else self.level.value
        return Asked(path, text, *lines, level, view, typed or chosen, tuple(more), function, again=again)

    def show(self, answer: Answer) -> None:
        self.answer = answer
        count = answer.listing.instructions
        made = f"{answer.said} \u00b7 {count} instruction{'' if count == 1 else 's'}" if count else answer.said
        more = f"{answer.listing.left_out} more lines are not shown." if answer.listing.left_out else ""
        self.note.value = "\n".join(filter(None, (made, answer.note, more)))
        self._show_text(answer.listing)

    def show_problem(self, problem: str) -> None:
        """While one types, the text is wrong half of the time: the last good result stays."""
        if self.answer is not None:
            self.note.value = f"{problem.splitlines()[0]}\nThis is what was made before."
        else:
            self.note.value = "" if "\n" in problem else problem
            self._show_text(Listing(problem if "\n" in problem else ""))

    def forget(self) -> None:
        self.answer = None
        self.note.value = _COMPILING
        self._show_text(Listing())

    def _show_text(self, listing: Listing) -> None:
        """What did not change stays where it is in the view."""
        self.listing = listing
        self.document.set_line_changes([])
        span = changed_span(self.document.text, listing.text)
        if span is not None:
            self.document.replace(*span)
        self.document.set_line_notes(list(listing.notes))


class AssemblySide:
    """Held by the window, `w`. UI thread only, but for what a worker runs."""

    def __init__(self, window):
        self.w = window
        self._columns = [_Column(window, 0, AS_PROJECT), _Column(window, 1, "-O2")]
        self._compare = window.new_field(prism.checkbox(False, "Compare", tooltip="Another result beside this one"), "as_compare")
        self._view = window.new_field(
            prism.choice(list(VIEWS), default="Assembly", tooltip="What to show: the instructions, the code once its macros are replaced, or what the optimizer did, could not do, and why"),
            "as_view",
        )
        self._shown_view = "Assembly"
        self._alone = window.new_field(prism.checkbox(True), "as_alone")  # not comparing
        self._sizes = [700.0, 700.0]  # pixels: a pane not shown yet keeps its own
        self._worker = concurrent.futures.ThreadPoolExecutor(4, thread_name_prefix="candide-assembly")
        self._path = ""  # the file shown; empty: none
        self._text = ""  # of that file, when `_lines` were counted
        self._lines, self._function = (1, 1), False
        self._followed: list[object] = []  # the documents whose edits and caret are heard
        self._timer: threading.Timer | None = None
        self._shows = 0  # what an older one still finds is let go
        self._unsubscribe = window.core.workspace.observe(lambda paths: window._post(lambda: self._saved(paths)))
        self._compare.observe(lambda _on: self._compare_changed())
        self._view.observe(lambda _view: self._view_changed())
        for column in self._columns:
            self._wire(column)

    def _wire(self, column: _Column) -> None:
        column.level.observe(lambda _level: self._chosen(column))
        column.compiler.observe(lambda _name: self._chosen(column))
        column.flags.on_submit(lambda _flags: self._compile(column))
        column.document.observe_caret(lambda at: self._row_chosen(column, at[0]))
        column.document.observe_follow(lambda at: self._go_to(column, at[0]))

    def close(self) -> None:
        self._unsubscribe()
        self.leave()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def leave(self) -> None:
        """Its tab was closed: nothing is compiled until lines are asked for."""
        self._shows += 1
        if self._timer is not None:
            self._timer.cancel()
        for column in self._columns:
            column.stop()
        if (document := self._source()) is not None:
            document.set_lit_lines([])
        self._path = ""

    # What is shown

    def show(self) -> None:
        """Of the lines selected, else of the function at the caret."""
        path, document = self.w._path, self.w._documents.get(self.w._path)
        language = self.w.core.languages.for_path(path) if path else None
        if document is None or path in self.w._library or language is None or language.name != "cpp" or self.w.core.assembler is None:
            self.w.status.value = "Open a C or C++ file of the project first"
            return
        self.leave()
        self._path, self._text = path, document.text
        self._lines = selected_lines(document.selection)
        self._function = False
        self._follow(document)
        self._open_beside(path)
        for column in self._columns:
            column.forget()
            self._colour(column)
        start, end = document.selection
        if start == end:
            self._worker.submit(self._find_function, self._shows, path, self._lines[0])
        else:
            self._compile_all()
        self._worker.submit(self._find_compilers, path)

    def _colour(self, column: _Column) -> None:
        name = {"Assembly": "a.s", "Macros replaced": "a.cpp"}.get(self._view.value or "", "")
        column.document.set_language(prism.syntax_for(name) or "" if prism.has_syntax and name else "")

    def _view_changed(self) -> None:
        if self._view.value == self._shown_view:
            return
        self._shown_view = self._view.value
        for column in self._columns:
            column.forget()
            self._colour(column)
        self._compile_all()

    def _open_beside(self, path: str) -> None:
        """The file keeps the keyboard, unless the user put both in one group."""
        w, is_new = self.w, ASSEMBLY_KEY not in self.w.open_files.to_list()
        w._open_tool_tab(ASSEMBLY_KEY)
        if is_new:
            w.layout.value = beside(w.layout.value, path, ASSEMBLY_KEY)
        if not in_one_group(w.layout.value, path, ASSEMBLY_KEY):
            w.current_file.value = path

    def _find_function(self, shows: int, path: str, line: int) -> None:  # worker thread
        try:
            asked = self.w.core.assembler.asked_at(path, line)
        except NoAssembly:
            return  # the file is gone
        self.w._post(lambda: self._function_found(shows, asked))

    def _function_found(self, shows: int, asked: Asked) -> None:
        if shows != self._shows:
            return
        self._lines, self._function = moved((asked.first, asked.last), asked.text, self._text), asked.function
        self._compile_all()

    def _find_compilers(self, path: str) -> None:  # worker thread
        names = [PROJECT_COMPILER, *installed_compilers(path)]
        self.w._post(lambda: [setattr(column.compiler, "options", names) for column in self._columns if column.compiler.options != names])

    def build(self, vb) -> None:
        first, second = self._columns
        vb.split(
            [lambda: self._build_column(vb, first), (self._compare, lambda: self._build_column(vb, second))],
            sizes=self._sizes,
            on_resize=lambda sizes: setattr(self, "_sizes", sizes),
        )

    def _build_column(self, vb, column: _Column) -> None:
        """Beside another, too narrow for all of its fields in one row."""
        is_first = column is self._columns[0]

        def made_with(visible) -> None:
            vb.widget(column.compiler, visible=visible)
            vb.widget(column.flags, visible=visible)

        vb.hstack(lambda: (is_first and vb.widget(self._view), vb.widget(column.level), made_with(self._alone), is_first and vb.widget(self._compare)))
        vb.visible_if(self._compare, lambda: vb.hstack(lambda: made_with(self._compare)))
        vb.widget(column.note)
        vb.code_editor(column.document, read_only=True, minimap=False)

    # Compiling

    def _in_sight(self) -> list[_Column]:
        return self._columns if self._compare.value else self._columns[:1]

    def _compare_changed(self) -> None:
        self._alone.value = not self._compare.value
        if self._compare.value:
            self._compile(self._columns[1])
        else:
            self._columns[1].stop()
            self._columns[0].document.set_line_changes([])

    def _compile_all(self, again: bool = False) -> None:
        """`again`: by itself, not that the user asked."""
        for column in self._in_sight():
            self._compile(column, again)

    def _chosen(self, column: _Column) -> None:
        """A choice is also heard when it gets other options."""
        if column.choices() != column.made_with:
            self._compile(column)

    def _compile(self, column: _Column, again: bool = False) -> None:
        """The compile still running for it ends: its answer is of no use any more."""
        self._worker.submit(column.stop)
        column.stop, column.made_with = Stop(), column.choices()
        if not self._path or column not in self._in_sight():
            return
        try:
            asked = column.asked(self._path, self._text, self._lines, self._function, again, VIEWS[self._view.value or "Assembly"])
        except ValueError as error:
            column.show_problem(f"The flags: {error}")
            return
        self._worker.submit(self._run, column, asked, column.stop)

    def _run(self, column: _Column, asked: Asked, stop: Stop) -> None:  # worker thread
        started = time.monotonic()
        try:
            found = self.w.core.assembler.compile(asked, stop)
        except (NoAssembly, OSError, ValueError) as error:
            found = str(error)
        self.w._post(lambda: self._arrived(column, stop, found, time.monotonic() - started))

    def _arrived(self, column: _Column, stop: Stop, found: Answer | str, seconds: float) -> None:
        if stop.asked or stop is not column.stop:
            return
        column.seconds = seconds
        if isinstance(found, str):
            column.show_problem(found)
        else:
            column.show(found)
        self._light_selected()
        self._mark_differences()

    def _mark_differences(self) -> None:
        one, other = (column.listing for column in self._columns)
        if self._compare.value and all(column.answer for column in self._columns):
            self._worker.submit(lambda: self._differences_found(one, other, differences(one, other)))

    def _differences_found(self, one: Listing, other: Listing, found) -> None:  # worker thread
        def show() -> None:
            if self._compare.value and (one, other) == tuple(column.listing for column in self._columns):
                for column, changes in zip(self._columns, found):
                    column.document.set_line_changes(changes, tint=True)

        self.w._post(show)

    # Following the file

    def _source(self):
        return self.w._documents.get(self._path) if self._path else None

    def _follow(self, document) -> None:
        if not any(document is one for one in self._followed):
            self._followed.append(document)
            document.observe(lambda *_: document is self._source() and self._edited(document))
            document.observe_caret(lambda _at: document is self._source() and self._light_selected())

    def _edited(self, document) -> None:
        text = document.text
        if text == self._text:
            return
        self._lines, self._text = moved(self._lines, self._text, text), text
        if not self._is_header():
            self._compile_soon()

    def _is_header(self) -> bool:
        """Compiled in another file, which reads it from the disk."""
        answer = self._columns[0].answer
        return answer is not None and answer.source != self._path

    def _saved(self, paths: set[str]) -> None:
        if self._path in paths and self._is_header():
            self._compile_all(again=True)

    def _compile_soon(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        pause = max(_PAUSE, *(column.seconds for column in self._in_sight()))
        self._timer = threading.Timer(pause, lambda: self.w._post(lambda: self._compile_all(again=True)))
        self._timer.daemon = True
        self._timer.start()

    # Which line gives which instruction

    def _file(self) -> str:
        return os.path.realpath(self.w.core.workspace.root / self._path)

    def _light_selected(self) -> None:
        """What the lines selected in the file give, or the caret's."""
        document = self._source()
        if document is not None:
            first, last = selected_lines(document.selection)
            document.set_lit_lines([])
            self._light_rows({(self._file(), line) for line in range(first, last + 1)})

    def _row_chosen(self, column: _Column, row: int) -> None:
        document, place = self._source(), _place_at(column.listing, row)
        if document is None:
            return
        self._light_rows({place} - {None}, but=column)
        is_here = place is not None and place[0] == self._file()
        _light(document, [place[1] - 1] if is_here else [])
        if place is not None and not is_here:
            self.w.status.value = f"From {place[0]}:{place[1]} (Ctrl+click opens it)"

    def _light_rows(self, places: set[Place], but: _Column | None = None) -> None:
        for column in self._in_sight():
            rows = [row for row, place in enumerate(column.listing.places) if place in places]
            _light(column.document, rows, scroll=column is not but)

    def _go_to(self, column: _Column, row: int) -> None:
        place = _place_at(column.listing, row)
        if place is not None:
            root = os.path.realpath(self.w.core.workspace.root)
            inside = place[0].startswith(root + os.sep)
            self.w._go_to_line(os.path.relpath(place[0], root).replace(os.sep, "/") if inside else place[0], place[1] - 1)


def _place_at(listing: Listing, row: int) -> Place | None:
    return listing.places[row] if row < len(listing.places) else None


def _light(document, rows: list[int], scroll: bool = True) -> None:
    document.set_lit_lines(rows)
    if scroll and rows:
        first, count = document.visible_lines
        if not any(first <= row < first + count for row in rows):
            document.scroll_to_line(rows[0])
