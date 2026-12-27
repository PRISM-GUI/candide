"""Trying the commits of a history with a test of Meson or CMake: the test of each commit, in one build folder of its own."""

from __future__ import annotations

import pathlib
import re
import shutil
from collections.abc import Callable, Sequence

from candide.core import build_limit, machine
from candide.core.build_sources import source_of
from candide.plugins import cmake_model, meson_model
from candide.plugins.build_model import BuildModel, ReadText
from candide.plugins.cmake import keep_listing, kept, listing, ninja, program, quoted, write_query
from candide.plugins.cmake_test_programs import targets_of_tests
from candide.plugins.meson import meson_program
from candide.plugins.run import environment_of

Run = Callable[[list[str], pathlib.Path, dict[str, str], float], tuple[int, list[str]]]

LONGEST_BUILD = 3600.0  # seconds a run that builds may take
BUILD = "build"  # the folder of the search that the commits are built in, beside the copy
INSTALLED = "installed"  # where a test that installs puts it, beside the copy: never in the user's own prefix
_MOST_WORD = 300  # letters of what a build said, in a sentence
_CMAKE_SAYS = "CMake Error"  # its reason is on the next line that is not empty
_PREFIX = "-DCMAKE_INSTALL_PREFIX="
_ALWAYS = ("-DCMAKE_", "-DBOARD=")  # what the project cannot be configured without: a toolchain, a build type
_OPTION_FILES = ("meson.options", "meson_options.txt")
_DEFAULTS = re.compile(r"default_options\s*:\s*(\[[^\]]*\]|'[^'\n]*')")


def build_environment(core) -> dict[str, str]:
    """What the user's own builds run with: the project's Python, as many files compiled at once as the user chose, and what a board
    asks of its build. `BuildPlugin._environment` puts the same three together."""
    most = build_limit.files_at_once(core.settings.current.build_jobs)
    board = {} if core.firmware is None else core.firmware.environment()
    return {**build_limit.environment(most), **environment_of(core.workspace.root), **board}


def borrowed(archives: pathlib.Path, folder: pathlib.Path) -> pathlib.Path:
    """`folder`, with links to the archives of the user's: Meson also writes in there, what it downloads."""
    folder.mkdir(parents=True, exist_ok=True)
    for archive in archives.iterdir() if archives.is_dir() else ():
        if not (ours := folder / archive.name).exists():
            try:
                ours.symlink_to(archive)
            except OSError:  # Windows, without the right to make links: Meson downloads it again
                break
    return folder


class BuildTrier:
    """What trying a commit of a build has, whatever makes it: one folder for them all, the options of the user's own, a long run."""

    def __init__(self, core, name: str, model: BuildModel, run: Run):
        self._name, self._model, self._run = name, model, run
        self._read_text: ReadText = core.runner.read_text
        self._root = core.workspace.root
        self.source = source_of(core.workspace, core.workspace.active_build) or ""  # the folder its build is made from
        self._env = build_environment(core)
        self._most_at_once = build_limit.files_at_once(core.settings.current.build_jobs) or machine.processors()

    def refusal(self, _copy: pathlib.Path) -> str:
        """Why no commit can be tried, "" when they all can."""
        return ""

    def why(self, lines: Sequence[str]) -> str:
        """The first line that says "error", with CMake's own reason below it, cut to 300 letters."""
        said = (index for index, line in enumerate(lines) if "error:" in line or "ERROR:" in line or line.startswith(_CMAKE_SAYS))
        if (first := next(said, None)) is None:
            return ""
        below = next(filter(None, map(str.strip, lines[first + 1 :])), "") if lines[first].startswith(_CMAKE_SAYS) else ""
        return f"{lines[first].strip()} {below}".strip()[:_MOST_WORD]


