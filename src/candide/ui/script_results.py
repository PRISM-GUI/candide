"""A Python script run piece by piece in a kernel, the pieces its `# %%` lines make, and their results beside it. The Console panel is one
more of them, with no file: only lines tried."""

from __future__ import annotations

import concurrent.futures
import pathlib
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import prism
from prism import icons

from candide.core import notebook as nb
from candide.core.imports_read import imported
from candide.core.kept_results import KeptResults, KeptRun
from candide.core.notebook_session import Session
from candide.core.script_notebook import page_of
from candide.core.script_cells import Piece, Sent, as_sent, piece_at, pieces, same_pieces
from candide.core.trust import Trust
from candide.ui import notebook_kernels, notebook_page, panel_icons
from candide.ui.block_pictures import BlockPictures
from candide.ui.cell_results import Calls, CellResults, cell_of
from candide.ui.console import History
from candide.ui.context_menus import selected_lines
from candide.ui.editor_lsp import line_of
from candide.ui.notebook_kernels import state_of
from candide.ui.script_debug import CellDebugging

RUN, RUN_ABOVE, DEBUG = "Run Cell", "Run Above", "Debug Cell"  # the words above a piece
_SOON = 0.12  # seconds: what comes within them is drawn once
_AFTER_TYPING = 0.4
CONSOLE = "console:"  # the Console panel's path; no file in the workspace is named so
_MOST_TRIES = 60  # lines tried, whose results stay in sight
_NO_PIECES = "Write a line \"# %%\" above a part of the script to run it alone, or select lines and run them"
_HIDE = "Hide"
_TOOLS = (
    ("Interrupt", panel_icons.STOP, "Stop what runs"),
    ("Restart Kernel", icons.debug_restart, "Start again with nothing in memory"),
    ("Clear All Results", icons.clear_all, "Clear the results"),
    (_HIDE, icons.close, "Hide the results: running a cell shows them again"),
)


@dataclass
class _Run:
    """A piece, or lines that were chosen, as last run."""

    piece: Piece
    sent: Sent
    view: _RunView
    cell: dict
    now: Piece | None = None  # the piece as the script has it now; None for chosen lines


@dataclass
class _Script:
    path: str
    shown: object
    state: object
    names: object  # of the views, from the top
    tools: dict[str, object]
    session: Session
    line: object  # where one is tried
    history: History = field(default_factory=History)
    pieces: list[Piece] = field(default_factory=list)
    runs: dict[int, _Run] = field(default_factory=dict)  # by their place among `pieces`
    lines: _Run | None = None  # chosen lines, the last ones
    tries: list[_Run] = field(default_factory=list)  # lines that are not in the script
    last: _Run | None = None  # asked for by the user: brought into sight
    profiled: tuple[_Run, pathlib.Path] | None = None  # what is being profiled, and where the kernel writes it
    wanted: Callable[[], None] | None = None  # runs again what the kernel lacked a package for
    told: int = 0  # the kernel that knows where the script is
    asked: object = None  # the question the keyboard went to
    drawing: bool = False
    reading: threading.Timer | None = None

    def has_tried(self, run: _Run) -> bool:
        return any(run is each for each in self.tries)

    def in_order(self) -> list[_Run]:
        return [self.runs[at] for at in sorted(self.runs)] + [self.lines] * (self.lines is not None) + self.tries


