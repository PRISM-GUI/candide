"""Running a program into the Run panel: the current file through its language's run command,
or an executable target once its build succeeds. Run Again repeats the last one; Stop ends it."""

import contextlib
import os
import pathlib
import queue
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace

from candide.core import memory_checks, npm, programs, python_choice
from candide.core.build_system import NO_BUILD, NO_BUILD_FOLDER, build_command, build_system
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.fortran_modules import compiled_with
from candide.core.languages import Language
from candide.core.location import Location, Position, Range
from candide.core.python_env import names_its_needs, uv_program
from candide.core.run_as_module import as_module, package_root
from candide.core.run_options import RunOptions, name_of_target, of_target
from candide.core.web_app import web_app
from candide.core.runner import RunHandle
from candide.core.trust import Trust
from candide.core.workspace import environment_python, project_python
from candide.core.typed_program import TypedProgram
from candide.plugins.conversations import Conversations
from candide.plugins.meson_jobs import Finished, Jobs
from candide.plugins.build_model import EMULATED, BuildModel, Target, Test, importable_from, targets_of
from candide.plugins.compiler_output import diagnostics
from candide.plugins.failing_place import broken_memory
from candide.plugins.go import GoPlugin
from candide.plugins.run_answers import RunAnswers, with_last_lines
from candide.plugins.project_setup import languages_of

RUN_CHANNEL = "run"
# One program at a time: a new run cancels the one before it, whatever it was.
_KEY = "run"
# Stop terminates the program, and kills it when it has not gone after this many seconds.
_NO_VALGRIND = "valgrind is not installed: File > Set Up Tools says how to get it"
_GRACE_SECONDS = 2.0
_LOOK_SECONDS = 0.5  # how often it is seen that the window was closed
MEMORY_SOURCE = "run.memory"  # whose problems: what a program did wrong with its memory
_COMPILED = "run.file"  # whose problems: a file compiled alone
_SUFFIX = ".exe" if os.name == "nt" else ""


def exit_line(finished: Finished) -> str:
    return "stopped" if finished.cancelled else f"exited with code {finished.exit_code}"


def answer_of(finished: Finished) -> str:
    """Of a program that an agent may have asked for."""
    return with_last_lines(exit_line(finished), finished)


def executable_path(model: BuildModel, name: str) -> pathlib.Path | None:
    """Where the executable target `name` of the build folder is; None for any other target."""
    for target in model.targets:
        if target.name == name and target.type == "executable" and target.filenames:
            return model.folder / target.filenames[0]
    return None


def command_of(model: BuildModel, name: str) -> Target | None:
    """The target `name` when a command runs it, and no program of its own."""
    return next((target for target in model.targets if target.name == name and target.command), None)


def script_of(core: Core, model: BuildModel | None, name: str) -> Target | None:
    """The same, or a script beside what the build makes."""
    own = command_of(model, name) if model is not None else None
    return own or next((script for script in core.scripts_beside() if script.name == name), None)


def folder_of(model: BuildModel, name: str) -> pathlib.Path:
    """Where the target `name` runs."""
    said = next((target.folder for target in model.targets if target.name == name), "")
    return pathlib.Path(said) if said else model.folder


def target_made_of(core: Core, path: str) -> str | None:
    """The program that the build makes of this file: Cargo's src/main.rs, or an example."""
    model = core.commands.run(build_command(core, "model")) if build_system(core) else None
    return next((target.name for target in model.targets if target.source == path and target.type != "benchmark"), None) if model else None


def language_of_build(core: Core) -> Language | None:
    """What the project's programs are debugged as. One with Fortran in it, as Fortran: gdb first, for lldb does not read it."""
    if (written_in := {"cargo": "rust", "go": "go", "node": "javascript"}.get(build_system(core))) is not None:
        return core.languages.get(written_in)
    return core.languages.get("fortran" if languages_of(core)["fortran"] else "cpp")


def builds_its_tests(core: Core) -> bool:
    """Whether the build system has a command for the program of a test, which is no target: Cargo's."""
    return any(info.name == build_command(core, "build_test") for info in core.commands.list())


