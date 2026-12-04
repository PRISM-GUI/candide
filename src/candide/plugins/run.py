"""Running a program into the Run panel: the current file through its language's run command,
or an executable target once its build succeeds. Run Again repeats the last one; Stop ends it."""

import pathlib
import sys

from candide.core.core import Core
from candide.core.languages import Language
from candide.plugins.meson_jobs import Finished, Jobs
from candide.plugins.meson_model import MesonModel

RUN_CHANNEL = "run"
# One program at a time: a new run cancels the one before it, whatever it was.
_KEY = "run"
# Stop terminates the program, and kills it when it has not gone after this many seconds.
_GRACE_SECONDS = 2.0


def exit_line(finished: Finished) -> str:
    return "stopped" if finished.cancelled else f"exited with code {finished.exit_code}"


def executable_path(model: MesonModel, name: str) -> pathlib.Path | None:
    """Where the executable target `name` of the build folder is; None for any other target."""
    for target in model.targets:
        if target.name == name and target.type == "executable" and target.filenames:
            return model.folder / target.filenames[0]
    return None


def _kind(path: str, language: Language | None) -> str:
    if language is not None:
        return language.display_name
    return pathlib.PurePath(path).suffix or "these"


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
        self._last: tuple[list[str], pathlib.Path] | None = None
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
            return f"No way to run {_kind(path, language)} files"
        argv = [part.format(python=sys.executable, path=path) for part in language.run]
        return self._start(argv, self._core.workspace.root)

    def target(self, target: str) -> str:
        """Build an executable target of the active build folder, then run it there."""
        if "meson.model" not in {info.name for info in self._core.commands.list()}:
            return "Not a Meson project"
        model = self._core.commands.run("meson.model")
        if model is None:
            return "No Meson build folder: set one up first"
        executable = executable_path(model, target)
        if executable is None:
            return f"{target} is not an executable target"
        build = self._core.commands.run("meson.build_target", target=target)
        if build.exit_code != 0 or build.cancelled:
            return f"Not started: {build}"
        return self._start([str(executable)], model.folder)

    def again(self) -> str:
        """Run the last program again."""
        if self._last is None:
            return "Nothing to run again"
        return self._start(*self._last)

    def stop(self) -> str:
        """Stop the running program: it ends as stopped, as this says."""
        return "stopped" if self._jobs.cancel_all() else "Nothing is running"

    def cancel_running(self) -> None:
        self._jobs.cancel_all()

    def _start(self, argv: list[str], cwd: pathlib.Path) -> str:
        self._last = (argv, cwd)
        return exit_line(self._jobs.run(_KEY, argv, cwd, cancellable=True))


def activate(core: Core):
    return RunPlugin(core).cancel_running
