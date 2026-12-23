"""CMake build folders, set up, built and tested through the core's runner."""

from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import shutil
import threading

from candide.core.files import read_json
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins.build_model import BuildModel, ReadText, python_paths
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.cmake_model import QUERY, QUERY_FILE, RESULTS_FILE, TESTS_FILE, has_reply, read_model, source_folder
from candide.plugins.meson import ninja_env
from candide.plugins.meson_jobs import Finished, RunResult

_LOGGER = logging.getLogger(__name__)
_FILE = "CMakeLists.txt"
_CACHE = "CMakeCache.txt"
_PREFERRED_BUILD = "build"
# Build folders are looked for here: beside the sources, and where presets usually put them.
_PLACES = ("*", "build/*", "out/*", "out/build/*", "cmake-build/*")
_BUILD_TYPES = {"debug": "Debug", "debugoptimized": "RelWithDebInfo", "release": "Release", "plain": ""}
_PRESET_FILES = ("CMakePresets.json", "CMakeUserPresets.json")
_MAX_PRESET_BYTES = 1_000_000
# An app started from the macOS Dock has a short PATH.
_MORE_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/Applications/CMake.app/Contents/bin")
_LISTING_SECONDS = 30.0


def activate(core):
    root = core.workspace.root
    if not (root / _FILE).is_file() or (root / "meson.build").is_file():
        return None  # with both, Meson builds it
    return CMakePlugin(core).stop


def program(name: str) -> str:
    return shutil.which(name) or shutil.which(name, path=os.pathsep.join(_MORE_PATH)) or name


class CMakeBuild:
    name = "cmake"

    def __init__(self, root: pathlib.Path, read_text: ReadText):
        self.root = pathlib.Path(root)
        self._read_text = read_text

    def folders(self) -> list[BuildFolder]:
        found = {cache.parent for place in _PLACES for cache in self.root.glob(f"{place}/{_CACHE}")}
        folders = [self._folder(path) for path in found if self._is_ours(path)]
        return sorted(folders, key=lambda folder: (folder.name != _PREFERRED_BUILD, folder.name))

    def _is_ours(self, path: pathlib.Path) -> bool:
        """Not one a dependency has under it, nor one copied from another checkout."""
        source = source_folder(self._read_text(path / _CACHE))
        return source is not None and pathlib.Path(source).resolve() == self.root.resolve()

    def _folder(self, path: pathlib.Path) -> BuildFolder:
        commands = path / "compile_commands.json"
        return BuildFolder(
            path=path,
            name=path.relative_to(self.root).as_posix(),
            compile_commands=commands if commands.is_file() else None,
            python_paths=python_paths(read_model(path, self.root, self._read_text)),
        )