def test_of(core: Core, name: str) -> tuple[BuildModel, Test] | str:
    """The test `name` of the active build folder, with the command that runs it; or why there is none."""
    if build_system(core) is None:
        return NO_BUILD
    model = core.commands.run(build_command(core, "model"))
    if model is None:
        return NO_BUILD_FOLDER
    test = next((test for test in model.tests if test.name == name), None)
    if test is None:
        return f"No test of the build folder is named {name}"
    return (model, test) if test.command else f"What {name} runs is not known before the project is built: build it, then try again"


def python_env(core: Core, path: str = "") -> dict[str, str]:
    """The project's Python environment as a terminal activates it, so that the programs it installed are found by name; the build folder's
    extension modules first, as the language server sees them. `path`: the Python file that runs, whose own package is imported by its name
    there, the way the project's tests import it."""
    folder = core.workspace.active_build
    paths = [str(each) for each in importable_from(folder.python_paths)] if folder is not None else []
    root = core.workspace.root
    own = package_root(root, path) if path else None
    inherited = os.environ.get("PYTHONPATH")
    added = [*paths, *([str(own)] if own is not None else [])]
    modules = {"PYTHONPATH": os.pathsep.join([*added, *([inherited] if inherited else [])])} if added else {}
    return {**(environment_of(root) if Trust().trusts(root) else {}), **modules}  # else its .venv could bring a program named as one of the system's


def built_first(core: Core) -> dict[str, str]:
    """For what runs in the project's folder: Python would import the sources of a package from there, without the modules the build made."""
    built = python_env(core).get("PYTHONPATH", "")
    return {"CANDIDE_BUILT": built} if built else {}


def environment_of(root: pathlib.Path) -> dict[str, str]:
    """As in a terminal where the project's Python environment is activated."""
    return {} if (python := environment_python(root)) is None else python_choice.activated(python, os.environ)


def kind_of(path: str, language: Language | None) -> str:
    if language is not None:
        return language.display_name
    return pathlib.PurePath(path).suffix or "these"


def node_of(root: pathlib.Path) -> str:
    """The user's; else the one Candide brings."""
    return programs.find("node", outside=[root]) or npm.node()


@dataclass(frozen=True)
class Built:
    executable: pathlib.Path
    folder: pathlib.Path  # where it runs


@dataclass(frozen=True)
class Program:
    """All that is needed to start it."""

    argv: list[str]
    cwd: pathlib.Path
    env: dict[str, str]


def _watched(valgrind: str, program: Program) -> Program:
    return replace(program, argv=[*memory_checks.valgrind(valgrind), *program.argv])