class _RunView:
    """Used again for another piece when its own is gone: a window keeps the documents it made."""

    def __init__(self, window, name: str, go_to: Callable[[_RunView], None], calls: Calls):
        make = lambda what, made: window.new_field(made, f"{name}_{what}")
        self.name = name
        self.title = make("title", prism.button("", flat=True, tooltip="Go to it in the script"))
        self.said = make("said", prism.label(""))
        self.count = make("count", prism.label(""))
        self.brought = make("brought", prism.field(0))
        self.has_head = make("has_head", prism.field(True))
        self.results = CellResults(window, name, calls)
        self.title.observe(lambda _clicks: go_to(self))

    def build(self, vb) -> None:
        def content() -> None:
            head = lambda: vb.hstack(lambda: (vb.widget(self.count), vb.widget(self.title), vb.widget(self.said), vb.spacer()))
            vb.visible_if(self.has_head, head)
            self.results.build(vb)

        vb.part(content, reveal=self.brought)

    def show(self, run: _Run, state: str, question) -> None:
        self.has_head.value = run.piece.is_code
        if not run.piece.is_code:
            self.results.show_text(notebook_page.text_page(run.cell, ""))
            return
        name = run.piece.name if run.now is None else run.now.name
        self.title.text = name or "Cell"
        self.said.value = "changed since" if run.now is not None and run.now.text != run.piece.text else ""
        self.count.value = notebook_page.margin(run.cell, state)
        self.results.show(nb.outputs_of(run.cell), question)


def name_of(path: str) -> str:
    """A script, as the user knows it."""
    return "the console" if path == CONSOLE else path