class CMakePlugin(BuildPlugin):
    title = "CMake"
    file = _FILE

    def __init__(self, core):
        self._root = core.workspace.root
        super().__init__(core, CMakeBuild(self._root, core.runner.read_text))
        self._register({"presets": (self.presets, False), "setup_preset": (self.setup_preset, True)})

    def presets(self) -> list[str]:
        """The configure presets of CMakePresets.json and CMakeUserPresets.json, hidden ones left out."""
        found: dict[str, None] = {}
        for file in _PRESET_FILES:
            said = read_json(self._root / file, _MAX_PRESET_BYTES)
            entries = said.get("configurePresets", []) if isinstance(said, dict) else []
            for preset in entries if isinstance(entries, list) else []:
                if isinstance(preset, dict) and "name" in preset and not preset.get("hidden"):
                    found[str(preset["name"])] = None
        return list(found)

    def setup_preset(self, name: str) -> RunResult:
        """Set up the build folder of a configure preset; it becomes the active one."""
        if name not in self.presets():
            raise ValueError(f"no configure preset named {name!r}")
        before = {folder.name for folder in self._build.folders()}
        argv = [program("cmake"), "--preset", name, "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
        finished = self._jobs.run(name, argv, self._root, cancellable=False)
        folder = _said_folder(finished.lines, self._root)
        names = [each.name for each in self._build.folders()]
        made = folder if folder in names else next((each for each in names if each not in before), None)
        if finished.exit_code == 0 and made is not None:
            self._ask(self._root / made)  # the preset alone knew where the folder goes: CMake runs again to answer
            self._jobs.run(made, [program("cmake"), str(self._root / made)], self._root, cancellable=False)
            self.select(made)
        return result_of(finished, command=" ".join(argv))

    def setup(
        self,
        name: str,
        buildtype: str = "debug",
        native_files: list[str] | None = None,
        cross_files: list[str] | None = None,
        options: list[str] | None = None,
    ) -> RunResult:
        """Set up a new build folder `name` with these -D options ("NAME=value"); `cross_files` holds
        at most a toolchain file. It becomes the active one."""
        if native_files:
            raise ValueError("CMake has no native files: give a toolchain file as cross_files")
        folder = (self._root / name).resolve()
        if folder == self._root.resolve() or not folder.is_relative_to(self._root.resolve()):
            raise ValueError("a build folder goes in a folder of its own in the project")
        kind = _BUILD_TYPES.get(buildtype, buildtype)
        argv = [program("cmake"), "-S", ".", "-B", name, *_ninja(), "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
        argv += [f"-DCMAKE_BUILD_TYPE={kind}"] if kind else []
        argv += [f"-DCMAKE_TOOLCHAIN_FILE={path}" for path in (cross_files or [])[:1]]
        argv += [f"-D{option}" for option in options or []]
        self._ask(folder)
        finished = self._jobs.run(name, argv, self._root, cancellable=False)
        if finished.exit_code == 0:
            self.select(name)
        return result_of(finished, command=" ".join(argv))

    def reconfigure(self) -> RunResult:
        """Run CMake again on the active folder (after a CMakeLists.txt change)."""
        return self._configured(lambda folder: [program("cmake"), "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", str(folder)])

    def wipe_rebuild(self) -> RunResult:
        """Set the active folder up again from nothing (`cmake --fresh`, which forgets the options
        set in it), then build everything again."""
        wiped = self._configured(lambda folder: [program("cmake"), "--fresh", *_kept(self.model()), str(folder)])
        if wiped.exit_code != 0 or wiped.cancelled:
            return wiped
        return self._on_active(lambda folder: [*self._build_argv(folder, []), "--clean-first"], True)

    def configure(self, name: str, value: str) -> RunResult:
        """Set the cache entry `name` of the active folder to `value`."""
        return self._configured(lambda folder: [program("cmake"), f"-D{name}={value}", str(folder)])

    def test(self, names: list[str] | None = None) -> RunResult:
        """Run the active folder's tests with ctest, or only those of `names`; their results become facts."""
        return self._test(names or [])

    def _configured(self, argv_of) -> RunResult:
        folder = self._core.workspace.active_build
        if folder is not None:
            self._ask(folder.path)
        result = self._on_active(argv_of, False)
        if folder is not None:
            self._list_tests(folder.path)
            self._core.post(self._published)
        return result

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        return read_model(folder, self._root, self._core.runner.read_text)

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        jobs = [] if (folder / "build.ninja").is_file() else ["--parallel"]  # make builds one at a time else
        return [program("cmake"), "--build", str(folder), *jobs, *(["--target", *targets] if targets else [])]

    def _compile(self, targets: list[str]) -> RunResult:
        folder = self._core.workspace.active_build
        if folder is not None and not has_reply(folder.path):  # set up outside Candide: it was never asked
            configured = self.reconfigure()
            if configured.exit_code != 0 or configured.cancelled:
                return configured
        result = super()._compile(targets)
        if folder is not None:
            self._list_tests(folder.path)  # gtest_discover_tests finds them once built
            self._core.post(self._published)
        return result

    def _test(self, names: list[str]) -> RunResult:
        def argv(folder: pathlib.Path) -> list[str]:
            (folder / RESULTS_FILE).unlink(missing_ok=True)
            chosen = ["-R", f"^({'|'.join(map(_quoted, names))})$"] if names else []
            return [
                program("ctest"), "--test-dir", str(folder), "--output-on-failure", "--no-tests=ignore",
                "--parallel", str(os.cpu_count() or 1), "--output-junit", str(folder / RESULTS_FILE), *chosen,
            ]

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            return result_of(finished, failed_tests=self._keep_tests(self._read_model(folder).results, finished, not names))

        return self._on_active(argv, True, facts)

    def _activate(self, preferred: str | None) -> str | None:
        name = super()._activate(preferred)
        # ctest runs the scripts of the build folder: a folder from elsewhere waits for the user's build.
        if name is not None and Trust().trusts(self._root):
            # Off the UI thread: ctest is asked what the tests are, and the window told again.
            threading.Thread(target=self._look_at, args=(self._root / name,), name="candide-ctest", daemon=True).start()
        return name

    def _look_at(self, folder: pathlib.Path) -> None:
        self._ask(folder)
        self._list_tests(folder)
        self._core.post(self._published)

    def _published(self) -> None:
        self._core.workspace.set_active_build(self._core.workspace.active_build)

    def _ask(self, folder: pathlib.Path) -> None:
        """What CMake must tell of the folder the next time it runs there."""
        query = folder / QUERY_FILE
        try:
            query.parent.mkdir(parents=True, exist_ok=True)
            query.write_text(json.dumps(QUERY), encoding="utf-8")
        except OSError:
            _LOGGER.exception("cannot ask CMake about %s", folder)

    def _list_tests(self, folder: pathlib.Path) -> None:
        lines: list[str] = []
        argv = [program("ctest"), "--test-dir", str(folder), "--show-only=json-v1"]
        try:
            if self._core.runner.run(argv, self._root, lines.append).wait(_LISTING_SECONDS) == 0:
                (folder / TESTS_FILE).write_text("\n".join(lines[_first_brace(lines):]), encoding="utf-8")
        except Exception:  # no ctest, a folder gone meanwhile: the last known tests stay
            _LOGGER.warning("cannot list the tests of %s", folder, exc_info=True)


def _first_brace(lines: list[str]) -> int:
    """ctest says which folder it enters before the JSON."""
    return next((index for index, line in enumerate(lines) if line.startswith("{")), 0)


def _quoted(name: str) -> str:
    """`name` in a CMake regular expression."""
    return re.sub(r"([][.*+?^$()|\\])", r"\\\1", name)


def _ninja() -> list[str]:
    """Ninja when there is one, the bundled one included: it builds in parallel and Trends reads its log."""
    if found := shutil.which("ninja") or ninja_env().get("NINJA"):
        return ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={found}"]
    return []


def _kept(model: BuildModel | None) -> list[str]:
    """--fresh empties the cache: what the project's options and the build type were set to goes along."""
    names = ("CMAKE_BUILD_TYPE", "CMAKE_TOOLCHAIN_FILE", "CMAKE_EXPORT_COMPILE_COMMANDS", "CMAKE_INSTALL_PREFIX")
    options = model.options if model is not None else ()
    said = {True: "ON", False: "OFF"}
    return [
        f"-D{option.name}={said.get(option.value, option.value) if isinstance(option.value, bool) else option.value}"
        for option in options
        if (option.section == "user" or option.name in names) and option.value != ""
    ]


def _said_folder(lines: tuple[str, ...], root: pathlib.Path) -> str | None:
    """CMake ends with "-- Build files have been written to: <folder>"."""
    mark = "Build files have been written to: "
    said = next((line.partition(mark)[2].strip() for line in reversed(lines) if mark in line), "")
    path = pathlib.Path(said)
    return path.relative_to(root).as_posix() if said and path.is_relative_to(root) else None
