"""CMake build folders, set up, built and tested through the core's runner."""

from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import shlex
import shutil
import threading
from collections import Counter
from collections.abc import Callable, Sequence

from candide.core import machine, memory_checks
from candide.core.ansi import strip_ansi
from candide.core.build_sources import PROJECT_FILES, TOP, chosen, made_from, sources_of
from candide.core.by_files import ByFiles
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, environment_python, is_vendored
from candide.plugins import zephyr
from candide.plugins.build_model import BuildModel, ReadText, folder_of
from candide.plugins.build_plugin import result_of
from candide.plugins.cmake_model import (
    input_files,
    parts_installed,
    python_given,
    generator_of,
    python_of,
    last_reply,
    CONFIGURATION,
    COVERAGE,
    FLAGS,
    QUERY,
    QUERY_FILE,
    RESULTS_FILE,
    TESTS_FILE,
    compile_flags,
    compiler_of,
    configuration_of,
    has_reply,
    read_model,
    source_folder,
)
from candide.plugins.cmake_dependencies import Dependency, read_dependencies
from candide.plugins.cmake_presets import KINDS, Preset, read_presets, with_own_toolchain
from candide.plugins.cmake_python import of_scikit_build, with_its_packages
from candide.plugins.cmake_test_programs import targets_of_tests
from candide.plugins.meson import ninja_env
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.set_up_plugin import SetUpPlugin, with_what_it_made
from candide.plugins.setup_choices import SetupChoices, cmake_options, toolchain_files
from candide.plugins.stale_build import changed_since
from candide.plugins.test_reports import with_reports

_LOGGER = logging.getLogger(__name__)
_FILE = "CMakeLists.txt"
_CACHE = "CMakeCache.txt"
_GENERATED = "CMakeFiles/TargetDirectories.txt"  # whatever the generator
_PACKING = "CPackConfig.cmake"
_PREFERRED_BUILD = "build"
# Build folders are looked for here: beside the sources, and where presets usually put them.
_PLACES = ("*", "build/*", "out/*", "out/build/*", "cmake-build/*")
_BUILD_TYPES = {"debug": "Debug", "debugoptimized": "RelWithDebInfo", "release": "Release", "plain": ""}
_COUNTED = re.compile(r"--coverage|-fprofile-arcs|-ftest-coverage")
# An app started from the macOS Dock has a short PATH.
_MORE_PATH = ("/opt/homebrew/bin", "/usr/local/bin", "/Applications/CMake.app/Contents/bin")
_LISTING_SECONDS = 30.0
_TEST_STARTS = re.compile(r"\s*Start\s+(\d+): ")
# What CMake 4 says of a project written for a CMake before 3.5, and the option it then names: the project is built as it was.
_TOO_OLD = "Compatibility with CMake < 3.5 has been removed"
_OLD_PROJECT = "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"
_COMPILERS = ("CMAKE_C_COMPILER", "CMAKE_CXX_COMPILER")


def _is_project(core) -> bool | None:
    """With both, Meson builds it."""
    root, files = core.workspace.root, core.workspace.files()
    return not ((root / "meson.build").is_file() or sources_of(root, files, "meson.build")) and bool(sources_of(root, files, _FILE)) or None


activate = ByFiles(_is_project, lambda core, _wanted: CMakePlugin(core).stop, (*PROJECT_FILES, "module.yml"))


def program(name: str) -> str:
    return shutil.which(name) or shutil.which(name, path=os.pathsep.join(_MORE_PATH)) or name


def _never_made(folder: pathlib.Path) -> bool:
    """CMake stopped at an error before it wrote how to build: there is nothing to build until the folder is set up again."""
    return (folder / "CMakeFiles").is_dir() and not (folder / _GENERATED).is_file()


