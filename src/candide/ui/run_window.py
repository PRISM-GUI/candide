"""Running the shown file or a target, and the form that says how: its arguments, variables and folder, and whether it runs
in the Terminal panel, where it can be answered. Held by the window, `w`: its ro_* fields. UI thread, but where it is said."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from concurrent.futures import Future

import prism

from candide.core.build_system import NO_TARGETS, WITH_TARGETS
from candide.core.imports_read import imported, text_of
from candide.core.packages_named import NO_MODULE, modules_not_found, not_run_by_python
from candide.core.python_env import names_its_needs
from candide.core.run_options import OptionsError, RunOptions, of_target
from candide.plugins.run import RUN_CHANNEL, Program

_BEFORE = "Used before\u2026"
_NOTHING = "Nothing here runs: open a file that does, or configure a build that makes a program"


class RunSide:
    def __init__(self, window):
        self.w = window
        self._programs: dict[str, str] = {}  # the program's name for the options, by what the form shows
        self._before: dict[str, RunOptions] = {}  # by what the list shows
        self._in_terminal: Callable[[], None] | None = None  # what Run Again repeats, when it was not in the Run panel
        self.in_panel: str | None = None  # the program the Run panel shows, when it was started from here
        window.ro_program.observe(lambda _label: self._fill())
        window.ro_before.observe(lambda label: label in self._before and self._show(self._before[label]))
        for field in (window.ro_arguments, window.ro_variables, window.ro_folder):
            field.observe(lambda _text: self._check())
            field.on_submit(lambda _text: self._save_and_run())
        window.ro_cancel.observe(lambda _clicks: setattr(window.ro_popup, "open", False))
        window.ro_save.observe(lambda _clicks: self.save())
        window.ro_run.observe(lambda _clicks: self._save_and_run())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(
                    lambda: (
                        vb.form_row("Program", w.ro_program),
                        vb.form_row("Arguments", w.ro_arguments),
                        vb.form_row("Variables", w.ro_variables),
                        vb.form_row("Folder", w.ro_folder),
                        prism.has_terminal and vb.form_row("", w.ro_terminal),
                    )
                ),
                vb.visible_if(w.ro_has_before, lambda: vb.widget(w.ro_before)),
                vb.widget(w.ro_note),
                vb.hstack(
                    lambda: (
                        vb.spacer(),
                        vb.widget(w.ro_cancel),
                        vb.enabled_if(w.ro_ready, lambda: vb.hstack(lambda: (vb.widget(w.ro_save), vb.widget(w.ro_run)))),
                    )
                ),
            )
        )

    # Running

    def file(self) -> None:
        w = self.w
        if w._path is None:
            w.status.value = "Open a file first"
        elif not w._library_files.refuse_library("run"):
            self._run(w._path)

    def choose_target(self) -> None:
        if self.w._meson.has_folder(self.choose_target):
            self.w._choose(self.w._runnable(), lambda name: self._run(of_target(name)), "Build and run which program?", NO_TARGETS)

    def again(self) -> None:
        if self._in_terminal is not None:
            self._in_terminal()
        else:
            self.w._profile.run_again()

    def not_in_terminal(self) -> None:
        """Something else was run since."""
        self._in_terminal, self.in_panel = None, None

    @property
    def can_debug(self) -> bool:
        """The program of the Run panel: a LaTeX paper has no debugger."""
        if self.in_panel is None or _target(self.in_panel) is not None:
            return self.in_panel is not None
        language = self.w.core.languages.for_path(self.in_panel)
        return language is not None and bool(language.debuggers)

    def debug(self) -> None:
        """The program of the Run panel, again: it stops where it fails."""
        if self.in_panel is not None:
            self.w._debug.debug_program(self.in_panel, _target(self.in_panel))

    def _run(self, program: str) -> None:
        w, target = self.w, _target(program)
        if self._options(program).terminal and prism.has_terminal and w.core.programs is not None and not self._has_a_maker(program):
            self.start_in_terminal(_label(program), lambda: self._program(program))
            return
        self.not_in_terminal()
        self.in_panel = program
        command, about = ("run.file", {"path": program}) if target is None else ("run.target", {"target": target})
        ran = w._run_command(command, worker=w.core.builder, **about)
        if target is None and w._python is not None:
            ran.add_done_callback(lambda _done: w._post(lambda: self._offer_modules(program)))

    def _has_a_maker(self, program: str) -> bool:
        """What the file is for decides where it runs: a program for a board goes to the Terminal panel by itself."""
        language = self.w.core.languages.for_path(program) if _target(program) is None else None
        return language is not None and language.name in self.w.core.makers

    def _offer_modules(self, path: str) -> None:
        """What a Python file failed without, when it says so last. One that names what it needs has uv install it."""
        w = self.w
        said = w.core.output.last(RUN_CHANNEL) if path == self.in_panel and w.core.output.failed(RUN_CHANNEL) else None
        if said is None or not path.endswith(".py") or names_its_needs(w.core.workspace.root / path):
            return
        end = next((line for line in reversed(said[1]) if line.strip()), "")
        if modules := modules_not_found([end]) if NO_MODULE in end else not_run_by_python(end):
            root = w.core.workspace.root
            imports = lambda: imported([text_of(root / path)], [(root / path).parent, root, root / "src"])  # noqa: E731
            w._python.lacks("The program needs", modules, lambda: self._run(path), imports=imports)

    def start_in_terminal(self, label: str, make: Callable[[], Program | str]) -> None:
        """`make`, on a worker: what runs, or why nothing does. Run Again makes it again."""
        self._in_terminal = lambda: self.start_in_terminal(label, make)
        try:
            self.w._tabs.save_edited()
        except OSError as error:
            self.w.status.value = str(error)
            return
        self.w.status.value = f"Starting {label}\u2026"
        future = self.w.core.builder.submit(make)
        future.add_done_callback(lambda done: self.w._post(lambda: self._made(label, done)))

    def _program(self, program: str) -> Program | str:  # worker thread: a target is built
        programs, target = self.w.core.programs, _target(program)
        if target is None:
            return programs.program_of_file(program)
        started = programs.ready(target)
        return started if isinstance(started, str) else programs.as_wanted(program, started)

    def _made(self, label: str, done: Future) -> None:
        made = done.exception() or done.result()
        if not isinstance(made, Program):
            self.w.status.value = str(made)
            return
        self.w.status.value = f"{label} runs in the Terminal panel"
        self.w._terminals.run(pathlib.PurePath(label).name, made.argv, made.cwd, made.env)

    # The form

    def show(self) -> None:
        """For the shown file, else for the first program there is."""
        w, path = self.w, self.w._path
        language = w.core.languages.for_path(path) if path is not None and path not in w._library else None
        files = [path] if language is not None and (language.run or (language.compile and w._meson.system in (None, "node"))) else []
        targets = w._runnable() if w._meson.system in WITH_TARGETS else []
        self._programs = {_label(program): program for program in [*files, *map(of_target, targets)]}
        if not self._programs:
            w.status.value = _NOTHING
            return
        w.ro_program.options = list(self._programs)
        w.ro_program.value = next(iter(self._programs))
        self._fill()
        w.ro_popup.open = True
        w.ro_arguments.focus()

    def _shown(self) -> str:
        return self._programs[self.w.ro_program.value]

    def _options(self, program: str) -> RunOptions:
        return self.w.core.run_options.of(program)

    def _fill(self) -> None:
        w = self.w
        if w.ro_program.value not in self._programs:
            return
        self._show(self._options(self._shown()))
        before = w.core.run_options.before(self._shown())
        self._before = {told(options): options for options in before}
        w.ro_before.options = [_BEFORE, *self._before]
        w.ro_before.value, w.ro_has_before.value = _BEFORE, bool(before)

    def _show(self, options: RunOptions) -> None:
        w = self.w
        w.ro_arguments.value, w.ro_variables.value = options.arguments, options.variables
        w.ro_folder.value, w.ro_terminal.value = options.folder, options.terminal
        self._check()

    def _typed(self) -> RunOptions:
        w = self.w
        return RunOptions(w.ro_arguments.value.strip(), w.ro_variables.value.strip(), w.ro_folder.value.strip(), w.ro_terminal.value)

    def _check(self) -> bool:
        """Says what is wrong, or each argument on its own: a quote out of place is seen before the program runs."""
        root, typed = self.w.core.workspace.root, self._typed()
        try:
            wanted = typed.wanted(root, root, self.w.core.shown_file())
            said = "  ".join(f"\u201c{word}\u201d" for word in wanted.words)
        except OptionsError as error:
            said = None
            self.w.ro_note.value = f"{error}."
        else:
            self.w.ro_note.value = f"It is given: {said}" if said else "It is given no argument"
        self.w.ro_ready.value = said is not None
        return said is not None

    def _save_and_run(self) -> None:
        if self.save():
            self._run(self._shown())

    def save(self) -> bool:
        if not self._check():
            return False
        self.w.core.run_options.keep(self._shown(), self._typed())
        self.w.ro_popup.open = False
        self.w.status.value = f"Kept for {self.w.ro_program.value}: Run, Debug and Profile use it"
        return True


def told(options: RunOptions) -> str:
    """In a line, for a list."""
    folder = f"in {options.folder}" if options.folder else ""
    return "   ".join(filter(None, [options.arguments, options.variables, folder, "in the Terminal panel" if options.terminal else ""]))


def _target(program: str) -> str | None:
    prefix = of_target("")
    return program.removeprefix(prefix) if program.startswith(prefix) else None


def _label(program: str) -> str:
    target = _target(program)
    return program if target is None else target
