"""Debugging a program into the Debug panel: the current file through its language's debug
adapter, or an executable target once its build succeeds. One session at a time; its program's
output goes to the Run panel."""

import functools
import os
import pathlib
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass

from candide.core import debug_adapters, processes
from candide.core.ansi import OWN_COLOURS
from candide.core.build_system import NO_BUILD, NO_BUILD_FOLDER, build_command, build_system
from candide.core.chip_registers import Chip, registers_at
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.crashes import Crash, core_kept_of, crashes_of, is_core_file, is_of_project
from candide.core.debugger import DebugState, Frame, Instruction
from candide.core.thread_waits import circle, names_of, said_of, said_of_circle
from candide.core.hex_dump import hex_dump
from candide.core.languages import Debugger, Language
from candide.core.python_env import names_its_needs
from candide.core.run_as_module import as_module
from candide.core.run_options import of_target
from candide.core.web_app import web_app
from candide.core.script_env import script_python
from candide.core.trust import Trust, user_state
from candide.core.workspace import is_network_path, project_python
from candide.dap.only_reads import WHY_NOT
from candide.dap.registers import WithBoard
from candide.dap.session import DebugSession
from candide.plugins.pytest_tests import refuse_option, reporter_env
from candide.plugins.build_model import EMULATED, SCRIPT, Target, targets_of
from candide.plugins.run import (
    RUN_CHANNEL, builds_its_tests, executable_path, folder_of, kind_of, language_of_build, node_of, python_env, script_of, target_made_of,
    test_of,
)

_EVALUATE_TIMEOUT = 30.0
# What one debug.state answer holds at most: an agent asks debug.evaluate for the rest.
_MOST_FRAMES = 30
_MOST_SCOPES = 2  # locals and arguments; globals and registers are long
_MOST_VARIABLES = 100
_MOST_VALUE = 500
_MOST_WAIT = 60.0
_MOST_TITLE = 80
_MOST_INSTRUCTIONS = 200  # above and below the one the program is at
_NO_STEP = "This debugger does not step by instruction"
_NO_INSTRUCTIONS = "This debugger does not show the program's instructions"
_NOT_FOR_AGENTS = "The user debugs a program that was not started from here: only they look into it"


class NoDebugger(str):
    """The answer of a debug command that found no installed debugger for the language: the
    window offers to install one."""


def not_installed(language: str) -> NoDebugger:
    return NoDebugger(f"No debugger for {language} is installed")


def language_of_running(core: Core, program: processes.Running) -> Language | None:
    """Whose debugger joins it. A program does not say what it was written in: the project's build does."""
    if not program.is_python and (built := language_of_build(core)) is not None and any(each.attach for each in built.debuggers):
        return built
    return core.languages.get("python" if program.is_python else "cpp")


@dataclass(frozen=True)
class Start:
    """What a session of the Debug panel starts with, its adapter and its program aside."""

    tab: str = ""
    env: dict[str, str] | None = None
    on_board: bool = False
    joined: bool = False
    outside: bool = False
    chip: Chip | str | None = None
    waits: Callable[[int], None] | None = None
    stop_at: tuple[str, int] | None = None