class CMakeBuild:
    name = "cmake"

    def __init__(self, root: pathlib.Path, read_text: ReadText, sources: Callable[[], Sequence[str]] = lambda: (TOP,)):
        """`sources`: the folders of the project that can be set up."""
        self.root, self.sources = pathlib.Path(root), sources
        self._read_text = read_text
        self.configurations: dict[str, str] = {}  # folder name -> the one chosen, where the generator makes several

    def folders(self) -> list[BuildFolder]:
        above = {self.root, *(self.root / source for source in self.sources())}
        found = {cache.parent for folder in above for place in _PLACES for cache in folder.glob(f"{place}/{_CACHE}")}
        # Not one a dependency has under it, nor one copied from another checkout.
        folders = [self.folder(path) for path in found if self.made_from(path) is not None and not _never_made(path)]
        return sorted(folders, key=lambda folder: (folder.name != _PREFERRED_BUILD, folder.name))

    def made_from(self, path: pathlib.Path) -> str | None:
        return made_from(self.root, self.sources(), source_folder(self._read_text(path / _CACHE)))

    def model(self, path: pathlib.Path) -> BuildModel:
        return read_model(path, self.root, self._read_text, self._chosen(path), self.root / (self.made_from(path) or TOP))

    def configuration(self, path: pathlib.Path) -> list[str]:
        """The one to build, as a command line's end: nothing where there is a single one."""
        return [name] if (name := configuration_of(path, self._read_text, self._chosen(path))) else []

    def _chosen(self, path: pathlib.Path) -> str:
        return self.configurations.get(path.relative_to(self.root).as_posix(), "")

    def folder(self, path: pathlib.Path) -> BuildFolder:
        return folder_of(path, self.root, self.model(path))


