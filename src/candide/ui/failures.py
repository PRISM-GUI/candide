"""A build, tests or a program of the user's failed: the panel that shows it offers to debug the program, and to ask an agent. The line
stays until the next run; it is in the panel, not above the files, which must not move at each failure."""

from __future__ import annotations

import functools
import itertools
import logging
import pathlib
import re
import shlex
from concurrent.futures import Future
from shutil import which

import prism

from candide.agents.issue_prompt import failure_task, problems_task
from candide.core import ansible
from candide.core.ansi import strip_ansi
from candide.core.build_system import SET_UP
from candide.core.files import read_regular
from candide.core.missing_library import NEVER_STARTED, Missing, asked_of_pkg_config, command_for, header_of_a_library, is_an_autotool, missing_library, named_in, page_of, placed_in, program_of_a_test
from candide.core.packages_named import modules_not_found
from candide.core.old_c import OldC, old_c, options
from candide.core.output import OutputEvent
from candide.core.setup import Typed, package_manager
from candide.core.workspace import environment_python, is_network_path, is_vendored
from candide.plugins import node_install, node_messages, pico_sdk
from candide.plugins.cargo_messages import failed_script
from candide.plugins.configure_messages import another_failed, first_reason, says_where
from candide.plugins.last_good import Key, LastGood, changed_since, snapshot
from candide.plugins.meson_jobs import NOT_INSTALLED
from candide.plugins.meson_wraps import Wrap, fails_in
from candide.plugins.pnpm_scripts import held_back
from candide.plugins.pytest_tests import CHANNEL as TESTS_CHANNEL
from candide.plugins.run import RUN_CHANNEL

_LOGGER = logging.getLogger(__name__)
_LONGEST = 200
_NOT_SET_UP = "The build could not be set up"
_LAST = 200  # lines of a failed build in which the missing library is named
_MACHINE_FILE = 1_000_000  # bytes
_TEST = "test"  # where one test alone passed, whatever ran it
_PANELS = {"build": "build", RUN_CHANNEL: "run", TESTS_CHANNEL: "run"}  # where a channel shows
_BUTTONS = {  # of each panel's line: what it is shown for, and the button
    "run": (("fl_run_lacks", "fl_run_get"), ("fl_run_program", "fl_run_debug")),
    "build": (("fl_build_lacks", "fl_build_get"), ("fl_build_old", "fl_build_update"), ("fl_build_named", "fl_build_file"), ("fl_build_c", "fl_build_allow")),
}
_TESTS = re.compile(r"(^|[\s/\\])(meson(\.exe)?['\"]? test|cargo test|go test|(npm|pnpm|yarn|bun) run test|node .*--test|g?make (?:\S+ )*(?:test|check)$|ctest(\.exe)?)\b")
_BUILDS = re.compile(r"(^|[\s/\\])(ninja|meson|cmake|cargo|go|arduino-cli(\.exe)? compile|(npm|pnpm|yarn|bun) run)(\.exe)?\b|(^|/)g?make(?: -\S+)*(?: all)?$")
_NODE_LACKS = re.compile(r"Error(?: \[\w+\])?: (Cannot find (?:module|package) '[^'\n]{1,200}')")
_VITE_LACKS = re.compile(r"\s*(?:\w*Error: )?(Failed to resolve import \"[^\"\n]{1,200}\" from \"[^\"\n]{1,200}\")")
_PYTEST_ENDED = re.compile(r"(?:!+ _pytest\.outcomes\.)?Exit: (.+?)(?: !+)?$")  # pytest.exit("Please install tmux"), of a conftest.py
_NODE_CAUSE = re.compile(r"\s*\[cause\]: (?:\w*Error(?: \[\w+\])?: )?(\S.+)")
_MAKE_STOPPED = re.compile(r"(?:[^\s:]+:\d+|g?make(?:\[\d+\])?): \*\*\* (?!missing separator)(.+?)\.?  Stop\.$")
_MAKE_SAYS = re.compile(r"\*\*\* Error: (.+)")  # by the hand of who wrote the Makefile, as the kernel does
_LINKER_STOPPED = re.compile(r"(?:^|[/\\])(?:ld(?:[.-]\w+)*|collect2)(?:\.exe)?: error: (?!ld returned)(.+)")
_INSTALLS = re.compile(r"(?:^|[\s/\\])(?:npm|pnpm|yarn|bun)\S{0,40} install$")
_VITE_COUNTS, _VITE_CODE = re.compile(r"Build failed with \d+ errors?:"), re.compile(r"^\[[A-Z_]+\] (?:Error: )?")  # Vite 8 and later
_IN_A_FILE = re.compile(r"\.\w{1,6}[:(]\d")  # an error at a line, whatever the tool
_FOLDERS = re.compile(r"(?:[^\s/\\:(]*[/\\])+(?=[^\s/\\])")
_NO_TEST = re.compile(r"collected 0 items\s*$")
_SETS_UP = re.compile(r"(^|[\s/\\])(meson(\.exe)?['\"]? (setup|configure)|cmake(\.exe)?['\"]? (-S|--preset|--fresh|-[DU])|configure$)\b")