class MesonTrier(BuildTrier):
    """`meson setup`, then `meson test`: it builds what the test needs, and configures again by itself. It keeps an option as it was
    when the project's default changes, so the folder is made again for a commit with other defaults."""

    def __init__(self, core, name: str, model: BuildModel, run: Run):
        super().__init__(core, name, model, run)
        folder = core.workspace.active_build
        recorded = None if folder is None else self._read_text(folder.path / "meson-private" / "cmd_line.txt")
        self._options = [option for option in meson_model.setup_arguments(recorded) if not option.startswith("-Dprefix=")]
        self._archives = self._root / self.source / "subprojects" / "packagecache"
        self._defaults = ""

    def try_commit(self, _commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        """Whether the test passes in `where`, the copy of the project, and what Meson printed."""
        build, defaults = folder / BUILD, self._defaults_of(where)
        if defaults != self._defaults:
            shutil.rmtree(build, ignore_errors=True)
        self._defaults = defaults
        env = {**self._env, "MESON_PACKAGE_CACHE_DIR": str(borrowed(self._archives, folder / "archives"))}
        if not (build / "build.ninja").is_file():
            argv = [*meson_program(), "setup", str(build), str(where), f"-Dprefix={folder / INSTALLED}", *self._options]
            code, lines = self._run(argv, where, env, LONGEST_BUILD)
            if code != 0:
                shutil.rmtree(build, ignore_errors=True)  # a later commit sets it up from nothing
                return None, lines
        (build / "meson-logs" / "testlog.json").unlink(missing_ok=True)
        argv = [*meson_program(), "test", "-C", str(build), "--num-processes", "1", self._name]
        _code, lines = self._run(argv, where, env, LONGEST_BUILD)
        return meson_model.answer_of_test(self._read_text(build / "meson-logs" / "testlog.json"), self._name), lines

    def _defaults_of(self, where: pathlib.Path) -> str:
        """What the project's options are when nobody says, as the files of the commit in `where` write it."""
        told = [self._read_text(where / name) or "" for name in _OPTION_FILES]
        return "\0".join([*told, *_DEFAULTS.findall(self._read_text(where / "meson.build") or "")])


class CMakeTrier(BuildTrier):
    """Each commit configured with its own defaults, then the program that its test runs, then ctest: what did not build is not run.
    What is compiled stays from one commit to the next."""

    _chosen: list[str] | None = None  # what the user's build folder has that is not the project's default

    def try_commit(self, _commit, folder: pathlib.Path, where: pathlib.Path) -> tuple[bool | None, list[str]]:
        """Whether the test passes in `where`, the copy of the project, and what CMake printed."""
        build = folder / BUILD
        if self._chosen is None:
            self._chosen = self._choices(build, where, folder / INSTALLED)
        code, lines = self._configured(build, where, self._chosen)
        if code != 0:
            return None, lines
        code, listed = self._run(listing(build), where, self._env, LONGEST_BUILD)
        if code == 0:
            keep_listing(build, listed)
        now = cmake_model.read_model(build, where, self._read_text)
        if all(test.name != self._name for test in now.tests):
            return None, listed
        code, lines = self._run(self._building(build, targets_of_tests(now, [self._name], self._read_text)), where, self._env, LONGEST_BUILD)
        if code != 0:
            return None, lines  # ctest would run the program of the commit before, and tell its result
        report = build / cmake_model.RESULTS_FILE
        report.parent.mkdir(parents=True, exist_ok=True)
        report.unlink(missing_ok=True)
        _code, lines = self._run(self._testing(build, report), where, self._env, LONGEST_BUILD)
        return cmake_model.answer_of_test(self._read_text(report), self._name), lines

    def _choices(self, build: pathlib.Path, where: pathlib.Path, installed: pathlib.Path) -> list[str]:
        """The options of the user's build folder that are not what the last commit says by itself; all of them when that cannot be known."""
        every = [option for option in kept(self._model) if not option.startswith(_PREFIX)]
        always = [option for option in every if option.startswith(_ALWAYS)] + [f"{_PREFIX}{installed}"]
        code, _lines = self._configured(build, where, always)
        by_itself = kept(cmake_model.read_model(build, where, self._read_text)) if code == 0 else []
        return [*(option for option in every if option not in by_itself and option not in always), *always]

    def _configured(self, build: pathlib.Path, where: pathlib.Path, options: list[str]) -> tuple[int, list[str]]:
        """From an empty cache, which would keep what a commit before said; what is compiled stays."""
        (build / "CMakeCache.txt").unlink(missing_ok=True)
        write_query(build)
        return self._run([program("cmake"), "-S", str(where), "-B", str(build), *ninja(), *options], where, self._env, LONGEST_BUILD)

    def _building(self, build: pathlib.Path, targets: list[str]) -> list[str]:
        return [program("cmake"), "--build", str(build), "--parallel", str(self._most_at_once), *(["--target", *targets] if targets else [])]

    def _testing(self, build: pathlib.Path, report: pathlib.Path) -> list[str]:
        return [program("ctest"), "--test-dir", str(build), "-R", f"^{quoted(self._name)}$", "--no-tests=ignore", "--output-junit", str(report)]