class CMakePlugin(SetUpPlugin):
    title = "CMake"
    file = _FILE

    def __init__(self, core):
        self._root = core.workspace.root
        super().__init__(core, CMakeBuild(self._root, core.runner.read_text, self.sources))
        self._register({
            "presets": (self.presets, False), "setup_preset": (self.setup_preset, True),
            "dependencies": (self.dependencies, False),
            "python": (self.python, False), "use_environment": (self.use_environment, True),
            "build_preset": (self.build_preset, True), "test_preset": (self.test_preset, True),
            "package_preset": (self.package_preset, True), "workflow_preset": (self.workflow_preset, True),
        })

    def presets(self, kind: str = "configure") -> list[str]:
        """The project's presets of a kind: "configure", "build", "test", "package" or "workflow". Hidden ones are left out."""
        if kind not in KINDS:
            raise ValueError(f"kind is one of {', '.join(KINDS)}")
        return _named(self._root, kind)

    def dependencies(self) -> list[Dependency]:
        """What the project downloads (FetchContent, CPM), as its CMake files declare it, and whether the active build
        folder has it."""
        folder = self._core.workspace.active_build
        return read_dependencies(self._root, self._own_files(), folder and folder.path, self._core.runner.read_text)

    def _own_files(self) -> list[str]:
        """Not those of the libraries kept in the project: some have hundreds of options."""
        return [path for path in self._core.workspace.files() if not is_vendored(path)]

    def build_preset(self, name: str) -> RunResult:
        """Build with a build preset, in the folder of its configure preset, which becomes the active one."""
        preset = self._preset("build", name)
        made = self._set_up(preset.configure)
        return made if _stopped(made) else self._build_as(preset)

    def _build_as(self, preset: Preset) -> RunResult:
        self._check_asked(preset.asks)
        return self._built(lambda _folder: [program("cmake"), "--build", "--preset", preset.name], whole=False)

    def test_preset(self, name: str) -> RunResult:
        """Build, then run the tests a test preset chooses, in the folder of its configure preset, which becomes the
        active one."""
        made = self._set_up(self._preset("test", name).configure)
        if _stopped(made) or _stopped(made := self._compile([])):
            return made
        return self._test_as(name)

    def _test_as(self, name: str) -> RunResult:
        return self._ctest([name], lambda _folder: ["--preset", name])

    def package_preset(self, name: str) -> RunResult:
        """Build, then make the packages a package preset chooses, in the folder of its configure preset, which becomes the
        active one."""
        made = self._set_up(self._preset("package", name).configure)
        if _stopped(made) or _stopped(made := self._compile([])):
            return made
        return self._package_as(name)

    def _package_as(self, name: str) -> RunResult:
        return self._on_active(lambda _folder: [program("cpack"), "--preset", name], True, lambda _folder, finished: with_what_it_made(finished))

    def workflow_preset(self, name: str) -> RunResult:
        """The steps of a workflow preset, until one fails: set up, build, test, package. The folder becomes the active one."""
        steps = {
            "configure": self._set_up,
            "build": lambda step: self._build_as(self._preset("build", step)),
            "test": self._test_as,
            "package": self._package_as,
        }
        result = RunResult("", 0, False, 0.0)
        for kind, step in self._preset("workflow", name).steps:
            if _stopped(result):
                break
            if kind not in steps:
                raise ValueError(f"the workflow preset {name!r} has a step of an unknown kind, {kind!r}")
            result = steps[kind](step)
        return result

    def _preset(self, kind: str, name: str) -> Preset:
        preset = next((each for each in read_presets(self._root) if (each.kind, each.name) == (kind, name)), None)
        if preset is None:
            raise ValueError(f"no {kind} preset named {name!r}")
        return preset

    def setup_preset(self, name: str, source: str = "") -> RunResult:
        """Set up the build folder of a configure preset; it becomes the active one. `source`: which of setup_choices' sources has it, when
        there are several."""
        source = self._with_presets(source)
        if name not in _named(self._root / source):
            raise ValueError(f"no configure preset named {name!r}")
        return self._set_up(name, source)

    def _with_presets(self, source: str) -> str:
        """Without a `source`: the top, whatever is below, or the one folder that can be set up."""
        sources = self.sources()
        return chosen(sources, source) if source or len(sources) == 1 else TOP

    def _set_up(self, name: str, source: str = TOP) -> RunResult:
        """`name`: a configure preset; a hidden one is CMake's to refuse."""
        home, said = self._root / source, _going_to(source)
        before = {folder.name for folder in self._build.folders()}
        argv = [program("cmake"), "--preset", name, "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
        finished = self._jobs.run(name, argv, home, cancellable=False, title=said + " ".join(argv))
        if _refuses_the_project(finished):
            finished = self._jobs.run(name, argv := [*argv, _OLD_PROJECT], home, cancellable=False, title=said + " ".join(argv))
        self._say_configured(home, finished, source)
        folder = _said_folder(finished.lines, self._root)
        names = [each.name for each in self._build.folders()]
        made = folder if folder in names else next((each for each in names if each not in before), None)
        if finished.exit_code == 0 and made is not None:
            self._ask(self._root / made)  # the preset alone knew where the folder goes: CMake runs again to answer
            self._jobs.run(made, [program("cmake"), str(self._root / made)], home, cancellable=False)
            self.select(made)
        return result_of(finished, command=said + " ".join(argv))

    def _environment(self) -> dict[str, str]:
        """Every command asks for it: none runs what a west workspace of another user says."""
        applications = [folder for source in self.sources() if zephyr.is_zephyr(self._core.runner.read_text((folder := self._root / source) / _FILE) or "")]
        if applications and (why := zephyr.refusal(self._root, *applications)):
            raise ValueError(why)
        python = environment_python(self._root) if Trust().trusts(self._root) else None
        return super()._environment() if python is None else with_its_packages(python, super()._environment())

    def setup(
        self,
        name: str,
        buildtype: str = "debug",
        native_files: list[str] | None = None,
        cross_files: list[str] | None = None,
        options: list[str] | None = None,
        source: str = "",
    ) -> RunResult:
        """Set up a new build folder `name` with these -D options ("NAME=value"); `cross_files` holds
        at most a toolchain file. It becomes the active one. `source`: which of setup_choices' sources, when there are several."""
        source = chosen(self.sources(), source)
        if native_files:
            raise ValueError("CMake has no native files: give a toolchain file as cross_files")
        folder = (self._root / name).resolve()
        if folder == self._root.resolve() or not folder.is_relative_to(self._root.resolve()):
            raise ValueError("a build folder goes in a folder of its own in the project")
        kind = _BUILD_TYPES.get(buildtype, buildtype)
        home = self._root / source  # what the project runs while it is set up runs where CMake does, and Python finds modules there
        argv = [program("cmake"), "-S", TOP, "-B", name if source == TOP else pathlib.Path(os.path.relpath(self._root / name, home)).as_posix(), *ninja(), "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
        argv += [f"-DCMAKE_BUILD_TYPE={kind}"] if kind else []
        argv += [f"-DCMAKE_TOOLCHAIN_FILE={path if source == TOP else self._root / path}" for path in (cross_files or [])[:1]]
        argv += self._environment_s_python(folder)
        argv += of_scikit_build(home, self._core.runner.read_text(self._root / source / _FILE) or "")
        argv += [f"-D{option}" for option in options or []]
        self._ask(folder)
        needs = self._core.environment_of_source(source)
        said = _going_to(source)
        finished = self._jobs.run(name, argv, home, cancellable=False, env=needs, title=said + " ".join(argv))
        if _refuses_the_project(finished):
            finished = self._jobs.run(name, argv := [*argv, _OLD_PROJECT], home, cancellable=False, env=needs, title=said + " ".join(argv))
        self._say_configured(folder, finished, source)
        if finished.exit_code == 0:
            self.select(name)
            if kind in self._configuration_choices():  # such a generator takes no CMAKE_BUILD_TYPE
                self._choose_configuration(kind)
        return result_of(finished, command=said + " ".join(argv))

    def reconfigure(self) -> RunResult:
        """Run CMake again on the active folder (after a CMakeLists.txt change)."""
        return self._configured(lambda folder: [program("cmake"), "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", str(folder)])

    def python(self) -> str:
        """The Python the active folder was set up with, "" when the project asks CMake for none."""
        folder = self._core.workspace.active_build
        return "" if folder is None else python_of(self._cache(folder.path))

    def _cache(self, folder: pathlib.Path) -> str | None:
        return self._core.runner.read_text(folder / "CMakeCache.txt")

    def _environment_s_python(self, folder: pathlib.Path) -> list[str]:
        """For a folder that found another one, before there was an environment say."""
        return [] if self._uses_environment(folder) else self._told_python(folder)

    def _uses_environment(self, folder: pathlib.Path) -> bool:
        python = environment_python(self._root)
        return python is not None and pathlib.Path(python_of(self._cache(folder))).parent == python.parent

    def _told_python(self, folder: pathlib.Path) -> list[str]:
        """Nothing for a project that looks for no Python, or has no environment to use."""
        python = environment_python(self._root) if Trust().trusts(self._root) else None
        return python_given(self._cache(folder), python) if python and python_of(self._cache(folder)) else []

    def use_environment(self) -> RunResult:
        """Run CMake again on the active folder, to use the project's Python environment instead of the Python it found first."""
        return self._configured(lambda folder: [program("cmake"), *self._environment_s_python(folder), "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", str(folder)])

    def wipe_rebuild(self) -> RunResult:
        """Set the active folder up again from nothing (`cmake --fresh`, which forgets the options
        set in it), then build everything again."""
        wiped = self._configured(lambda folder: [program("cmake"), "--fresh", *generator_of(self._cache(folder)), *kept(self.model()), *(self._told_python(folder) if self._uses_environment(folder) else []), str(folder)])
        if wiped.exit_code != 0 or wiped.cancelled:
            return wiped
        return self._on_active(lambda folder: [*self._build_argv(folder, []), "--clean-first"], True)

    def configure(self, name: str, value: str) -> RunResult:
        """Set the cache entry `name` of the active folder to `value`. "--coverage" ("true" or "false") counts the lines
        the tests run; "configuration" is what is built where the generator makes several."""
        if name == CONFIGURATION:
            return self._choose_configuration(value)
        if name == COVERAGE:
            return self._configured(lambda folder: [program("cmake"), *self._flags(value.lower() == "true"), str(folder)])
        return self._configured(lambda folder: [program("cmake"), f"-D{name}={value}", str(folder)])

    def configure_all(self, values: dict[str, str]) -> RunResult:
        """Set several cache entries of the active folder at once: {name: value}. "--coverage" and "configuration" as `configure` takes them."""
        made = RunResult("", 0, False, 0.0)
        for name in (CONFIGURATION, COVERAGE):
            if name in values and _stopped(made := self.configure(name, values[name])):
                return made
        asked = [f"-D{name}={value}" for name, value in values.items() if name not in (CONFIGURATION, COVERAGE)]
        return self._configured(lambda folder: [program("cmake"), *asked, str(folder)]) if asked else made

    def _clean_argv(self, folder: pathlib.Path) -> list[str]:
        return [program("cmake"), "--build", str(folder), *self._config(folder, "--config"), "--target", "clean"]

    def _install_argv(self, folder: pathlib.Path, part: str) -> list[str]:
        return [program("cmake"), "--install", str(folder), *self._config(folder, "--config"), *(["--component", part] if part else [])]

    def _parts_installed(self, folder: pathlib.Path) -> set[str]:
        return parts_installed(folder, self._core.runner.read_text)

    def _package_argv(self, folder: pathlib.Path) -> list[str]:
        if not (folder / _PACKING).is_file():
            raise ValueError("The project's CMakeLists.txt does not say how it is packed: it needs include(CPack)")
        return [program("cpack"), "--config", str(folder / _PACKING), "-B", str(folder), *self._config(folder, "-C")]

    def _checking_options(self, kind: str) -> list[str]:
        model, checks = self.model(), memory_checks.compiler_flags(kind)
        given = dict(option.removeprefix("-D").split("=", 1) for option in kept(model))
        compilers = {option.name: str(option.value) for option in (model.options if model else ()) if option.name in _COMPILERS and option.value}
        flags = {name: f"{given.get(name, '')} {checks}".strip() for name in FLAGS}
        ours = {name: value for name, value in (compilers | given | flags).items() if name != "CMAKE_BUILD_TYPE"}
        return [f"{name}={value}" for name, value in ours.items()]

    def setup_choices(self, source: str = "") -> SetupChoices:
        """The options that the project's CMake files declare, its toolchain files and its presets. `source`: only the options of that one
        of its sources, the folders that can be set up."""
        files, sources = self._own_files(), self.sources()
        above = "" if source in ("", TOP) else f"{chosen(sources, source)}/"
        options = cmake_options((path for path in files if path.startswith(above)), self._own_text)
        home = self._root / self._with_presets(source)
        return SetupChoices(options, (), toolchain_files(files, self._own_text), tuple(_named(home)), sources, with_own_toolchain(home, self._root))

    def test(self, names: list[str] | None = None, repeat: int = 1) -> RunResult:
        """Build the active folder, then run its tests with ctest, or only those of `names`; their results become facts.
        In a folder built with --coverage, the lines they ran too. `repeat`: each up to that many times, until it fails: for a
        test that fails now and then."""
        return self._test(names or [], repeat)

    def _configured(self, argv_of) -> RunResult:
        folder = self._core.workspace.active_build
        if folder is not None:
            self._ask(folder.path)
        refused = []
        home = self._root / ((folder and self._build.made_from(folder.path)) or TOP)
        result = self._on_active(argv_of, False, lambda _folder, finished: refused.append(_refuses_the_project(finished)) or result_of(finished), cwd=home)
        if any(refused):
            result = self._on_active(lambda path: [(argv := argv_of(path))[0], _OLD_PROJECT, *argv[1:]], False, cwd=home)
        if folder is not None:
            self._list_tests(folder.path)
            self._publish(folder.path)
        return result

    def _flags(self, counted: bool) -> list[str]:
        """The compilers' flags with --coverage, or without."""
        options = {option.name: str(option.value) for option in self.model().options}
        said = {name: [flag for flag in options[name].split() if flag != COVERAGE] for name in FLAGS if name in options}
        return [f"-D{name}={' '.join([*flags, *([COVERAGE] if counted else [])])}" for name, flags in said.items()]

    def _configuration_choices(self) -> tuple[str, ...]:
        """None where the generator makes one build."""
        if self._core.workspace.active_build is None:
            return ()
        return next((option.choices for option in self.model().options if option.name == CONFIGURATION), ())

    def _choose_configuration(self, name: str) -> RunResult:
        folder = self._core.workspace.active_build
        if name not in self._configuration_choices():
            raise ValueError(f"no configuration named {name!r}")
        self._build.configurations[folder.name] = name
        self._save(configurations=self._build.configurations)
        self._list_tests(folder.path)
        self.select(folder.name)
        return RunResult("", 0, False, 0.0)

    def _restore(self, saved: dict) -> None:
        chosen = saved.get("configurations")
        self._build.configurations.update({str(name): str(each) for name, each in chosen.items()} if isinstance(chosen, dict) else {})

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        return with_reports(self._build.model(folder), self._core.workspace.root)

    def _counts_lines(self, model: BuildModel) -> bool:
        """The project may have an option of its own for it: what the compiler is told is what counts."""
        read = self._core.runner.read_text
        flags = compile_flags(model.folder, read, "".join(self._build.configuration(model.folder)))
        return any(map(_COUNTED.search, [*flags, read(model.folder / "compile_commands.json") or ""]))

    def _compiler(self, folder: pathlib.Path) -> tuple[str, str]:
        return compiler_of(folder, self._core.runner.read_text)

    def _config(self, folder: pathlib.Path, flag: str) -> list[str]:
        return [part for name in self._build.configuration(folder) for part in (flag, name)]

    def _changed_files(self, folder: pathlib.Path) -> list[str]:
        source = self._root / (self._build.made_from(folder) or TOP)
        return changed_since(self._root, [str(source / file) for file in input_files(folder, self._core.runner.read_text)], last_reply(folder))

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        jobs = [] if (folder / "build.ninja").is_file() else ["--parallel", str(self._most_at_once or machine.processors())]  # make builds one at a time else, and as many as it can without a number
        return [program("cmake"), "--build", str(folder), *self._config(folder, "--config"), *jobs, *(["--target", *targets] if targets else [])]

    def _compile(self, targets: list[str]) -> RunResult:
        folder = self._core.workspace.active_build
        if folder is not None and not has_reply(folder.path):  # set up outside Candide: it was never asked
            configured = self.reconfigure()
            if _stopped(configured):
                return configured
        return super()._compile(targets)

    def _built(self, argv_of, whole: bool) -> RunResult:
        folder = self._core.workspace.active_build
        result = super()._built(argv_of, whole)
        if folder is not None:
            self._list_tests(folder.path)  # gtest_discover_tests finds them once built
            self._publish(folder.path)
        return result

    def _test(self, names: list[str], repeat: int = 1) -> RunResult:
        built = self._compile(self._targets_of(names))  # ctest runs what is there, be it older than the files
        if _stopped(built):
            return built
        chosen = ["-R", f"^({'|'.join(map(quoted, names))})$"] if names else []
        again = ["--repeat", f"until-fail:{repeat}"] if repeat > 1 else []
        return self._ctest(
            names,
            lambda folder: [
                "--test-dir", str(folder), *self._config(folder, "-C"), "--no-tests=ignore",
                "--parallel", str(machine.processors()), *again, *chosen,
            ],
            repeat > 1,
        )

    def _targets_of(self, names: list[str]) -> list[str]:
        """What to build to run these tests: their programs, or everything when it is not known to be enough."""
        model = self.model()
        return targets_of_tests(model, names, self._core.runner.read_text) if names and model is not None else []

    def _times_run(self, _model: BuildModel, finished: Finished) -> int:
        """ctest's report has only the last run of each."""
        started = Counter(found[1] for line in finished.lines if (found := _TEST_STARTS.match(strip_ansi(line))))
        return max(started.values(), default=0)

    def _ctest(self, names: list[str], asked, repeats: bool = False) -> RunResult:
        """`names`: empty when all tests run, for the history."""

        def argv(folder: pathlib.Path) -> list[str]:
            (folder / RESULTS_FILE).unlink(missing_ok=True)
            return [program("ctest"), *asked(folder), "--output-on-failure", "--output-junit", str(folder / RESULTS_FILE)]

        return self._run_tests(names, argv, repeats)

    def _activate(self, preferred: str | None) -> str | None:
        name = super()._activate(preferred)
        # ctest runs the scripts of the build folder: a folder from elsewhere waits for the user's build.
        if name is not None and Trust().trusts(self._root):
            # Off the UI thread: ctest is asked what the tests are, and the window told again.
            threading.Thread(target=self._look_at, args=(self._root / name,), name="candide-ctest", daemon=True).start()
        return name

    def _look_at(self, folder: pathlib.Path) -> None:
        with self._questioned:
            if not folder.is_dir():
                return
            self._ask(folder)
            self._list_tests(folder)
        self._publish(folder)

    def _publish(self, folder: pathlib.Path) -> None:
        """What is known of the folder has changed: read here, off the window's thread."""
        now, workspace = self._build.folder(folder), self._core.workspace

        def land() -> None:
            active = workspace.active_build
            workspace.set_active_build(now if active is not None and active.path == folder else active)

        self._core.post(land)

    def _ask(self, folder: pathlib.Path) -> None:
        """What CMake must tell of the folder the next time it runs there."""
        try:
            write_query(folder)
        except OSError:
            _LOGGER.exception("cannot ask CMake about %s", folder)

    def _list_tests(self, folder: pathlib.Path) -> None:
        lines: list[str] = []
        try:
            if self._core.runner.run(listing(folder, *self._config(folder, "-C")), self._root, lines.append).wait(_LISTING_SECONDS) == 0:
                keep_listing(folder, lines)
        except Exception:  # no ctest, a folder gone meanwhile: the last known tests stay
            _LOGGER.warning("cannot list the tests of %s", folder, exc_info=True)


def _refuses_the_project(finished: Finished) -> bool:
    return finished.exit_code != 0 and any(_TOO_OLD in line for line in finished.lines)


def _stopped(result: RunResult) -> bool:
    return result.exit_code != 0 or result.cancelled


def write_query(folder: pathlib.Path) -> None:
    """Asks CMake to leave what it knows in the build folder, the next time it configures it."""
    query = folder / QUERY_FILE
    query.parent.mkdir(parents=True, exist_ok=True)
    query.write_text(json.dumps(QUERY), encoding="utf-8")


def listing(folder: pathlib.Path, *configuration: str) -> list[str]:
    return [program("ctest"), "--test-dir", str(folder), *configuration, "--show-only=json-v1"]


def keep_listing(folder: pathlib.Path, lines: list[str]) -> None:
    """The tests that ctest listed, for `read_model`."""
    (folder / TESTS_FILE).write_text("\n".join(lines[_first_brace(lines):]), encoding="utf-8")


def _first_brace(lines: list[str]) -> int:
    """ctest says which folder it enters before the JSON."""
    return next((index for index, line in enumerate(lines) if line.startswith("{")), 0)


def quoted(name: str) -> str:
    """`name` in a CMake regular expression."""
    return re.sub(r"([][.*+?^$()|\\])", r"\\\1", name)


def ninja() -> list[str]:
    """Ninja when there is one, the bundled one included: it builds in parallel and Trends reads its log."""
    if found := shutil.which("ninja") or ninja_env().get("NINJA"):
        return ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={found}"]
    return []


def kept(model: BuildModel | None) -> list[str]:
    """--fresh empties the cache: what the project's options and the build type were set to goes along."""
    names = ("CMAKE_BUILD_TYPE", "CMAKE_TOOLCHAIN_FILE", "CMAKE_EXPORT_COMPILE_COMMANDS", "CMAKE_INSTALL_PREFIX", *FLAGS)
    options = model.options if model is not None else ()
    said = {True: "ON", False: "OFF"}
    return [
        f"-D{option.name}={said.get(option.value, option.value) if isinstance(option.value, bool) else option.value}"
        for option in options
        if (option.section == "user" or option.name in names) and option.value != ""
    ]


def _named(folder: pathlib.Path, kind: str = "configure") -> list[str]:
    return [preset.name for preset in read_presets(folder) if preset.kind == kind]


def _going_to(source: str) -> str:
    """What is shown before a command that runs in one of the project's folders."""
    return "" if source == TOP else f"cd {shlex.quote(source)} && "


def _said_folder(lines: tuple[str, ...], root: pathlib.Path) -> str | None:
    """CMake ends with "-- Build files have been written to: <folder>"."""
    mark = "Build files have been written to: "
    said = next((line.partition(mark)[2].strip() for line in reversed(lines) if mark in line), "")
    path = pathlib.Path(said)
    return path.relative_to(root).as_posix() if said and path.is_relative_to(root) else None