def what_failed(channel: str, command: str) -> str:
    if channel == TESTS_CHANNEL or _TESTS.search(command):
        return "The tests failed"
    if channel == RUN_CHANNEL:
        return "The program failed"
    if _SETS_UP.search(command):
        return _NOT_SET_UP
    return "The build failed" if _BUILDS.search(command) else "The command failed"


def _of_playwright(lines: list[str]) -> list[str]:
    """Where it says how to get its browsers: at the first of many tests, whose names alone fill the end."""
    said = [line for line in lines if "playwright" in line.lower() or "new browsers" in line][:_LAST]
    return [strip_ansi(line).removeprefix("E ") for line in said]  # as pytest begins the lines of an error


def _reason_of_vite(lines: list[str]) -> str:
    after = itertools.dropwhile(lambda line: line.strip() != "error during build:", map(strip_ansi, lines[-_LAST:]))
    said = (line.strip() for line in itertools.islice(after, 1, None))
    return next((_VITE_CODE.sub("", line) for line in said if line and not _VITE_COUNTS.match(line)), "")


def _worked(done: Future) -> bool:
    return not done.cancelled() and done.exception() is None and done.result().exit_code == 0


def _missing_tool(lines: list[str]) -> str:
    return next((line for line in lines[:1] if line.endswith(NOT_INSTALLED)), "")


def _browsers_said(browsers: Missing, command: str) -> str:
    if browsers.name != "Playwright":
        what = f"{browsers.name}, which was fetched to run this, needs libraries that are not on this computer"
        return f"{what}: {command}" if command else what
    what = "Playwright's browsers are not on this computer" if browsers.parts else "Playwright's browsers need libraries that are not on this computer"
    return f"{what}: {command}" if command else what