class DebugPlugin:
    def __init__(self, core: Core):
        self._core = core
        self._session: DebugSession | None = None
        self._building = False  # a target's build is running, and so Stop has it to cancel
        self._stopped = False  # Stop came while a target was building: it must not start
        self._on_board = False  # the session's program is on a board
        self._joined = False  # it ran already
        self._is_outside = False  # and was not started from here: it is not for an agent, until another session began
        self._again: Callable[[], str | None] | None = None  # the start the user made, for Restart
        self._ending: Callable[[], None] | None = None  # ends what is debugged by itself, and the session with it
        for name, function, mutating in (
            ("debug.file", self.file, True),
            ("debug.target", self.target, True),
            ("debug.test", self.test, True),
            ("debug.build_test", self.build_test, True),
            ("debug.continue", self.resume, True),
            ("debug.step_over", self.step_over, True),
            ("debug.step_into", self.step_into, True),
            ("debug.step_out", self.step_out, True),
            ("debug.step_over_instruction", self.step_over_instruction, True),
            ("debug.step_instruction", self.step_instruction, True),
            ("debug.pause", self.pause, True),
            ("debug.restart", self.restart, True),
            ("debug.run_to_cursor", self.run_to_cursor, True),
            ("debug.toggle_exception_filter", self.toggle_exception_filter, True),
            ("debug.stop", self.stop, False),
            ("debug.toggle_breakpoint", self.toggle_breakpoint, True),
            ("debug.edit_breakpoint", self.edit_breakpoint, True),
            ("debug.add_logpoint", self.add_logpoint, True),
            ("debug.toggle_breakpoint_enabled", self.toggle_breakpoint_enabled, True),
            ("debug.install_adapter", self.install_adapter, True),
            ("debug.state", self.state, False),
            ("debug.evaluate", self.evaluate, True),
            ("debug.add_watch", self.add_watch, True),
            ("debug.remove_watch", self.remove_watch, True),
            ("debug.toggle_inline_values", self.toggle_inline_values, False),
            ("debug.stop_on_change", self.stop_on_change, True),
            ("debug.set_value", self.set_value, True),
            ("debug.memory", self.memory, True),
            ("debug.instructions", self.instructions, False),
            ("debug.crashes", self.crashes, False),
        ):
            core.commands.command(name, mutating=mutating)(function)
        core.commands.command("debug.running", always_asks=True)(self.running)
        core.commands.command("debug.crash", always_asks=True)(self.crash)
        core.attach_debugger = self.attach
        core.debug_kernel = self.kernel
        core.breakpoints.observe(self._breakpoints_changed)
        core.exception_filters.observe(self._filters_changed)

    def file(self, path: str) -> str | None:
        """Debug a file with its language's debug adapter, from the project's root."""
        self._again = lambda: self.file(path)
        language = self._core.languages.for_path(path)
        if language is None or not language.debuggers:
            return f"No way to debug {kind_of(path, language)} files"
        if why := debug_adapters.refusal(language):
            return why
        adapter = debug_adapters.first_available(language)
        if adapter is None:
            return not_installed(language.display_name)
        root = self._core.workspace.root
        python = project_python(root)
        if of_its_own := language.name == "python" and names_its_needs(root / path):
            python = script_python(root / path, root)
            if python is None:
                return f"{path} names the packages it needs: run it once, uv installs them then"
        context = {"path": str(root / path), "root": str(root), "project_python": str(python), "node": node_of(root)}
        try:
            launch = debug_adapters.fill(adapter.launch, context)
        except KeyError:
            if target := target_made_of(self._core, path):
                return self.target(target)
            if not language.compile or build_system(self._core) not in (None, "node"):
                return f"{language.display_name} files are debugged through a target"
            if isinstance(program := self._core.programs.compiled(path, language), str):
                return program
            launch = debug_adapters.fill(adapter.launch, {"exe": str(program), "build": str(root), "root": str(root)})
        env = {} if of_its_own else python_env(self._core, path)
        served = web_app(root, path) if language.name == "python" and not of_its_own and not self._core.run_options.of(path).arguments.strip() else None
        if served is not None:
            launch["args"] = [*served.words, *served.alone]
            if served.module:
                del launch["program"]
                launch["module"] = served.module
        elif language.name == "python" and not of_its_own and (module := as_module(root, path)) is not None:
            del launch["program"]
            launch["module"], env = module.name, module.importable(env)
        launch, cwd = self._as_wanted(path, launch, root, env)
        title = f"Debugging {path}" + (f" with {launch['python']}" if "python" in launch else "")
        return self._begin(adapter, launch, cwd, title, Start(tab=self._terminal_for(path, adapter, pathlib.PurePath(path).name)))

    def test(self, id: str) -> str | None:
        """Debug pytest tests, given as tests.run takes them (`file::test`, a file...)."""
        refuse_option(id)
        self._again = lambda: self.test(id)
        language = self._core.languages.get("python")
        adapter = debug_adapters.first_available(language) if language else None
        if adapter is None:
            return not_installed("Python")
        root = self._core.workspace.root
        if self._makes_python_modules() and (failure := self._built("build")) is not None:
            return failure
        launch = debug_adapters.fill(
            adapter.launch, {"path": "", "root": str(root), "project_python": str(project_python(root))}
        )
        del launch["program"]
        launch["module"] = "pytest"
        launch["args"] = ["-p", "candide_pytest", "--rootdir=.", "-s", id]
        launch["env"] = {**OWN_COLOURS, **reporter_env(self._core), "CANDIDE_PYTEST_ONE_PROCESS": "1"}
        return self._begin(adapter, launch, root, f"Debugging {id} with {launch['python']}")

    def target(self, target: str) -> str | None:
        """Build an executable target of the active build folder, then debug it there; or debug a script of package.json."""
        self._again = lambda: self.target(target)
        if build_system(self._core) is None:
            return NO_BUILD
        model = self._core.commands.run(build_command(self._core, "model"))
        if (script := script_of(self._core, model, target)) is not None and script.type == SCRIPT:
            return self._node_command(script, of_target(target), target)
        if script is not None and script.type == EMULATED and self._core.firmware is not None:
            return self._built("build") or self._core.firmware.debug_emulated()
        if model is None:
            return NO_BUILD_FOLDER
        if script is not None and script.type == "executable":
            return f"{target} is made for another machine, and Candide does not debug Rust there yet: Run starts it as .cargo/config.toml says"
        executable = executable_path(model, target)
        if executable is None:
            return f"{target} is not an executable target"
        language = language_of_build(self._core)
        adapter = debug_adapters.first_available(language) if language else None
        if adapter is None:
            return not_installed(language.display_name if language else "C++")
        if (failure := self._built("build_target", target=target)) is not None:
            return failure
        folder = folder_of(model, target)
        context = {"exe": str(executable), "build": str(folder), "root": str(self._core.workspace.root)}
        launch, cwd = self._as_wanted(of_target(target), debug_adapters.fill(adapter.launch, context), folder, {})
        return self._begin(adapter, launch, cwd, f"Debugging {target}", Start(tab=self._terminal_for(of_target(target), adapter, target)))

    def build_test(self, name: str) -> str | None:
        """Build the program a test of Meson, CMake or Cargo runs, then debug it as the test: with its arguments, folder and
        environment. A test of JavaScript is debugged in what runs it."""
        self._again = lambda: self.build_test(name)
        if build_system(self._core) == "node":
            return self._node_command(self._core.commands.run("node.test_command", name=name))
        own = builds_its_tests(self._core)
        if own and (failure := self._built("build_test", name=name)) is not None:
            return failure
        found = test_of(self._core, name)
        if isinstance(found, str):
            return found
        model, test = found
        targets = targets_of(model, test)
        if not own and not any(executable_path(model, target) == pathlib.Path(test.command[0]) for target in targets):
            return f"{name} is started by {pathlib.PurePath(test.command[0]).name}, not by a program of this project: it cannot be debugged from here"
        language = language_of_build(self._core)
        adapter = debug_adapters.first_available(language) if language else None
        if adapter is None:
            return not_installed(language.display_name if language else "C++")
        for target in targets:
            if (failure := self._built("build_target", target=target)) is not None:
                return failure
        folder = model.folder / test.folder
        launch = debug_adapters.fill(adapter.launch, {"exe": test.command[0], "build": str(folder), "root": str(self._core.workspace.root)})
        said = {"args": list(test.command[1:]), "env": {**OWN_COLOURS, **dict(test.environment)}}
        return self._begin(adapter, {**launch, **{key: value for key, value in said.items() if value}}, folder, f"Debugging {name}")

    def running(self, pid: int) -> str | None:
        """Debug a program that runs already, by the number of its process (monitor.programs has them). It goes on running when
        debugging stops. An agent can only join what was started from here."""
        self._again = functools.partial(self._ask_again, "debug.running", pid=pid)
        if why := processes.not_for_an_agent(pid):
            return why
        if (program := processes.find(pid, self._core.workspace.root)) is None:
            return f"No program of yours to debug has the number {pid}"
        if why := processes.refusal():
            return why
        language = language_of_running(self._core, program)
        if language is None:
            return not_installed("Python" if program.is_python else "C++")
        joining = [each for each in language.debuggers if each.attach]
        if (adapter := next((each for each in joining if debug_adapters.resolve(each) is not None), None)) is None:
            return not_installed(language.display_name)
        said = {key: pid if value == "{pid}" else value for key, value in adapter.attach.items()}
        title = f"Debugging {program.name[:_MOST_TITLE]} ({pid})"
        return self._begin(
            adapter, {"request": "attach", **said}, self._core.workspace.root, title, Start(joined=True, outside=not processes.is_started_here(pid))
        )

    def crashes(self) -> list[Crash]:
        """The project's programs that crashed and left a core file, the last first."""
        return crashes_of(self._core.workspace.root)

    def crash(self, path: str = "", pid: int = 0) -> str | None:
        """Look into a program that crashed: where it was, its call stack and its variables, from its core file (`path`), or from what systemd
        kept of the process `pid`. Nothing runs. An agent can only read those of the project's programs."""
        self._again = None
        if is_network_path(path):
            return "That file is on another computer"
        if not Trust().trusts(self._core.workspace.root):
            return "A debugger loads the project's programs to read a crash: trust this folder first"
        is_outside = not is_of_project(self._core.workspace.root, path, pid)
        if is_outside and CALLER.get() is not None:
            return "That crash is not of a program of this project: only the user opens it"
        try:
            core = core_kept_of(pid, _crash_folder(), self._core.workspace.root) if pid else self._core.workspace.root / path
        except OSError as error:
            return f"The crash cannot be read: {error}"
        if not is_core_file(core):
            return f"{core.name} is not the core file of a program"
        language = self._core.languages.get("cpp")
        reading = [each for each in (language.debuggers if language else []) if each.helper in ("gdb", "lldb")]
        if (adapter := next((each for each in reading if debug_adapters.resolve(each) is not None), None)) is None:
            return not_installed(language.display_name if language else "C++")
        launch = {"request": "attach", "coreFile": str(core)}
        return self._begin(adapter, launch, self._core.workspace.root, f"The crash of {path or pid}", Start(joined=True, outside=is_outside))

    def kernel(self, title: str, waits: Callable[[int], None], again: Callable[[], None], stop: Callable[[], None], stop_at: tuple[str, int] | None = None) -> str | Callable[[], None]:
        """Debug code of a kernel, which connects to the port `waits` is told. `again`: starts over. `stop`: what Stop does. Returns what ends this session, and
        no other, or why there is none."""
        language = self._core.languages.get("python")
        if (adapter := debug_adapters.first_available(language) if language else None) is None:
            return not_installed(language.display_name if language else "Python")
        launch = {"type": "python", "request": "attach", "listen": {"host": "127.0.0.1", "port": 0}, "justMyCode": True}
        self._again = lambda: again() if CALLER.get() is None else "Not restarted: notebook.run_script runs a cell, and asks the user"
        self._begin(adapter, launch, self._core.workspace.root, title, Start(joined=True, waits=waits, stop_at=stop_at))
        self._ending = stop
        return self._session.stop

    def attach(
        self, adapter: Debugger, launch: dict, title: str, again: str, env: dict[str, str] | None = None, chip: Chip | str | None = None
    ) -> Callable[[], None]:
        """Debug a program that is on a board. `again`: the command that starts over ("": what did it last time). `chip`: its registers, or why they are not known.
        Returns what ends this session, and no other."""
        if again:
            self._again = functools.partial(self._ask_again, again)
        self._begin(adapter, launch, self._core.workspace.root, title, Start(env=env, on_board=True, chip=chip))
        return self._session.stop

    def _ask_again(self, command: str, **arguments) -> str | None:
        if CALLER.get() is not None:
            return f"Not restarted: {command} does it, and asks the user"
        return self._core.commands.run(command, **arguments)

    def _node_command(self, script: Target, options: str = "", tab: str = "") -> str | None:
        """Debug what a command starts of JavaScript. `options`: whose the user's own are ("" for a test), and `tab` its terminal's name."""
        root, language = self._core.workspace.root, self._core.languages.get("javascript")
        if not Trust().trusts(root):
            return f"{script.name} is the project's code: trust this folder first"
        if why := debug_adapters.refusal(language) if language else "":
            return why
        if (adapter := debug_adapters.first_available(language) if language else None) is None:
            return not_installed(language.display_name if language else "JavaScript")
        launch = debug_adapters.fill(adapter.launch, {"path": "", "root": str(root), "node": script.command[0]})
        del launch["program"]
        cwd, env = pathlib.Path(script.folder), {**({} if options else OWN_COLOURS), **dict(script.environment)}
        launch |= {"runtimeArgs": list(script.command[1:]), "cwd": str(cwd), "env": env}
        if options:
            launch, cwd = self._as_wanted(options, launch, cwd, env)
        return self._begin(adapter, launch, cwd, f"Debugging {script.name}", Start(tab=self._terminal_for(options, adapter, tab) if options else ""))

    def _terminal_for(self, program: str, adapter: Debugger, tab: str) -> str:
        """The tab its program is to run in, "" when the user does not want one or there is none."""
        if not self._core.run_options.of(program).terminal or self._core.run_in_terminal is None:
            return ""
        if adapter.in_terminal is None:
            self._core.post(lambda: self._core.set_status(f"{adapter.name} cannot run it in the Terminal panel: what it asks for cannot be answered"))
            return ""
        return tab

    def _as_wanted(self, name: str, launch: dict, cwd: pathlib.Path, env: dict[str, str]) -> tuple[dict, pathlib.Path]:
        """The launch, and the folder, with the options the user keeps for the program."""
        words, given, folder = self._core.run_options.of(name).wanted(self._core.workspace.root, cwd, self._core.shown_file())
        said = {"args": words, "env": {**env, **given}, "cwd": str(folder) if folder != cwd else launch.get("cwd")}
        return {**launch, **{key: value for key, value in said.items() if value}}, folder

    def resume(self) -> str | None:
        return self._moved(lambda session, thread: session.resume(thread))

    def step_over(self) -> str | None:
        return self._moved(lambda session, thread: session.step_over(thread))

    def step_into(self) -> str | None:
        return self._moved(lambda session, thread: session.step_into(thread))

    def step_out(self) -> str | None:
        return self._moved(lambda session, thread: session.step_out(thread))

    def step_over_instruction(self) -> str | None:
        """Go on to the next machine instruction, without entering the calls it makes, when the debugger can."""
        return self._moved_by_instruction(lambda session, thread: session.step_over(thread, by_instruction=True))

    def step_instruction(self) -> str | None:
        """Go on to the next machine instruction, into the call it makes, when the debugger can."""
        return self._moved_by_instruction(lambda session, thread: session.step_into(thread, by_instruction=True))

    def pause(self) -> str | None:
        session = self._live()
        return None if session is not None and session.pause() else "Nothing is debugged"

    def restart(self) -> str | None:
        """Restart the debugged program. Through the adapter when it can, else by stopping the
        session and making the same start again (a target is built again). Refused while a
        build runs."""
        if self._building:
            return "A build is running: not restarting"
        session = self._live()
        if session is not None and not self._on_board and not self._joined and session.restart():
            return None
        return "Nothing to restart" if self._again is None else self._again()

    def run_to_cursor(self) -> str | None:
        """Continue the paused program until the caret's line in the shown file."""
        session = self._live()
        if session is None or self._core.debugger.state.status != "paused":
            return "Not paused"
        located = self._located(None, None)
        if isinstance(located, str):
            return located
        return None if session.run_to(*located) else "Not paused"

    def toggle_exception_filter(self, filter_id: str) -> str:
        """Break on an exception kind the debug adapter offers ("raised", "uncaught"…), or stop
        breaking on it; the choice is kept for the project."""
        now = self._core.exception_filters.toggle(filter_id)
        if now is None and self._live() is None:
            return "No debug session is running: the adapter offers the filters"
        if now is None:
            return f"No exception filter {filter_id!r}"
        return "on" if now else "off"

    def stop(self) -> str:
        """Stop the debugged program, or the build it waits for."""
        if self._ending is not None and self._live() is not None:
            self._ending()
            return "stopped"
        return "stopped" if self.cancel_running() else "Nothing is running"

    def cancel_running(self) -> bool:
        """Ends the target's build and the session; True when there was either."""
        building = self._building
        if building:
            self._stopped = True
            self._core.commands.run(build_command(self._core, "cancel"))
        session = self._live()
        if self._session is not None:
            self._session.stop()
        return session is not None or building

    def toggle_breakpoint(self, path: str | None = None, line: int | None = None) -> str:
        """Toggle a breakpoint on a line (0-based) of a file; without them, on the caret's line
        in the shown file."""
        located = self._located(path, line)
        if isinstance(located, str):
            return located
        return "set" if self._core.breakpoints.toggle(*located) else "cleared"

    def _located(self, path: str | None, line: int | None) -> tuple[str, int] | str:
        """The breakpoint key (file as the editor keys it, line) of the arguments, or why there is none."""
        if path is None or line is None:
            here = self._core.current_line()
            if here is None:
                return "Open a file first"
            path, line = here
        return self._key(path), line

    def _edited(self, path: str | None, line: int | None, fields: dict) -> str:
        located = self._located(path, line)
        if isinstance(located, str):
            return located
        key, at = located
        cleared = all(value in ("", True) for value in fields.values())
        if cleared and self._core.breakpoints.get(key, at) is None:
            return "No breakpoint on that line"
        return self._core.breakpoints.edit(key, at, **fields).describe() or "plain breakpoint"

    def edit_breakpoint(
        self,
        path: str | None = None,
        line: int | None = None,
        condition: str | None = None,
        hit_condition: str | None = None,
    ) -> str:
        """Set the condition and/or the hit count (such as ">= 3") of the breakpoint on a line
        (0-based) of a file, making the breakpoint when there is none; an empty text clears
        it. Without a line: the caret's line in the shown file."""
        fields = {"condition": condition, "hit_condition": hit_condition}
        return self._edited(path, line, {name: text for name, text in fields.items() if text is not None})

    def add_logpoint(self, path: str | None = None, line: int | None = None, message: str = "") -> str:
        """Make the breakpoint on a line a log point: it prints the message, with {expression}
        replaced by its value, instead of stopping. An empty message makes it a plain breakpoint."""
        return self._edited(path, line, {"log_message": message})

    def toggle_breakpoint_enabled(self, path: str | None = None, line: int | None = None) -> str:
        """Disable the breakpoint on a line (it stays, but is not sent), or enable it again."""
        located = self._located(path, line)
        if isinstance(located, str):
            return located
        key, line = located
        held = self._core.breakpoints.get(key, line)
        if held is None:
            return "No breakpoint on that line"
        self._core.breakpoints.edit(key, line, enabled=not held.enabled)
        return "disabled" if held.enabled else "enabled"

    def state(self, wait: float = 0.0) -> dict:
        """Where the debugged program is: status ("idle", "starting", "running", "paused" or "ended"),
        the exception it stopped on, its call stack (1-based lines), the variables of the selected
        frame, the breakpoints, and what each thread of a C or C++ program waits for (`waits`: a deadlock is said there). `wait`: after debug.continue or a step, the seconds (at most 60)
        to wait for the program to pause or end."""
        debugger = self._core.debugger
        until = time.monotonic() + min(wait, _MOST_WAIT)
        while debugger.state.status in ("starting", "running") and time.monotonic() < until:
            time.sleep(0.05)
        now = debugger.state
        if self._is_closed_to_the_caller():
            return {"status": now.status, "text": _NOT_FOR_AGENTS}
        paused = now.status == "paused"
        frames = now.frames if paused else ()
        return {
            "status": now.status,
            "text": now.text,
            "exception": now.exception,
            "stack": [f"{frame.path}:{frame.line + 1} {frame.name}" for frame in frames[:_MOST_FRAMES]],
            "variables": self._variables() if frames else {},
            "breakpoints": self._breakpoint_places(),
            "waits": self._waits(now) if paused else [],
        }

    def _waits(self, now: DebugState) -> list[str]:
        try:
            waits = self._core.debugger.waits().result(_EVALUATE_TIMEOUT)
        except Exception as error:
            return [f"not known: {error or type(error).__name__}"]
        names = names_of(now.threads)
        name_of = lambda thread: names.get(thread, "a thread")
        deadlock = said_of_circle(circle(waits), waits, name_of)
        return ([deadlock] if deadlock else []) + [f"{name_of(wait.thread)} {said_of(wait, name_of)}" for wait in waits]

    def _is_closed_to_the_caller(self) -> bool:
        return self._is_outside and CALLER.get() is not None

    def _variables(self) -> dict[str, dict[str, str]]:
        """Scope -> name -> value, of the selected frame; what the adapter is slow to say is left out."""
        debugger = self._core.debugger
        frame = debugger.frame_id if debugger.frame_id is not None else debugger.state.shown.id
        try:
            scopes = self._session.scopes(frame).result(_EVALUATE_TIMEOUT)[:_MOST_SCOPES]  # without the registers of a chip
            return {
                scope.name: {
                    variable.name: variable.value[:_MOST_VALUE]
                    for variable in debugger.variables(scope.ref).result(_EVALUATE_TIMEOUT)[:_MOST_VARIABLES]
                }
                for scope in scopes
            }
        except Exception as error:
            return {"unavailable": {"reason": str(error) or type(error).__name__}}

    def _breakpoint_places(self) -> list[str]:
        held = self._core.breakpoints
        return [
            f"{path}:{line + 1}" + (f" ({said})" if (said := held.get(path, line).describe()) else "")
            for path in held.paths()
            for line in held.lines(path)
        ]

    def evaluate(self, expression: str) -> str:
        """Evaluate an expression in the paused program's selected frame; its result as text."""
        if self._core.debugger.state.status != "paused":
            return "Not paused"
        if self._is_closed_to_the_caller():
            return _NOT_FOR_AGENTS
        # On a board, the debugger's own commands also write it, which an agent asks for each time.
        only_an_expression = self._on_board and CALLER.get() is not None
        future = self._core.debugger.evaluate(expression, context="watch" if only_an_expression else "typed")
        try:
            return future.result(_EVALUATE_TIMEOUT).value
        except TimeoutError:
            raise TimeoutError(f"the debug adapter did not answer within {_EVALUATE_TIMEOUT:g} s") from None

    def add_watch(self, expression: str) -> str:
        """Watch an expression: it is evaluated at every stop and frame change."""
        return "added" if self._core.debugger.add_watch(expression) else "already watched"

    def remove_watch(self, expression: str) -> str:
        """Stop watching an expression."""
        return "removed" if self._core.debugger.remove_watch(expression) else "not watched"

    def stop_on_change(self, expression: str, on: bool = True) -> str:
        """Stop the paused program each time a value of the selected frame changes, until it ends: a variable, a member, an element. The processor
        watches a few at once, of 8 bytes. `on`: False to stop no more for it."""
        if self._is_closed_to_the_caller():
            return _NOT_FOR_AGENTS
        self._core.debugger.stop_on_change(expression, on).result(_EVALUATE_TIMEOUT)
        return f"stops when {expression} changes" if on else f"no longer stops when {expression} changes"

    def set_value(self, expression: str, value: str, holder: int = 0, name: str = "") -> str:
        """Change a value of the paused program: a variable, a member, an element, the expression of a watch. `value` is written as the
        language of the program writes it ("5", "\"text\"", "{1, 2}"), and the answer says what the debugger reads afterwards. `holder`: the
        reference of the row the value is in, and `name`: the name the debugger gave it there, for the debuggers that change a variable where
        it is; without them the expression itself is set."""
        if self._is_closed_to_the_caller():
            return _NOT_FOR_AGENTS
        if self._on_board and CALLER.get() is not None:
            raise ValueError(f"cannot change {expression}: {WHY_NOT}")
        try:
            now = self._core.debugger.set_value(expression, value, holder, name).result(_EVALUATE_TIMEOUT)
        except Exception as error:
            return f"cannot change {expression}: {str(error) or 'the debugger did not answer'}"
        return f"{expression} is now {now}"

    def memory(self, expression: str, count: int = 0) -> str:
        """The bytes of a value of the paused program, or of what a pointer leads to, or at an address (0x20000000), as a hexadecimal dump.
        `count`: how many bytes; 0 for enough of them."""
        if self._is_closed_to_the_caller():
            return _NOT_FOR_AGENTS
        found = self._core.debugger.memory(expression, count).result(_EVALUATE_TIMEOUT)
        return "\n".join([f"{found.about or expression}, at {found.address:#x}", *hex_dump(found.address, found.data)])

    def instructions(self, before: int = 8, after: int = 16) -> str:
        """The instructions of the paused program round where it is, one a line: an arrow where it is, and the line of the code
        that each comes from. `before`: how many above it, `after`: how many below, each at most 200."""
        if self._is_closed_to_the_caller():
            return _NOT_FOR_AGENTS
        session = self._live()
        if session is None:
            return "Not paused"
        if not session.has_instructions:
            return _NO_INSTRUCTIONS
        frame = self._frame_to_look_at(session)
        if frame is None:
            return "Not paused"
        found = session.instructions(frame, *_most_round(before, after)).result(_EVALUATE_TIMEOUT)
        return "\n".join(instruction_lines(found))

    def _frame_to_look_at(self, session: DebugSession) -> Frame | None:
        """The frame the window chose, of the thread it belongs to, else the top one."""
        debugger = self._core.debugger
        thread = debugger.thread_id or debugger.state.thread
        if thread is None:
            return None
        frames = session.frames(thread).result(_EVALUATE_TIMEOUT)
        return next((each for each in frames if each.id == debugger.frame_id), frames[0] if frames else None)

    def toggle_inline_values(self) -> str:
        """Show or hide the variables' values after the lines of the paused function."""
        return "on" if self._core.debugger.toggle_inline_values() else "off"

    def _key(self, path: str) -> str:
        """The path as the editor keys it: relative to the workspace."""
        try:
            return pathlib.Path(path).relative_to(self._core.workspace.root).as_posix()
        except ValueError:
            return path

    def install_adapter(self, language: str, adapter: str) -> str:
        """Install a debug adapter of a language into Candide's tools environment."""
        debugger = _named(self._core.languages.get(language), adapter)
        debug_adapters.install(debugger)
        return f"{adapter} installed"

    def _live(self) -> DebugSession | None:
        session = self._session
        return session if session is not None and not session.ended else None

    def _moved(self, move) -> str | None:
        session = self._live()
        return None if session is not None and move(session, self._core.debugger.thread_id) else "Not paused"

    def _moved_by_instruction(self, move) -> str | None:
        session = self._live()
        if session is not None and not session.steps_by_instruction:
            return _NO_STEP
        return self._moved(move)

    def _makes_python_modules(self) -> bool:
        """Whether the build makes what the project's Python imports."""
        folder = self._core.workspace.active_build
        return folder is not None and bool(folder.python_paths) and build_system(self._core) is not None

    def _built(self, action: str, **what: str | bool) -> str | None:
        """None once it is built; otherwise why it is not."""
        what |= {"for_debugger": True} if build_system(self._core) == "go" else {}
        self._stopped = False
        self._building = True
        try:
            build = self._core.commands.run(build_command(self._core, action), **what)
        finally:
            self._building = False
        if self._stopped:
            return "stopped"
        if build.exit_code != 0 or build.cancelled:
            return f"Not started: {build}"
        return None

    def _begin(self, adapter: Debugger, launch: dict, cwd, title: str, start: Start = Start()) -> None:
        """`start.joined`: it runs already, maybe from the Run panel: that one is not stopped then."""
        argv = debug_adapters.resolve(adapter)
        self._is_outside = self._is_outside or start.outside
        if self._session is not None:
            self._session.stop()
        if not start.joined:
            self._stop_run()
        run = self._core.output.start(title, channel=RUN_CHANNEL, cwd=pathlib.Path(cwd))
        session = DebugSession(
            argv,
            cwd,
            start.env,
            debug_adapters.with_views(adapter, {**launch, **adapter.in_terminal} if start.tab else launch),
            self._core.breakpoints,
            self._core.workspace.root,
            lambda state: self._changed(run, session, state),
            lambda lines: None if session.ended else self._core.output.write(run, lines),
            self._core.exception_filters,
            functools.partial(self._run_in_terminal, start.tab) if start.tab else None,
            reads_only=start.on_board,
            helper=adapter.helper,
            waits=start.waits,
            stop_at=start.stop_at,
            stops=adapter.stops,
            **({"registers_at": functools.partial(registers_at, start.chip)} if start.on_board else {}),
        )
        self._session, self._on_board, self._joined, self._ending = session, start.on_board, start.joined, None
        self._core.debugger.source = WithBoard(session, start.chip) if start.on_board else session
        session.start()
        self._is_outside = start.outside  # not sooner: until then the last session's state shows

    def _run_in_terminal(self, tab: str, argv: list[str], cwd: pathlib.Path, env: dict[str, str]) -> None:
        show = self._core.run_in_terminal
        if show is None:
            raise ValueError("the window that has the terminals was closed")
        self._core.post(lambda: show(tab, argv, cwd, env))

    def _stop_run(self) -> None:
        if "run.stop" in {info.name for info in self._core.commands.list()}:
            self._core.commands.run("run.stop")

    def _changed(self, run: int, session: DebugSession, state: DebugState) -> None:
        if state.status == "ended":
            self._core.output.finish(run, state.text, "error" if state.failed else "muted")
            self._core.breakpoints.reset_verification()
            shutil.rmtree(_crash_folder(), ignore_errors=True)  # a core file is as large as the program was
            if session is self._session:
                self._core.exception_filters.offer([])
        if session is self._session:
            self._core.debugger.publish(state)

    def _filters_changed(self) -> None:
        session = self._live()
        if session is not None:
            session.set_exception_filters()

    def _breakpoints_changed(self, path: str, _lines: list[int]) -> None:
        session = self._live()
        if session is not None:
            session.set_breakpoints(path)


def _crash_folder() -> pathlib.Path:
    """Of this Candide: another one may read another crash."""
    return user_state() / "crash" / str(os.getpid())


def _named(language: Language | None, name: str) -> Debugger:
    debugger = next((each for each in (language.debuggers if language else []) if each.name == name), None)
    if debugger is None:
        raise ValueError(f"no debugger {name!r} for that language")
    return debugger


def _most_round(before: int, after: int) -> tuple[int, int]:
    """At most 200 instructions above and below the one the program is at, and never fewer than none."""
    return max(0, min(before, _MOST_INSTRUCTIONS)), max(0, min(after, _MOST_INSTRUCTIONS))


def instruction_lines(instructions: list[Instruction]) -> list[str]:
    """One line each: an arrow where the program is, and the line of the code only where it changes."""
    lines: list[str] = []
    place = ""
    for each in instructions:
        arrow = "\u2192" if each.here else " "
        said = f"{each.path}:{each.line}" if each.path and each.line is not None else each.path
        changed = f"    {said}" if said and said != place else ""
        place = said
        lines.append(f"{arrow} {each.address:#x}  {each.text}{changed}")
    return lines


def activate(core: Core):
    return DebugPlugin(core).cancel_running