class ScriptResults:
    """Held by the window, `w`. Its thread only."""

    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root
        self._scripts: dict[str, _Script] = {}
        self._kept = KeptResults(self._root)
        self._pictures = BlockPictures(window)
        self._views: dict[str, _RunView] = {}
        self._spare: list[_RunView] = []
        self._made = 0
        self._stopped = False
        self._debugging = CellDebugging(window)
        self._actions: dict[str, Callable[[_Script], None]] = {
            "Run Cell": lambda script: self._run_here(script),
            "Run Cell and Go Down": lambda script: self._run_here(script, go_down=True),
            "Run Cells Above": lambda script: self._run_above(script, piece_at(script.pieces, self._line(script))),
            "Run All Cells": lambda script: self._run(script, range(len(script.pieces))),
            "Run Selected Lines": self._run_lines,
            "Debug Cell": lambda script: self._debug(script, piece_at(script.pieces, self._line(script))),
            "Profile Cell": lambda script: self._profile(script, piece_at(script.pieces, self._line(script))),
            "Interrupt": lambda script: script.session.interrupt(),
            "Restart Kernel": self._restart,
            "Clear All Results": self._clear,
            _HIDE: self._hide,
        }

    # Its tab

    def takes(self, path: str | None) -> bool:
        return path is not None and path.endswith(".py") and path in self.w._documents and path not in self.w._library

    def build(self, vb, path: str, document) -> None:
        script = self._script(path)
        vb.code_editor(document, preview=lambda beside: self._build_results(beside, script), preview_shown=script.shown, preview_button="")

    def build_console(self, vb) -> None:
        """No row of tools above: a panel at the bottom is low."""
        script = self._script(CONSOLE)
        tools = [script.tools[act] for act, _icon, _words in _TOOLS if act != _HIDE]
        line = lambda: (vb.code_editor(script.line, minimap=False, grows=True, tinted=True, line_numbers=False), vb.when_empty("A line of Python, with the project's packages and files"))
        vb.vstack(lambda: (self._build_runs(vb, script), vb.hstack(lambda: (*line(), vb.widget(script.state), *(vb.widget(tool) for tool in tools)))))

    def focus_console(self) -> None:
        self._script(CONSOLE).line.focus()

    def _build_results(self, vb, script: _Script) -> None:
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(script.state), vb.spacer(), *(vb.widget(tool) for tool in script.tools.values()))),
                self._build_runs(vb, script),
                vb.code_editor(script.line, minimap=False, grows=True, tinted=True),
                vb.when_empty("Try a line with what is in memory"),
            )
        )

    def _build_runs(self, vb, script: _Script) -> None:
        cells = lambda: vb.each(script.names, lambda part, name: self._views[name].build(part))
        vb.vstack(lambda: vb.scroll(cells, scrollbar="always"))

    def _script(self, path: str) -> _Script:
        if path not in self._scripts:
            self._made += 1
            make = lambda what, made: self.w.new_field(made, f"script_{self._made}_{what}")
            tools = {act: make(f"tool{at}", prism.button(icon, flat=True, tooltip=words)) for at, (act, icon, words) in enumerate(_TOOLS)}
            session = Session(lambda hear: self._start_kernel(script, hear), self.w._post, lambda: self._changed(script), lambda cell: self._file_of(script, cell))
            line = self.w.new_document("")
            line.set_language("python")
            line.set_completes_after(["."])
            line.set_completer(lambda at, byte: self.w._kernel_names.with_those_of(session, [], line, line.text, at, byte))
            line.observe(lambda *_: self.w._suggestions.typed(path, line, lambda: self._text(self._scripts[path]) if path in self._scripts else ""))
            line.set_key_handler(lambda kind, value: kind == "key" and self._pressed_in_line(script, value))
            script = _Script(path, make("shown", prism.field(False)), make("state", prism.label("")), make("cells", prism.list_field([])), tools, session, line)
            for act, tool in tools.items():
                tool.observe(lambda _clicks, act=act: self._actions[act](script))
            self._scripts[path] = script
            if path != CONSOLE:
                self._bring_back(script)
        return self._scripts[path]

    def _text(self, script: _Script) -> str:
        """Its code: of the console, the lines it was given."""
        if script.path == CONSOLE:
            return "\n".join(run.piece.text for run in script.tries)
        return self.w._documents[script.path].text if script.path in self.w._documents else ""

    def _bring_back(self, script: _Script) -> None:
        """What it gave the last time it was open: `read` finds which part each one is now."""
        kept, was_shown = self._kept.of(script.path)
        script.pieces = [each.piece for each in kept]
        script.runs = {at: self._new_run(each.piece) for at, each in enumerate(kept)}
        for run, each in zip(script.runs.values(), kept):
            run.cell, run.now = each.cell, each.piece
        if kept:
            script.shown.value = was_shown
            self._draw_soon(script)

    def _keep(self, script: _Script) -> None:
        if script.path == CONSOLE:
            return
        self._kept.keep(script.path, [KeptRun(run.piece, run.cell) for _at, run in sorted(script.runs.items()) if run.piece.is_code], script.shown.value)

    def closed(self, path: str) -> None:
        """Its tab is: what its kernel has in memory is kept, as a notebook's is."""
        script = self._scripts.get(path)
        if script is None:
            return
        if script.session.alive:
            self.w._post(lambda: setattr(self.w.status, "value", f"{path} is closed with a kernel: open it again to find it"))
            return
        self._keep(script)
        del self._scripts[path]
        self.w._memory.closed(path)
        for run in script.in_order():
            self._leave(script, run)
        script.names.replace_all([])

    def moved(self, old: str, new: str) -> None:
        if (script := self._scripts.pop(old, None)) is not None:
            self._kept.forget(old)
            script.path = new
            self._scripts[new] = script
            self.read(new)  # the words above its cells know it by its name

    def of(self, path: str) -> _Script | None:
        """An open script, read as it is now."""
        if not self.takes(path):
            return None
        self.read(path)
        return self._script(path)

    def session_of(self, path: str) -> Session | None:
        return self._scripts[path].session if path in self._scripts else None

    def paths(self) -> list[str]:
        return [path for path in self._scripts if path != CONSOLE]

    def running(self) -> list[str]:
        return [name_of(path) for path, script in self._scripts.items() if script.session.busy]

    def close(self) -> None:
        self._stopped = True
        self._debugging.close()
        for script in self._scripts.values():
            if script.reading is not None:
                script.reading.cancel()
            self._keep(script)
            script.session.stop()
        self._pictures.close()

    def draw_again(self) -> None:
        """The window became light, or dark."""
        for script in self._scripts.values():
            self._pictures.draw_again(script.path, [block for run in script.in_order() for block in run.view.results.blocks.values()])

    # The script's text

    def edited(self, path: str) -> None:
        """Read again once the user has stopped typing."""
        if not self.takes(path) or self._stopped:
            return
        script = self._script(path)
        if script.reading is not None:
            script.reading.cancel()
        script.reading = threading.Timer(_AFTER_TYPING, lambda: self.w._post(lambda: self.read(script.path)))
        script.reading.daemon = True
        script.reading.start()

    def read(self, path: str) -> None:
        """The pieces of the script as it is now, with the words above them."""
        if not self.takes(path) or self._stopped:
            return
        script, document = self._script(path), self.w._documents[path]
        before, now = script.pieces, pieces(document.text)
        if now != before:
            was = same_pieces(before, now)
            runs = {at: script.runs[was[at]] for at in was if was[at] in script.runs}
            for run in script.runs.values():
                if not any(run is each for each in runs.values()):
                    self._leave(script, run)
            script.pieces, script.runs = now, runs
            for at, run in runs.items():
                run.now = now[at]
            self._add_texts(script)
            self._draw_soon(script)
            if bool(before) != bool(now):
                self.w._menu_bar.refresh()
        self._write_words(path, now)

    def _add_texts(self, script: _Script) -> None:
        """The text pieces read among the results, once there are some."""
        if not any(run.piece.is_code for run in script.runs.values()):
            return
        for at, piece in enumerate(script.pieces):
            if not piece.is_code and (page := page_of(piece)):
                run = script.runs[at] = script.runs.get(at) or self._new_run(piece)
                run.piece = run.now = piece
                run.cell = nb.new_cell(nb.empty(), "markdown", page)

    def _write_words(self, path: str, now: Sequence[Piece]) -> None:
        if self.w._git.has_conflict(path):
            return
        document = self.w._documents[path]
        document.set_phantom_lines([(piece.first, "header", [RUN, RUN_ABOVE, DEBUG] if at else [RUN, DEBUG], at) for at, piece in enumerate(now) if piece.is_code])
        if now:
            document.set_phantom_click(lambda at, word: self._word_clicked(path, at, word))

    def _word_clicked(self, path: str, at: int, word: str) -> None:
        self.read(path)
        script = self._script(path)
        if at >= len(script.pieces):
            return
        if word == DEBUG:
            self._debug(script, at)
        else:
            self._run_above(script, at) if word == RUN_ABOVE else self._run(script, [at])

    def _leave(self, script: _Script, run: _Run) -> None:
        script.session.forget(run.cell)
        self._spare.append(run.view)

    # What the menus do

    def shown(self) -> _Script | None:
        """The script in front, read as it is now."""
        return self.of(self.w._path)

    @property
    def has_pieces(self) -> bool:
        script = self._scripts.get(self.w._path or "")
        return script is not None and bool(script.pieces) and self.takes(script.path)

    def act(self, label: str) -> None:
        if (script := self.shown()) is not None and label in self._actions:
            self._actions[label](script)

    def _line(self, script: _Script) -> int:
        return self.w._documents[script.path].caret[0]

    def _run_here(self, script: _Script, go_down: bool = False) -> None:
        at = piece_at(script.pieces, self._line(script))
        if at is None:
            self.w.status.value = _NO_PIECES if not script.pieces else "The caret is above the first cell"
            return
        self._run(script, [at])
        if go_down and at + 1 < len(script.pieces):
            following = script.pieces[at + 1]
            self.w._documents[script.path].jump_to(min(following.first + 1, following.last), 0)

    def _run_above(self, script: _Script, at: int | None) -> None:
        self._run(script, range(at or 0))

    def _run_lines(self, script: _Script) -> None:
        """Those selected, else the caret's."""
        document = self.w._documents[script.path]
        first, last = selected_lines(document.selection)
        text = "\n".join(document.text.split("\n")[first - 1 : last])
        if not text.strip():
            self.w.status.value = "Nothing is written there"
            return
        title = f"Line {first}" if first == last else f"Lines {first} to {last}"
        self._start(script, lambda: self._run_lines_of(script, Piece(title, first - 1, last - 1, text)))

    def _run_lines_of(self, script: _Script, piece: Piece) -> list[_Run]:
        if script.lines is None:
            script.lines = self._new_run(piece)
        self._give(script.lines, piece)
        return [script.lines]

    def _try(self, script: _Script, code: str) -> None:
        """A line that is not in the script, nor written there."""
        if code.strip() and self._start(script, lambda: [self._try_of(script, code)]):
            script.history.add(code)
            script.line.set_text("")

    def _try_of(self, script: _Script, code: str) -> _Run:
        if len(script.tries) >= _MOST_TRIES:
            self._leave(script, script.tries.pop(0))
        run = self._new_run(Piece(code, 0, 0, code))
        self._give(run, run.piece)
        script.tries.append(run)
        return run

    def _pressed_in_line(self, script: _Script, key: str) -> bool:
        """Shift+Enter breaks the line; Up and Down go through its lines first."""
        text, at = script.line.text, script.line.caret[0]
        if key == "Enter":
            self._try(script, text)
        elif key == "Up" and at == 0:
            self._write_line(script, script.history.older(text))
        elif key == "Down" and at == text.count("\n"):
            self._write_line(script, script.history.newer(text))
        else:
            return False
        return True

    def _write_line(self, script: _Script, text: str) -> None:
        script.line.set_text(text)
        script.line.set_caret(text.count("\n"), len(text.rpartition("\n")[2].encode()))

    def with_kernel_names(self, path: str, known: list[tuple], line: int, byte: int) -> list[tuple]:
        """The completions of the script, and what its kernel adds."""
        if (script := self._scripts.get(path)) is None:
            return known
        document = self.w._documents[path]
        return self.w._kernel_names.with_those_of(script.session, known, document, line_of(document.text, line), 0, byte)

    def run_cells(self, path: str, places: Sequence[int]) -> list[_Run]:
        """Of an open script: what runs, or is going to."""
        return self._run(self._script(path), places)

    def _run(self, script: _Script, places: Sequence[int]) -> list[_Run]:
        wanted = [at for at in places if script.pieces[at].is_code]
        if not wanted:
            self.w.status.value = "There is no code to run"
            return []
        return self._start(script, lambda: [self._run_of(script, at) for at in wanted if at < len(script.pieces)])

    def _debug(self, script: _Script, at: int | None) -> None:
        if at is None or not script.pieces[at].is_code:
            self.w.status.value = "There is no code to debug" if script.pieces else _NO_PIECES
        elif as_sent(script.pieces[at].text, script.pieces[at].first).above:
            self.w.status.value = "A cell that begins with %% is not Python alone: it cannot be debugged"
        elif script.session.busy:
            self.w.status.value = "Something runs in this kernel: debug the cell once it has ended"
        else:
            self._start(script, lambda: [self._run_of(script, at)] if at < len(script.pieces) else [], lambda run: self._debugging.start(script, run))

    def _profile(self, script: _Script, at: int | None) -> None:
        """Runs the cell and shows where its time went."""
        if at is None or not script.pieces[at].is_code:
            self.w.status.value = "There is no code to profile" if script.pieces else _NO_PIECES
        elif script.session.busy or script.profiled is not None:
            self.w.status.value = "Something runs in this kernel: profile the cell once it has ended"
        else:
            self._on_the_side(self.w.core.profiler.for_cell, lambda done: self._run_profiled(script, at, done))

    def _on_the_side(self, does: Callable, then: Callable[[concurrent.futures.Future], None]) -> None:
        self.w._runner.submit(does).add_done_callback(lambda done: self.w._post(lambda: then(done)))

    def _run_profiled(self, script: _Script, at: int, done: concurrent.futures.Future) -> None:
        if done.exception() is not None:
            self.w.status.value = f"Not profiled: {done.exception()}"
        else:
            self._start(script, lambda: [self._run_of(script, at)] if at < len(script.pieces) else [], lambda run: self._give_profiled(script, run, done.result()))

    def _give_profiled(self, script: _Script, run: _Run, out: pathlib.Path) -> None:
        script.profiled = (run, out)
        script.session.profile(run.cell, str(out))

    def _read_profile(self, script: _Script) -> None:
        """Once the cell has run, however it ended."""
        run, out = script.profiled
        if script.session.waits(run.cell):
            return
        script.profiled = None
        title = f"{run.piece.name or 'Cell'}, {script.path}"
        self._on_the_side(lambda: self.w.core.profiler.cell(out, title, script.path), lambda done: setattr(self.w.status, "value", str(done.exception() or done.result())))

    def _file_of(self, script: _Script, cell: dict) -> str:
        """What Python calls the cell by, for its errors and breakpoints; "" for one whose lines are not the script's."""
        moved = any(run.cell is cell for run in script.tries) or any(run.cell is cell and run.sent.above for run in script.in_order())
        return "" if moved else str(self._root / script.path)

    def _run_of(self, script: _Script, at: int) -> _Run:
        run = script.runs.get(at) or self._new_run(script.pieces[at])
        script.runs[at], run.now = run, script.pieces[at]
        self._give(run, script.pieces[at])
        return run

    def _new_run(self, piece: Piece) -> _Run:
        if self._spare:
            view = self._spare.pop()
            view.results.forget()
        else:
            view = self._make_view()
        return _Run(piece, Sent("", 0), view, nb.new_cell(nb.empty()))

    @staticmethod
    def _give(run: _Run, piece: Piece) -> None:
        run.piece, run.sent = piece, as_sent(piece.text, piece.first)
        nb.set_source(run.cell, run.sent.code)

    def _start(self, script: _Script, runs: Callable[[], list[_Run]], apart: Callable[[_Run], None] | None = None) -> list[_Run]:
        """`apart`: gives the kernel the only one of them, for a debugger or a profile."""
        if not Trust().trusts(self._root):
            self.w._git.ask_trust()
            self.w.status.value = "This runs a program: trust this folder first"
            return []
        try:
            self.w._tabs.save_edited()  # Python reads there what it says of an error, and what the script imports
        except OSError as error:
            self.w.status.value = str(error)
            return []
        self.read(script.path)
        script.wanted = lambda: self._start(script, runs, apart)
        chosen = runs()
        if not chosen:
            return []
        if script.path != CONSOLE and not script.shown.value:
            script.shown.value = True
            self.w.layout.auto_open = ""  # a panel opened from the side would lie over them
        self._add_texts(script)
        script.last = chosen[0]
        script.session.run([*self._told_file(script), *(run.cell for run in chosen if apart is None)])
        script.told = script.session.turn if "__file__" in self._text(script) else script.told
        chosen[0].view.brought.value += 1
        if apart is not None:
            apart(chosen[0])
        return chosen

    def _told_file(self, script: _Script) -> list[dict]:
        """A script may ask where it is, as it can when it runs as a whole."""
        told = script.session.alive and script.told == script.session.turn
        if script.path == CONSOLE or told or "__file__" not in self._text(script):
            return []
        return [nb.new_cell(nb.empty(), "code", f"__file__ = {str(self._root / script.path)!r}")]

    def _restart(self, script: _Script) -> None:
        if script.session.alive:
            script.session.restart()

    def _clear(self, script: _Script) -> None:
        """But of what runs."""
        kept = lambda run: script.session.waits(run.cell)
        for run in script.in_order():
            if not kept(run):
                self._leave(script, run)
        script.runs = {at: run for at, run in script.runs.items() if kept(run)}
        script.tries = [run for run in script.tries if kept(run)]
        script.lines, script.last = script.lines if script.lines is not None and kept(script.lines) else None, None
        self._draw_soon(script)

    def _hide(self, script: _Script) -> None:
        script.shown.value = False

    # Its kernel, and what it says

    def _start_kernel(self, script: _Script, hear: Callable[[dict], None]):
        return notebook_kernels.start(self.w.core, (self._root / script.path).parent, hear)

    def _imports(self, path: str) -> tuple[str, ...]:
        return imported([self.w._open_text(path) or ""], [(self._root / path).parent])

    def _changed(self, script: _Script) -> None:
        if self._stopped:
            return
        self.w._memory.changed(script.path)
        self._debugging.kernel_changed(script)
        if script.profiled is not None:
            self._read_profile(script)
        if script.session.missing and script.wanted is not None and self.w._python is not None:
            again, script.wanted = script.wanted, None
            self.w._python.offer_package("ipykernel", again)
        elif script.session.not_found and script.wanted is not None and self.w._python is not None:
            modules, script.session.not_found, run = script.session.not_found, (), script.wanted
            self.w._python.lacks("This needs", modules, run, lambda: (self._restart(script), run()), lambda: self._imports(script.path))
        if script.session.question is not script.asked:
            script.asked = script.session.question
            self._draw(script)
            asking = next((run for run in script.in_order() if run.cell is script.session.running), None)
            if script.asked is not None and asking is not None:
                asking.view.results.focus_answer()
        else:
            self._draw_soon(script)

    def _draw_soon(self, script: _Script) -> None:
        if script.drawing:
            return
        script.drawing = True
        timer = threading.Timer(_SOON, lambda: self.w._post(lambda: self._draw(script)))
        timer.daemon = True
        timer.start()

    def _draw(self, script: _Script) -> None:
        script.drawing = False
        if self._stopped:
            return
        session, runs = script.session, script.in_order()
        for run in runs:
            waits = session.waits(run.cell)
            run.view.show(run, "waiting" if waits else "", session.question if run.cell is session.running else None)
        are_new = (names := [run.view.name for run in runs]) != script.names.to_list()
        if are_new:
            script.names.replace_all(names)
        lacks = f"The project's Python has no {session.missing}, which this needs" if session.missing else ""
        script.state.value = lacks or session.trouble or state_of(session, "Python")
        if script.last is not None and are_new:
            self._draw_soon(script)  # what is not laid out yet cannot be brought into sight
        elif script.last is not None and not session.waits(script.last.cell):
            script.last.view.brought.value += 1  # with all that it gave
            script.last = None

    # Its views

    def _make_view(self) -> _RunView:
        self._made += 1
        name = f"script_run_{self._made}"
        owner = lambda: self._owner(name)
        calls = Calls(
            show_page=lambda block, page: self._pictures.show(owner()[0].path, block, page),
            open_place=lambda target, said: self._open_place(target, said, *owner()),
            answer=lambda text: self._answer(*owner(), text),
            bases=lambda: [(self._root / owner()[0].path).parent, self._root],
        )
        view = self._views[name] = _RunView(self.w, name, lambda _view: self._go_to(*owner()), calls)
        return view

    def _owner(self, name: str) -> tuple[_Script, _Run]:
        return next((script, run) for script in self._scripts.values() for run in script.in_order() if run.view.name == name)

    def _go_to(self, script: _Script, run: _Run) -> None:
        if script.has_tried(run):
            self._write_line(script, run.piece.text)
            script.line.focus()
            return
        self.w._go_to_line(script.path, (run.now or run.piece).first)

    def _now(self, script: _Script, line: int) -> int:
        """Where a line of a cell that ran is, by what was written above it since."""
        run = next((each for each in script.in_order() if each.now is not None and each.piece.first <= line <= each.piece.last), None)
        return line if run is None else line + run.now.first - run.piece.first

    def _answer(self, script: _Script, run: _Run, text: str) -> None:
        if run.cell is script.session.running and script.session.question is not None:
            script.session.answer(text)

    def _open_place(self, target: str, said: str, script: _Script, run: _Run) -> None:
        """That an error names: a line of the script, or of another file."""
        if (place := cell_of(target)) is None:
            path, _, rest = target.rpartition(f"{script.path}:")
            line = rest.split(":")[0]
            if path or not line.isdecimal():
                self.w._open_link(target, said)
            else:
                self.w._go_to_line(script.path, self._now(script, int(line)))
            return
        number, line = place
        run = next((each for each in script.in_order() if each.cell.get("execution_count") == number), None)
        if run is None:
            self.w.status.value = "That cell ran again since"
        elif script.has_tried(run):
            self._go_to(script, run)
        else:
            moved = run.now.first - run.piece.first if run.now is not None else 0  # by what was written above it since
            self.w._go_to_line(script.path, line + run.sent.above + moved)
