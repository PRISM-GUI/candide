"""Running a program into the Run panel: the current file through its language's run command,
or an executable target once its build succeeds. Run Again repeats the last one; Stop ends it."""

import os
import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.build_system import NO_BUILD, NO_BUILD_FOLDER, build_command, build_system
from candide.core.core import Core
from candide.core.languages import Language
from candide.core.python_env import names_its_needs, uv_program
from candide.core.runner import RunHandle
from candide.core.workspace import project_python
from candide.plugins.meson_jobs import Finished, Jobs
from candide.plugins.build_model import BuildModel

RUN_CHANNEL = "run"
# One program at a time: a new run cancels the one before it, whatever it was.
_KEY = "run"
# Stop terminates the program, and kills it when it has not gone after this many seconds.
_GRACE_SECONDS = 2.0


def exit_line(finished: Finished) -> str:
    return "stopped" if finished.cancelled else f"exited with code {finished.exit_code}"


def executable_path(model: BuildModel, name: str) -> pathlib.Path | None:
    """Where the executable target `name` of the build folder is; None for any other target."""
    for target in model.targets:
        if target.name == name and target.type == "executable" and target.filenames:
            return model.folder / target.filenames[0]
    return None


def python_env(core: Core) -> dict[str, str]:
    """The build folder's extension modules first, as the language server sees them."""
    folder = core.workspace.active_build
    paths = [str(path) for path in folder.python_paths] if folder is not None else []
    inherited = os.environ.get("PYTHONPATH")
    return {"PYTHONPATH": os.pathsep.join([*paths, *([inherited] if inherited else [])])} if paths else {}


def kind_of(path: str, language: Language | None) -> str:
    if language is not None:
        return language.display_name
    return pathlib.PurePath(path).suffix or "these"


@dataclass(frozen=True)
class Built:
    executable: pathlib.Path
    folder: pathlib.Path  # where it runs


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
        self._last: Callable[[], str] | None = None
        self._aside: RunHandle | None = None
        self._building = False  # a target's build is running, and so Stop has it to cancel
        self._stopped = False  # Stop came while a target was building: it must not start
        for name, function, mutating in (
            ("run.file", self.file, True),
            ("run.target", self.target, True),
            ("run.again", self.again, True),
            ("run.stop", self.stop, False),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def file(self, path: str) -> str:
        """Run a file with its language's run command, from the project's root."""
        language = self._core.languages.for_path(path)
        if language is None or not language.run:
            return f"No way to run {kind_of(path, language)} files"
        root = self._core.workspace.root
        if language.name == "python" and names_its_needs(root / path):
            if (uv := uv_program()) is None:
                return f"{path} names the packages it needs, and uv is what installs them: see File > Set Up Tools"
            return self._start([uv, "run", "--script", path], root)
        argv = [part.format(python=project_python(root), path=path) for part in language.run]
        return self._start(argv, root, python_env(self._core))

    def target(self, target: str) -> str:
        """Build an executable target of the active build folder, then run it there."""
        built = self.built(target)
        return built if isinstance(built, str) else self._start([str(built.executable)], built.folder)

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
        self._jobs.cancel_all()
        self._stopped = False
        self._building = True
        try:
            build = self._core.commands.run(build_command(self._core, "build_target"), target=target)
        finally:
            self._building = False
        if self._stopped:
            return "stopped"
        if build.exit_code != 0 or build.cancelled:
            return f"Not started: {build}"
        return Built(executable, model.folder)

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
        aside = self._aside
        if aside is not None:
            aside.cancel()
        return self._jobs.cancel_all() or building or aside is not None

    def _start(self, argv: list[str], cwd: pathlib.Path, env: dict[str, str] | None = None) -> str:
        return self.repeatable(lambda: exit_line(self.run(argv, cwd, env)))

    def repeatable(self, act: Callable[[], str]) -> str:
        """What Run Again does from now on."""
        self._last = act
        return act()

    def run(self, argv: list[str], cwd: pathlib.Path, env: dict[str, str] | None = None) -> Finished:
        return self._jobs.run(_KEY, argv, cwd, cancellable=True, env=env)

    def aside(self, argv: list[str], cwd: pathlib.Path, on_line: Callable[[str], None]) -> bool:
        """A tool that reads what a run left, and shows nothing itself; Stop ends it. True when it went to its end."""
        handle = self._aside = self._core.runner.run(argv, cwd, on_line)
        try:
            return handle.wait() == 0
        finally:
            if self._aside is handle:
                self._aside = None


def activate(core: Core):
    from candide.plugins.profiling import Profiler  # it is made of this one

    run = RunPlugin(core)
    core.profiler = Profiler(core, run)
    return run.cancel_running