class FailureSide:
    """Held by the window, `w`: its fl_* fields, one line for each of the panels build, run and tests."""

    def __init__(self, window, give):
        self.w = window
        self._give = give  # starts an agent on a task; None without agents
        self._channel = {"build": "build", "run": RUN_CHANNEL, "tests": TESTS_CHANNEL}  # whose failure the panel shows
        self._began: dict[str, tuple[int, Future]] = {}  # channel -> its last run, and the files it began with
        self._good = LastGood(window.core.persist_dir)
        for panel in self._channel:
            getattr(window, f"fl_{panel}_ask").observe(lambda _clicks, panel=panel: self._ask(panel))
        window.fl_run_debug.observe(lambda _clicks: window._runs.debug())
        self._gets = ""  # the library that the last build lacks: a command
        window.fl_build_get.observe(lambda _clicks: window._setup.do(Typed(self._gets)))
        self._starts_it = ""  # what gets the program that was to start the last one: a command
        window.fl_run_get.observe(lambda _clicks: window._setup.do(Typed(self._starts_it)))
        self._old: Wrap | None = None  # the library of the project in which the last build failed
        window.fl_build_update.observe(lambda _clicks: self._old and window._wraps.update_and_build(self._old))
        self._c: OldC | None = None  # what a newer compiler refuses in the last build
        window.fl_build_allow.observe(lambda _clicks: self._c and self._build_old_c(self._c))
        self._names_it = ""  # the file that names the compiler the last set-up did not find
        window.fl_build_file.observe(lambda _clicks: self._names_it and window._open(self._names_it))
        self._unsubscribe = window.core.output.observe(self._arrived, past=self._seen_late)

    def close(self) -> None:
        self._unsubscribe()

    def line(self, vb, panel: str) -> None:
        w = self.w
        text, ask = getattr(w, f"fl_{panel}_text"), getattr(w, f"fl_{panel}_ask")

        def content() -> None:
            vb.widget(text)
            vb.spacer()
            for there, button in _BUTTONS.get(panel, ()):
                vb.visible_if(getattr(w, there), functools.partial(vb.widget, getattr(w, button)))
            if self.can_ask:
                vb.widget(ask)

        vb.visible_if(getattr(w, f"fl_{panel}"), lambda: vb.hstack(content))

    def _arrived(self, event: OutputEvent) -> None:
        if event.kind == "start" and event.channel in _PANELS:
            self.w._post(lambda: self._note_files(event))
        self._seen_late(event)

    def _note_files(self, start: OutputEvent) -> None:
        side = self.w._git
        if side.git is not None:
            self._began[start.channel] = (start.run, side._worker.submit(snapshot, side.git))

    def _note_success(self, start: OutputEvent) -> None:
        if self._began.get(start.channel, (0, None))[0] == start.run:
            self._worked(start.channel, [(start.channel, start.title)])

    def tests_passed(self, channel: str, commands: list[str]) -> None:
        """In the channel's last run; `commands`: each runs one of them alone."""
        if channel in self._began:
            self._worked(channel, [(_TEST, command) for command in commands])

    def _worked(self, channel: str, keys: list[Key]) -> None:
        _run, files = self._began[channel]
        files.add_done_callback(lambda done: self.w._post(lambda: self._keep_files(keys, done)))

    def _keep_files(self, keys: list[Key], files: Future) -> None:
        if not files.cancelled() and files.exception() is None and files.result() is not None:
            self._good.keep(keys, files.result())
            self.w._git._submit(self._good.save, then=self._saved)

    def _saved(self, done: Future) -> None:
        if not done.cancelled() and done.exception() is not None:
            _LOGGER.warning("what last worked is not kept: %s", done.exception())

    def _seen_late(self, event: OutputEvent) -> None:
        """Also a run that began before this window: its files then are not known."""
        if event.kind != "lines" and event.channel in _PANELS:
            self.w._post(lambda: self._show(event.channel))

    def _show(self, channel: str) -> None:
        """As the channel's last run is now: another may have begun since the event."""
        last = self.w.core.output.shown(channel)
        if last is None:
            return
        start, lines, summary = last
        failed = self.w.core.output.failed(channel) and not start.by_agent  # an agent sees its own failures
        if summary and not self.w.core.output.failed(channel):
            self._note_success(start)
        what = what_failed(channel, start.title)
        for panel in {_PANELS[channel], "tests" if what == "The tests failed" else _PANELS[channel]}:
            self._channel[panel] = channel
            getattr(self.w, f"fl_{panel}_text").value = self._no_tool(channel, lines) or self._why(panel, channel, start.title, lines) or self._said(what, lines)
            getattr(self.w, f"fl_{panel}").value = failed and not (panel == "run" and what == "The tests failed" and self._tests_are_docked())
        if _PANELS[channel] == "run":
            self.w.fl_run_program.value = channel == RUN_CHANNEL and self.w._runs.can_debug and not self._starts_it

    def _tests_are_docked(self) -> bool:
        """The Tests panel stays in sight, whatever slides over the files: the Run panel would say the same beside it."""
        layout = self.w.layout
        if self.w._tests is None or "tests" in {*layout.closed, *self.w.core.panels.held_back}:
            return False
        return all(entry["name"] != "tests" for entry in layout.auto_hidden)

    def _no_tool(self, channel: str, lines: list[str]) -> str:
        """Candide found no program to start. The autotools come from the package manager alone; others, as cargo, in several ways: Set Up Tools tells them."""
        if (said := _missing_tool(lines)) and channel == "build":
            tool = Missing(said.removesuffix(NOT_INSTALLED), "program")
            self._gets = (is_an_autotool(tool.name) and command_for(tool, package_manager())) or ""
            self.w.fl_build_lacks.value = bool(self._gets) and prism.has_terminal
            return f"{tool.name} is not installed: {self._gets}" if self._gets else said
        return said

    def _why(self, panel: str, channel: str, command: str, lines: list[str]) -> str:
        if channel == "build":
            return self._lacks(command, lines)
        return self._never_started(lines) if panel == "run" or channel == TESTS_CHANNEL else ""

    def _never_started(self, lines: list[str]) -> str:
        """The program that cargo was to start the user's with, as probe-rs for one of a board, or the browsers of its tests, when they
        are not there; or the collection that those of an Ansible one need."""
        if collection := ansible.lacking(map(strip_ansi, lines[-_LAST:])):
            root = self.w.core.workspace.root
            self._starts_it = ansible.installing(root, environment_python(root), collection)
            self.w.fl_run_lacks.value = bool(self._starts_it) and prism.has_terminal
            return f"The tests need the Ansible collection {collection}" + (f": {self._starts_it}" if self._starts_it else "")
        browsers = missing_library(_of_playwright(lines)) if any("playwright" in line for line in lines[-_LAST:]) else None
        browsers = browsers if browsers and browsers.kind == "browsers" else missing_library(line for line in lines[-_LAST:] if "loading shared libraries: " in line)
        starter = browsers if browsers and browsers.kind == "browsers" else missing_library(line for line in lines[-_LAST:] if NEVER_STARTED in line)
        tested = None if starter else program_of_a_test(lines[-_LAST:], which)
        self._starts_it = (command := starter or tested) and command_for(command, package_manager()) or ""
        self.w.fl_run_lacks.value = bool(self._starts_it) and prism.has_terminal
        if starter and starter.kind == "browsers":
            return _browsers_said(starter, self._starts_it)
        if tested:
            return f"{tested.name} is not installed" + (f": {self._starts_it}" if self._starts_it else "")
        return f"{starter.name}, which starts it, is not installed" + (f": {self._starts_it}" if self._starts_it else "") if starter else ""

    def _lacks(self, command: str, lines: list[str]) -> str:
        """The library that the build looked for or did not compile, if that is why it failed."""
        if _INSTALLS.search(command) and (said := node_install.reason(lines)):
            self._gets, self.w.fl_build_lacks.value = "", False
            return f"The packages are not installed. {said}"[:_LONGEST * 2]
        if self.w._meson.system == "node" and (packages := self.w.core.commands.run("node.lacks")):
            self._gets, self.w.fl_build_lacks.value = "", False
            return f"The project's packages are not installed: {packages}"
        if self.w._meson.system == "cmake" and pico_sdk.lacks(first_reason(lines)):
            self._gets, self.w.fl_build_lacks.value = pico_sdk.get_command(), prism.has_terminal
            return f"The Pico SDK is not found: {self._gets}"
        last = lines if self.w._meson.system == "go" else lines[-_LAST:]  # go goes on with the other packages: what stopped it may be far above
        library = missing_library(last) or header_of_a_library(last, self.w.core.workspace.files()) or program_of_a_test(last, which)
        library = library and asked_of_pkg_config(library, last, self._read)
        python = self.w._python
        if library and python is not None and python.will_bring(library.name):
            self._gets, self.w.fl_build_lacks.value = "", False
            return f"{library.name} is not found: it comes with the project's Python environment, which is not made yet"
        if library and (submodule := self.w._git.submodules.that_brings(library.name)):
            self._gets, self.w.fl_build_lacks.value = "", False
            return f"{library.name} is not found: the submodule {submodule} brings it, and is not fetched yet"
        if submodule := self.w._git.submodules.named_in(map(strip_ansi, last)):
            self._gets, self.w.fl_build_lacks.value = "", False
            return f"The build needs {submodule}, a git submodule that is not fetched yet"
        ours = python.bringing(library.name) if library and python is not None else ""
        firmware = self.w.core.firmware
        ours = ours or (firmware.command_for(library.name) if library and library.kind == "compiler" and firmware is not None else "")
        self._gets = ours or (library and command_for(library, package_manager())) or ""
        self.w.fl_build_lacks.value = bool(self._gets) and prism.has_terminal
        of_meson = library is None and self.w._meson.system == "meson"
        self._old = fails_in(map(strip_ansi, lines), self.w._wraps.there()) if of_meson else None
        self.w.fl_build_old.value = self._old is not None
        system = self.w._meson.system
        self._c = old_c(map(strip_ansi, lines)) if library is None and self._old is None else None
        self.w.fl_build_c.value = self._c is not None and system in SET_UP
        if self._c is not None:
            self.w.fl_build_named.value = False
            self.w.fl_build_allow.text = self._c.words
            return self._c.text if system in SET_UP else f"{self._c.text}: add {self._c.flags} to CFLAGS"
        no_compiler = library is not None and library.kind == "compiler"
        self._names_it = self._naming(command, library.name) if no_compiler else ""
        self.w.fl_build_named.value = bool(self._names_it)
        if self._names_it:
            self.w.fl_build_file.text = f"Open {pathlib.PurePath(self._names_it).name}"
        if no_compiler:
            named = f", which {pathlib.PurePath(self._names_it).name} names," if self._names_it else ""
            return f"The compiler {library.name}{named} is not there" + (f": {self._gets}" if self._gets else "")
        if library and library.kind == "browsers":
            return _browsers_said(library, self._gets)
        if library and library.kind == "ros":
            return f"{library.name} is of ROS 2: start Candide from a terminal where the setup.bash of ROS was read (source /opt/ros/.../setup.bash)"
        if library and library.lacking_in:
            return f"{library.name} is not in the Qt of {library.lacking_in}: add it with Qt's Maintenance Tool"
        if library and (page := page_of(library)):
            return f"{library.name} is not found: {page} says how to get it"
        if library:
            return f"{library.name} is not found: {self._gets or ('install it' if library.kind in ('program', 'command') else 'install its development files')}"
        return f"The build failed in {self._old.name} {self._old.version}, a library in subprojects/: a newer one may compile" if self._old else ""

    def _build_old_c(self, found: OldC) -> None:
        window = self.w
        model, system = window._meson.model(), window._meson.system
        if model is None or system not in SET_UP:
            return
        words = next((option.value for option in model.options if option.name in ("c_args", "CMAKE_C_FLAGS")), ())
        now = shlex.split(words) if isinstance(words, str) else list(words)
        configured = window._run_command(window._meson.command("configure_all"), worker=window.core.builder, values=options(found, system, now))
        configured.add_done_callback(lambda done: window._post(lambda: _worked(done) and window._run_command(window._meson.command("build"), worker=window.core.builder)))

    def _naming(self, command: str, compiler: str) -> str:
        """The file that says which compiler this is: the one given to the command, else one of the project's own."""
        own = (path for path in self.w.core.workspace.files() if not is_vendored(path))
        return named_in(command, compiler, self._read) or placed_in(own, compiler, self._read)

    def _read(self, path: str) -> str | None:
        """A machine file that the user gave, of the project or not."""
        if is_network_path(path):
            return None
        try:
            return read_regular(self.w.core.workspace.root / path, _MACHINE_FILE, allow_symlink=True).decode("utf-8", "replace")
        except (OSError, ValueError):
            return None

    def _said(self, what: str, lines: list[str]) -> str:
        """The tool's last lines hide the error above them."""
        of_configure = next((line.partition("configure: error: ")[2].strip() for line in map(strip_ansi, reversed(lines[-_LAST:])) if line.startswith("configure: error: ")), "")
        if of_configure:
            return f"configure says: {of_configure[:_LONGEST]}"
        if of_pytest := next((found[1] for line in map(strip_ansi, lines[-_LAST:]) if (found := _PYTEST_ENDED.match(line))), ""):
            return f"The tests say: {of_pytest[:_LONGEST]}"
        if of_node := next((found[1] for line in map(strip_ansi, lines[-_LAST:]) if (found := _NODE_LACKS.match(line))), ""):
            return f"Node says: {of_node[:_LONGEST]}"
        if of_vite := next((found[1] for line in map(strip_ansi, lines[-_LAST:]) if (found := _VITE_LACKS.match(line))), ""):
            return f"Vite says: {of_vite[:_LONGEST]}"
        if of_node := next((found[1] for line in map(strip_ansi, lines[-_LAST:]) if (found := _NODE_CAUSE.match(line))), ""):
            return f"The build says: {of_node[:_LONGEST]}"
        if (of_script := failed_script([strip_ansi(line) for line in lines])) is not None and of_script.reason:
            return f"The build script of {of_script.crate} says: {of_script.reason}"[:_LONGEST]
        if of_vite := _reason_of_vite(lines):
            return f"The build says: {of_vite[:_LONGEST]}"
        if of_make := next((found[1] for line in map(strip_ansi, lines[-_LAST:]) if (found := _MAKE_STOPPED.match(line))), ""):
            return f"make says: {of_make[:_LONGEST]}"
        if what == _NOT_SET_UP and (reason := first_reason(lines)):
            return f"{what}: {reason[:_LONGEST]}"
        if what == "The build failed" and (another := another_failed(lines)):
            return f"{what} in {another}"[:_LONGEST]
        if of_make := next((found[1] for line in map(strip_ansi, lines[-_LAST:]) if (found := _MAKE_SAYS.match(line))), ""):
            return f"make says: {of_make[:_LONGEST]}"
        if of_linker := next((found[1] for line in map(strip_ansi, lines) if (found := _LINKER_STOPPED.search(line[:_LONGEST * 10]))), ""):
            return f"The linker says: {_FOLDERS.sub('', of_linker)[:_LONGEST]}"
        if what == "The tests failed" and any(map(_NO_TEST.match, map(strip_ansi, lines[-_LAST:]))):
            return "pytest found no test"
        if package := node_install.script_failed(lines):
            return f"The packages are not installed: the install script of {package} failed"
        if modules := modules_not_found(lines):
            return f"{what}: Python has no module {modules[0]}"
        if names := held_back(lines):
            return f"The packages are installed, but pnpm did not run the install scripts of {', '.join(names)}"[:_LONGEST]
        key = self.w._keys.get("window.next_problem", "")
        placed = self._placed(lines) if what == "The build failed" else what == _NOT_SET_UP and says_where(lines)
        return f"{what}. {key} goes to the first error" if key and placed else what

    def _placed(self, lines: list[str]) -> bool:
        """Whether an error is told at a line of a file, whatever the tool."""
        if any(map(_IN_A_FILE.search, map(strip_ansi, lines))):
            return True
        root = self.w.core.workspace.root
        return self.w._meson.system == "node" and bool(node_messages.facts(lines, root, root))

    @property
    def can_ask(self) -> bool:
        return self._give is not None

    def ask_about(self, name: str, command: str, output: str) -> None:
        """One failed test alone."""
        if self._give is not None:
            self._ask_since((_TEST, command), functools.partial(failure_task, name, command, "It failed.", strip_ansi(output)))

    def _ask(self, panel: str) -> None:
        channel = self._channel[panel]
        last = self.w.core.output.last(channel)
        if last is not None and self._give is not None:
            start, lines, summary = last
            what = what_failed(channel, start.title)
            output = "\n".join(map(strip_ansi, lines))
            self._ask_since((channel, start.title), functools.partial(failure_task, what, start.title, summary, output))

    def _ask_since(self, key: Key, task) -> None:
        good, side = self._good.get(key), self.w._git
        if good is None or side.git is None:
            self._give(task(), "folder", may_continue=True)
        else:
            side._submit(changed_since, side.git, good, then=functools.partial(self._ask_with, task, good.commit))

    def _ask_with(self, task, commit: str, changed: Future) -> None:
        since = (commit, changed.result()) if changed.exception() is None else None
        self._give(task(since=since), "folder", may_continue=True)

    def ask_about_problems(self, lines: str) -> None:
        if self._give is not None and lines:
            self._give(problems_task(lines), "folder", may_continue=True)