class RunPlugin:
    def __init__(self, core: Core):
        self._core = core
        self._jobs = Jobs(
            core.runner,
            core.output,
            channel=RUN_CHANNEL,
            summarize=exit_line,
            grace=_GRACE_SECONDS,
        )
        self._made = tempfile.TemporaryDirectory(prefix="candide-", ignore_cleanup_errors=True)  # what `compiled` makes
        self._last: Callable[[], str] | None = None
        self._aside: RunHandle | None = None
        self._stop_answered: Callable[[], None] | None = None  # ends the program that runs where the user answers it
        self._told_broken = True  # of the last run; at first, what a session before kept
        self._building = False  # a target's build is running, and so Stop has it to cancel
        self._stopped = False  # Stop came while a target was building: it must not start
        for name, function, mutating in (
            ("run.file", self.file, True),
            ("run.target", self.target, True),
            ("run.find_errors", self.find_errors, True),
            ("run.find_test_errors", self.find_test_errors, True),
            ("run.again", self.again, True),
            ("run.own", self.own, True),
            ("run.own_commands", self.own_commands, False),
            ("run.options", self.options, False),
            ("run.set_options", self.set_options, True),
            ("run.stop", self.stop, False),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def file(self, path: str, arguments: str | None = None) -> str:
        """Run a file with its language's run command, from the project's root. `arguments`, as typed in a shell, go to it
        this time only; without them, those the user keeps for it (run.options)."""
        language = self._core.languages.for_path(path)
        if language is not None and (make := self._core.makers.get(language.name)) is not None:
            answer = self.repeatable(lambda: make(path), again=lambda: self.file(path, arguments))
            if answer is not None:
                return answer
            return self._go(lambda: self.program_of_file(path, arguments), path)  # the file is none of its business
        made_by_build = language is not None and (not language.run or language is language_of_build(self._core))
        if made_by_build and (target := target_made_of(self._core, path)):
            return self.target(target, arguments)
        return self._go(lambda: self.program_of_file(path, arguments))

    def target(self, target: str, arguments: str | None = None) -> str:
        """Build an executable target of the active build folder, then run it there; or run a script or a benchmark of the project. `arguments`, as typed in a shell, go to
        it this time only; without them, those the user keeps for it (run.options)."""
        started = self.ready(target)
        return started if isinstance(started, str) else self._go(lambda: self.as_wanted(of_target(target), started, arguments))

    def find_errors(self, target: str) -> str:
        """Build an executable target, then run it under valgrind, which needs no other build but is slow (20 times or so): memory
        used wrongly, values never set and leaks are in Problems, at the project's line. Linux only."""
        if (watcher := self._valgrind()) is None:
            return _NO_VALGRIND
        started = self.ready(target)
        if isinstance(started, str):
            return started
        return self._go(lambda: _watched(watcher, self.as_wanted(of_target(target), started)))

    def find_test_errors(self, name: str) -> str:
        """Build what a test of Meson, CMake or Cargo runs, then run it as they do, but under valgrind and without its time limit: what
        run.find_errors says of a program. Linux only."""
        if (watcher := self._valgrind()) is None:
            return _NO_VALGRIND
        found = self.built_test(name)
        if isinstance(found, str):
            return found
        model, test = found
        return self._go(lambda: _watched(watcher, Program(list(test.command), model.folder / test.folder, dict(test.environment))))

    def _valgrind(self) -> str | None:
        return programs.find("valgrind", outside=[self._core.workspace.root])

    def own(self, name: str) -> str:
        """Run one of the commands the user keeps for this project (run.own_commands), in their shell."""
        return self._go(lambda: self.own_program(name))

    def own_commands(self) -> dict[str, str]:
        """The commands the user keeps for this project: what each runs, by its name."""
        return {name: command.line for name, command in self._core.own_commands.all().items()}

    def own_program(self, name: str) -> Program | str:
        root = self._core.workspace.root
        if (command := self._core.own_commands.all().get(name)) is None:
            return f"There is no command {name}"
        if not Trust().trusts(root):
            return f"{name} may be the project's: trust this folder first"
        env = environment_of(root) | command.variables(root, self._core.shown_file())
        return Program(command.argv(self._core.settings.current.shell, root), command.cwd(root), env)

    def options(self, program: str) -> dict[str, str | bool]:
        """How a program runs, is debugged and is profiled: its arguments, variables and folder. `program`: a file's path, or
        `target:NAME`."""
        return asdict(self._core.run_options.of(program))

    def set_options(self, program: str, arguments: str = "", variables: str = "", folder: str = "", terminal: bool = False) -> str:
        """Keep how a program runs from now on, whoever starts it: a file's path, or `target:NAME`. `arguments` as typed in a
        shell, `variables` as `NAME=value OTHER=value`, `folder` from the project's ("": the program's own), `terminal`: in
        the Terminal panel when the user runs it, for one that asks for something. `{file}` in them stands for the file the
        user looks at, `{project}` for the project's folder."""
        options = RunOptions(arguments, variables, folder, terminal)
        root = self._core.workspace.root
        options.wanted(root, root, shown=".")
        self._core.run_options.keep(program, options)
        return "kept"

    def program_of(self, program: str) -> Program | str:
        """What runs a program: a file's path, or `target:NAME`; or why nothing does."""
        if (target := name_of_target(program) or target_made_of(self._core, program)) is None:
            return self.program_of_file(program)
        started = self.ready(target)
        return started if isinstance(started, str) else self.as_wanted(program, started)

    def program_of_file(self, path: str, arguments: str | None = None) -> Program | str:
        """What runs a file; or why nothing does."""
        language = self._core.languages.for_path(path)
        if language is not None and language.compile:
            program = self.compiled(path, language)
            return program if isinstance(program, str) else self.as_wanted(path, Program([str(program)], self._core.workspace.root, {}), arguments)
        if language is None or not language.run:
            return f"No way to run {kind_of(path, language)} files"
        root = self._core.workspace.root
        if language.name == "python" and names_its_needs(root / path):
            if (uv := uv_program()) is None:
                return f"{path} names the packages it needs, and uv is what installs them: see File > Set Up Tools"
            return self.as_wanted(path, Program([uv, "run", "--script", path], root, {}), arguments)
        module = as_module(root, path) if language.name == "python" else None
        served = web_app(root, path) if language.name == "python" and not self._words_for(path, arguments) else None
        named = served.after_python(path) if served is not None else [path] if module is None else ["-m", module.name]
        argv = [word for part in language.run for word in (named if part == "{path}" else [part.format(python=project_python(root), node=node_of(root), path=path)])]
        env = GoPlugin.env if language.name == "go" else python_env(self._core, path if module is None else "")
        env = env if module is None else module.importable(env)
        return self.as_wanted(path, Program(argv, root, env), arguments)

    def _words_for(self, path: str, arguments: str | None) -> str:
        return (self._core.run_options.of(path).arguments if arguments is None else arguments).strip()

    def compiled(self, path: str, language: Language) -> pathlib.Path | str:
        """The program a compiler makes of one file alone; or why there is none."""
        if build_system(self._core) not in (None, "node"):
            return f"The build does not make a program of {path} alone: run a target"
        root = self._core.workspace.root
        if (compiler := programs.find(language.compile[0], outside=[root])) is None:
            return f"{language.compile[0]} is not installed: File > Set Up Tools says how to get it"
        exe = pathlib.Path(self._made.name) / (pathlib.PurePath(path).stem + _SUFFIX)
        exe.unlink(missing_ok=True)
        files = self._compiled_with(path, language)
        arguments = [
            word for part in language.compile[1:]
            for word in (map(str, (root / file for file in files)) if part == "{path}" else [part.format(path=root / path, exe=exe, made=self._made.name)])
        ]
        ended = self._jobs.run(_KEY, [compiler, *arguments], root, cancellable=True, title=" ".join([language.compile[0], *files]))
        said = diagnostics(ended.lines, root, root)
        for file in files:
            self._core.facts.replace(_COMPILED, file, [replace(fact, source=_COMPILED) for fact in said if fact.location.path == file])
        return exe if ended.exit_code == 0 and not ended.cancelled else f"Not started: {language.compile[0]} {answer_of(ended)}"

    def _compiled_with(self, path: str, language: Language) -> list[str]:
        """The files of its folder that it needs, then itself."""
        if language.name != "fortran":
            return [path]
        root, folder = self._core.workspace.root, pathlib.PurePath(path).parent
        beside = [file for file in self._core.workspace.files() if pathlib.PurePath(file).parent == folder and self._core.languages.for_path(file) == language]
        texts = {file: self._core.runner.read_text(root / file) or "" for file in {path, *beside}}
        return compiled_with(path, dict(sorted(texts.items())))

    def ready(self, target: str) -> Program | str:
        """What starts `target`, once it is built; or why nothing does. A script builds what it needs itself."""
        model = self._core.commands.run(build_command(self._core, "model")) if build_system(self._core) else None
        if (script := script_of(self._core, model, target)) is not None:
            if not Trust().trusts(self._core.workspace.root):
                return f"{target} is the project's code: trust this folder first"
            if script.type == EMULATED:
                return self._emulated(script, model.folder)
            return Program([*script.command], pathlib.Path(script.folder), dict(script.environment))
        built = self.built(target)
        return built if isinstance(built, str) else Program([str(built.executable)], built.folder, {})

    def _emulated(self, script: Target, folder: pathlib.Path) -> Program | str:
        """Built first as any other: the build says its errors, and refuses what is not to be run."""
        if (failure := self._build("build")) is not None:
            return failure
        needs = {} if self._core.firmware is None else self._core.firmware.environment()
        return Program([*script.command], folder, needs)

    def as_wanted(self, name: str, program: Program, arguments: str | None = None) -> Program:
        """`program` with the options kept for `name`; a file is named from the project's folder, so in full from another."""
        options = self._core.run_options.of(name)
        if arguments is not None:
            options = replace(options, arguments=arguments)
        root = self._core.workspace.root
        wanted = options.wanted(root, program.cwd, self._core.shown_file())
        argv = [str(root / word) if wanted.folder != root and (word == name or word.startswith(f"{name}:")) else word for word in program.argv]
        return Program([*argv, *wanted.words], wanted.folder, {**program.env, **wanted.environment})

    def built(self, target: str) -> Built | str:
        """The program of `target`, once its build is done; or why there is none."""
        if build_system(self._core) is None:
            return NO_BUILD
        model = self._core.commands.run(build_command(self._core, "model"))
        if model is None:
            return NO_BUILD_FOLDER
        executable = executable_path(model, target)
        if executable is None:
            return f"{target} is not an executable target"
        if (failure := self._build("build_target", target=target)) is not None:
            return failure
        made = self._core.commands.run(build_command(self._core, "model")) or model  # the build may say where it put it
        return Built(executable_path(made, target) or executable, folder_of(made, target))

    def built_test(self, name: str) -> tuple[BuildModel, Test] | str:
        """The test `name` once what it runs is built; or why there is none."""
        if builds_its_tests(self._core) and (failure := self._build("build_test", name=name)) is not None:
            return failure
        found = test_of(self._core, name)
        for target in [] if isinstance(found, str) else targets_of(*found):
            if isinstance(built := self.built(target), str):
                return built
        return found

    def _build(self, action: str, **what: str) -> str | None:
        """None once it is built; otherwise why it is not."""
        self._jobs.cancel_all()
        self._stopped = False
        self._building = True
        try:
            build = self._core.commands.run(build_command(self._core, action), **what)
        finally:
            self._building = False
        if self._stopped:
            return "stopped"
        return f"Not started: {build}" if build.exit_code != 0 or build.cancelled else None

    def again(self) -> str:
        """Run the last program again."""
        if self._last is None:
            return "Nothing to run again"
        return self._last()

    def stop(self) -> str:
        """Stop the running program, or the build it waits for: it ends as stopped, as this says."""
        return "stopped" if self.cancel_running() else "Nothing is running"

    def cancel_running(self) -> bool:
        """Ends the target's build and the program; True when there was either."""
        building = self._building
        if building:
            self._stopped = True
            self._core.commands.run(build_command(self._core, "cancel"))
        aside, stop_answered = self._aside, self._stop_answered
        if aside is not None:
            aside.cancel()
        if stop_answered is not None:
            stop_answered()
        return self._jobs.cancel_all() or building or aside is not None or stop_answered is not None

    def _go(self, make: Callable[[], Program | str], name: str = "") -> str:
        """Run Again makes it again: with the options of then. `name`: of what the user may want in the Terminal panel."""
        program = make()
        if isinstance(program, str):
            return program
        self._last = lambda: self._go(make, name)
        return answer_of(self.answered(name, program) if name else self.run(program))

    def repeatable(self, act: Callable[[], str | None], again: Callable[[], str] | None = None) -> str | None:
        """What Run Again does from now on; `again`: when that is not quite the same."""
        self._last = again or act
        return act()

    def run(self, program: Program, lines: Sequence[str] = ()) -> Finished:
        """`lines`: our own, in the Run panel before it starts, as where the ports of an image answer."""
        env = self._core.memory_checks.environment() | program.env
        finished = self._jobs.run(_KEY, program.argv, program.cwd, cancellable=True, env=env, before=lines)
        self._tell_broken_memory(finished, program.cwd)
        return finished

    def beside(self, program: Program, key: str) -> Finished:
        """A tool of the project, in the Run console too, while the user's program goes on; one at a time for each `key`. Stop ends it."""
        return self._jobs.run(key, program.argv, program.cwd, cancellable=True, env=program.env)

    def talked_to(self, program: Program, key: str, typed: TypedProgram, begun: Callable[[int], None]) -> Finished:
        """A program that `typed` writes to; Stop ends it. `begun(run)` once it runs."""
        env = self._core.memory_checks.environment() | program.env | {"TERM": "dumb", "PYTHONUNBUFFERED": "1"}
        return self._jobs.run(key, program.argv, program.cwd, cancellable=True, env=env, typed=typed, begun=begun)

    def _tell_broken_memory(self, finished: Finished, cwd: pathlib.Path) -> None:
        """What a sanitizer or valgrind said of the program is in Problems, until the next run."""
        build = self._core.workspace.active_build
        broken = broken_memory("\n".join(finished.lines), build.path if build else cwd, self._core.workspace.root)
        if len(broken) > 0 or self._told_broken:
            by_path: dict[str, list[Fact]] = {}
            for (path, line), said, notes in broken:
                at = Range(Position(line, 0), Position(line, 0))
                by_path.setdefault(path, []).append(Fact("diagnostic", Location(path, at), MEMORY_SOURCE, None, said, data={"severity": "error", "notes": notes}))
            self._core.facts.replace_source(MEMORY_SOURCE, by_path)
        self._told_broken = bool(broken)

    def answered(self, name: str, program: Program) -> Finished:
        """As `run`, but in a tab of the Terminal panel, where the user answers it, when that is wanted for `name` and the user
        asks: the lines it writes are only there."""
        if self._core.run_in_terminal is None or CALLER.get() is not None or not self._core.run_options.of(name).terminal:
            return self.run(program)
        codes: queue.SimpleQueue[int | None] = queue.SimpleQueue()
        stops: list[Callable[[], None]] = []
        tab, begun = pathlib.PurePath(name.removeprefix(of_target(""))).name, time.monotonic()

        def stop() -> None:
            codes.put(None)
            self._core.post(lambda: [each() for each in stops])

        def show() -> None:
            if (start := self._core.run_in_terminal) is not None:
                stops.append(start(tab, program.argv, program.cwd, program.env, codes.put))

        self.cancel_running()
        self._stop_answered = stop
        self._core.post(show)
        try:
            code = self._code_of(codes)
        finally:
            if self._stop_answered is stop:
                self._stop_answered = None
        return Finished(-1 if code is None else code, code is None, time.monotonic() - begun, ())

    def _code_of(self, codes: queue.SimpleQueue[int | None]) -> int | None:
        while self._core.run_in_terminal is not None:  # else the window was closed, and its terminals with it
            with contextlib.suppress(queue.Empty):
                return codes.get(timeout=_LOOK_SECONDS)
        return None

    def aside(self, argv: list[str], cwd: pathlib.Path, on_line: Callable[[str], None]) -> bool:
        """A tool that reads what a run left, and shows nothing itself; Stop ends it. True when it went to its end."""
        handle = self._aside = self._core.runner.run(argv, cwd, on_line)
        try:
            return handle.wait() == 0
        finally:
            if self._aside is handle:
                self._aside = None

    def watched(self, program: Program, on_line: Callable[[str], None], seconds: float) -> int | None:
        """A program that ends by itself, whose lines are not shown; Stop ends it. Its exit code, None when it was stopped.
        subprocess.TimeoutExpired, once it was ended, after `seconds`."""
        env = self._core.memory_checks.environment() | program.env
        handle = self._aside = self._core.runner.run(program.argv, program.cwd, on_line, env)
        try:
            code = handle.wait(seconds)
            return None if handle.cancelled else code
        except subprocess.TimeoutExpired:
            handle.cancel()
            raise
        finally:
            if self._aside is handle:
                self._aside = None


def activate(core: Core):
    from candide.plugins.profiling import Profiler  # they are made of this one
    from candide.plugins.timing import Timing
    from candide.plugins.window_pictures import WindowPictures

    run = core.programs = RunPlugin(core)
    core.profiler = Profiler(core, run)
    RunAnswers(core)
    Conversations(core, run, exit_line)
    WindowPictures(core, run)
    Timing(core, run)
    return run.cancel_running
