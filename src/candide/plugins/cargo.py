"""Rust projects: built, checked, tested and told of by cargo, in the folder of the project's Cargo.toml, where cargo reads
its own configuration. A build folder is a profile here."""

from __future__ import annotations

import dataclasses
import functools
import json
import os
import pathlib
import platform
import tempfile
import time
import tomllib
from collections.abc import Callable

from candide.core import programs, rust_coverage, rustup
from candide.core.ansi import OWN_COLOURS
from candide.core.build_system import built_before
from candide.core.by_files import ByFiles
from candide.core.files import is_own_file
from candide.core.rust_coverage import Counter
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins.below import folders_with, may_have_one
from candide.plugins.build_model import BuildModel, Option, ReadText, Target, Test, TestResult
from candide.plugins.cargo_crates import crates_apart, keep_crate, kept_crate
from candide.plugins.cargo_messages import FORMAT, PROGRESS, Messages
from candide.plugins.cargo_project import (
    DEFAULT, CargoProject, Crate, built_for, feature_flags, feature_names, on_by_default, own_harness, profile_flags, profiles_of, project_of, runs_here,
)
from candide.plugins.cargo_tests import OWN_HARNESS, doc_filter, doc_place, results_of, tests_of
from candide.plugins.compiler_output import resolve, shown
from candide.plugins.coverage_model import Counted, from_lcov
from candide.plugins.gcov_coverage import CHANNEL as COVERAGE_CHANNEL
from candide.plugins.make import is_make_project
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.miri_rounds import MiriMessages, in_rounds
from candide.plugins.toolchain import CHECK_SOURCE, ToolchainPlugin, ToolError, check_trusted, is_in

_FILE = "Cargo.toml"
_OTHERS = ("meson.build", "CMakeLists.txt", "fpga.toml")  # one of them at the root builds the project
_OTHERS_ABOVE = ("go.mod", "go.work", "package.json", "platformio.ini")  # and these, when the crate is in a folder below
_PROFILE = "profile"
_ENV = {"CARGO_TERM_COLOR": "always", "CARGO_TERM_PROGRESS_WHEN": "never"}
_LOOKING_ENV = {"RUSTUP_AUTO_INSTALL": "0"}  # to look at a project downloads no toolchain
_SUFFIX = ".exe" if os.name == "nt" else ""
_MIRI = ("+nightly", "miri")  # only a nightly toolchain has it
_MIRI_FLAGS = "-Zmiri-disable-isolation"  # without it a test may not read a file nor the clock
_LACKS = {
    rust_coverage.PROGRAM: "no coverage: cargo-llvm-cov is not installed (File > Set Up Tools)",
    rust_coverage.TOOLS: "no coverage: Rust's llvm-tools are not installed (File > Set Up Tools)",
}


def _counted_by(counter: Counter, argv_of):
    """`cargo test` with the same words, by what counts the lines: it builds in a folder of its own."""
    return lambda folder: [counter.program, "llvm-cov", "test", "--no-report", *argv_of(folder)[2:]]


def _wanted(core) -> tuple[str | None, bool] | None:
    """The crate that is built, None while the user has not said which, and whether there are several."""
    root = core.workspace.root
    if _built_by_another(root):
        return None
    manifest = manifest_of(root)
    if manifest is not None:
        return manifest, False
    crates = crates_below(core)
    main = [path for path in crates if may_have_one(_folder_of(path))]
    if not main:  # a crate that only tests or examples have does not make a Rust project of the folder
        return None
    kept = kept_crate(core.persist_dir)
    chosen = kept if kept in crates else main[0] if len(main) == 1 else None
    return chosen if chosen is not None and is_own_file(root, chosen) else None, len(crates) > 1


def _start(core, wanted: tuple[str | None, bool]) -> Callable[[], None] | None:
    chosen, among_several = wanted
    if among_several:
        _choose_among(core)
    return None if chosen is None else CargoPlugin(core, chosen).stop


def manifest_of(root: pathlib.Path) -> str | None:
    """The project's Cargo.toml: its own, or the one its pyproject.toml has maturin build."""
    if (root / _FILE).is_file():
        return _FILE
    try:
        said = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["maturin"]["manifest-path"]
        manifest = (root / said).resolve()
        return manifest.relative_to(root).as_posix() if manifest.is_file() else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def _up_to(folder: pathlib.Path, root: pathlib.Path) -> list[pathlib.Path]:
    """Where cargo reads its configuration, of the project's own folders: the nearest first."""
    return [each for each in (folder, *folder.parents) if each.is_relative_to(root)]


def _built_by_another(root: pathlib.Path) -> bool:
    """Whether one of another build system's files at the top builds the project."""
    return any((root / other).is_file() for other in _OTHERS)


def crates_below(core) -> list[str]:
    """The crates of the project that are in folders of their own, when nothing else builds the project."""
    root = core.workspace.root
    if any((root / file).is_file() for file in _OTHERS_ABOVE) or built_before(core, "cargo") or folders_with("go.mod", root):
        return []
    if not folders_with(_FILE, root) or is_make_project(root, core.workspace.files()):  # the first: a big folder without crates is not read whole
        return []
    return _apart(core)


def _apart(core) -> list[str]:
    root, files = core.workspace.root, core.workspace.files()
    needs_its_own = Trust().needs_its_own(root)  # a clone put in the folder is not the project
    return [path for path in crates_apart(files) if not needs_its_own(_folder_of(path))]


def _folder_of(path: str) -> str:
    """The folder of a crate, from the project's own: "" for one at its top."""
    return path.rpartition("/")[0]


def _choose_among(core) -> None:
    """`cargo.crates` and `cargo.use_crate`: which of the crates is built."""

    def crates_of_the_project() -> list[str]:
        """The crates of the project that are each built alone, by their Cargo.toml."""
        return _apart(core)

    def use_crate(path: str) -> str:
        """Build the crate of `path` from now on, instead of the one that is built."""
        check_trusted(CargoPlugin.title, core.workspace.root)
        if path not in _apart(core):
            raise ToolError(f"{path} is no crate of the project")
        if core.persist_dir is None:
            raise ToolError("nothing can be kept in this folder: Candide has no .candide folder there")
        keep_crate(core.persist_dir, path)
        core.plugins_by_files.look()
        return f"{path} is built from now on"

    core.commands.command("cargo.crates")(crates_of_the_project)
    core.commands.command("cargo.use_crate", mutating=True)(use_crate)


activate = ByFiles(_wanted, _start, (_FILE, "pyproject.toml"))


class CargoBuild:
    name = "cargo"

    def __init__(self, manifest: pathlib.Path, read_text: ReadText):
        self._read_text = read_text
        self._manifest = manifest
        self.project = CargoProject(manifest.parent, manifest.parent / "target")  # until cargo was asked

    def folders(self) -> list[BuildFolder]:
        return [BuildFolder(self.project.target / name, name, None, []) for name in self.profiles()]

    def profiles(self) -> list[str]:
        return profiles_of(self._read_text(self.project.root / _FILE) or "")


class CargoPlugin(ToolchainPlugin):
    title = "Cargo"
    env = _ENV

    def __init__(self, core, manifest: str):
        self.file = manifest
        self._features: dict[str, bool] = {}  # those the user turned on or off
        self._given: dict | None = None  # what rust-analyzer was last told of them
        self._programs: dict[tuple[str, str], pathlib.Path] = {}  # (profile, crate): what runs its tests
        self._built_at: dict[tuple[str, str], pathlib.Path] = {}  # (profile, target): where cargo said it is
        super().__init__(core, CargoBuild(core.workspace.root / manifest, core.runner.read_text))
        core.server_settings["rust"] = self._for_the_analyzer

    def stop(self) -> None:
        self._core.server_settings.pop("rust", None)
        super().stop()

    @property
    def folder(self) -> pathlib.Path:
        """Where cargo is started: the folder of the manifest, where it reads `.cargo/config.toml` and `rust-toolchain.toml`."""
        return (self._root / self.file).parent

    def _commands(self):
        return {
            **super()._commands(),
            "select": (self.select, True),
            "build_test": (self.build_test, True),
            "check": (self.check, True),
            "find_errors": (self.find_errors, True),
            "wipe_rebuild": (self.wipe_rebuild, True),
            "configure": (self.configure, True),
            "test_command": (self.test_command, False),
        }

    # The project, as cargo tells it

    def _matters(self, path: str) -> bool:
        return path.endswith(".rs") or pathlib.PurePath(path).name == _FILE

    def _ask(self) -> None:
        code, lines = self._answered([self._cargo(), "metadata", "--no-deps", "--format-version=1"], _LOOKING_ENV, self.folder)
        if code != 0:
            self._say(next((line for line in lines if line.startswith("error")), "cannot read the project"))
            return
        project = project_of(json.loads(next(line for line in lines if line.startswith("{"))))
        self._build.project = dataclasses.replace(project, crates=tuple(map(self._with_harness, project.crates)))

    def _with_harness(self, crate: Crate) -> Crate:
        """`cargo metadata` does not say it."""
        manifest = self._core.runner.read_text(crate.folder / _FILE) or ""
        return dataclasses.replace(crate, harness=(crate.kind, crate.name) not in own_harness(manifest))

    def _tell(self) -> None:
        super()._tell()
        analyzer = self._core.code_model.provider_of("rust")
        if analyzer is not None and self._given is not None and self._given != self._chosen_for_the_analyzer():
            analyzer.restart()

    def _for_the_analyzer(self) -> dict:
        self._given = self._chosen_for_the_analyzer()
        elsewhere = {} if self.file == _FILE else {"linkedProjects": [str(self._root / self.file)]}  # it looks one folder below, no further
        return {"cargo": self._given, **elsewhere}

    def _chosen_for_the_analyzer(self) -> dict:
        """Before cargo was asked, those the user chose last time."""
        known = bool(self._build.project.crates)
        features = self._chosen_features() if known else [name for name, on in self._features.items() if on and not name.endswith(DEFAULT)]
        return {"features": sorted(features), "noDefaultFeatures": not self._defaults_on()}

    def _read_tests(self) -> list[Test]:
        project, found = self._build.project, {}
        for crate in project.crates:
            if crate.tested and not crate.harness:
                path = self._id(crate)
                found[f"{path}::{OWN_HARNESS}"] = Test(f"{path}::{OWN_HARNESS}", (), path, 0)
            elif crate.tested:
                for test in tests_of(crate, project.root.resolve(), self._id(crate), self._core.runner.read_text):
                    found.setdefault(test.name, Test(test.name, (), shown(test.path, self._root), test.line))
        return list(found.values())

    # What the window and the agents read

    def _id(self, crate: Crate) -> str:
        """What the names of its tests begin with: its root file."""
        return shown(crate.source, self._root)

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        project = self._build.project
        return BuildModel(
            folder,
            targets=tuple(self._target(folder, crate) for crate in project.crates if crate.kind in ("lib", "bench") or crate.runs),
            tests=tuple(self._with_program(test, folder.name) for test in self._all_tests()),
            results=self._results.get(folder.name, ()),
            options=self._options(folder.name) if Trust().trusts(self._root) else (),
            printed_from=project.root,
        )

    def _target(self, folder: pathlib.Path, crate: Crate) -> Target:
        source = self._id(crate)
        if crate.kind == "bench":
            command = (self._cargo(), "bench", *self._chosen(crate))
            return Target(crate.shown, "benchmark", crate.package, (), folder=str(self.folder), command=command)
        if not crate.runs:
            return Target(crate.shown, "library", crate.package, ())
        program = self._built_at.get((folder.name, crate.shown)) or crate.program(folder, _SUFFIX)
        if not self._for_another_machine():
            return Target(crate.shown, "executable", crate.package, (str(program),), source=source, folder=str(self._root))
        command = (self._cargo(), "run", *self._asked(folder, crate), "--")
        return Target(crate.shown, "executable", crate.package, (str(program),), source=source, folder=str(self.folder), command=command)

    def _for_another_machine(self) -> bool:
        """A board, or the web: cargo starts such a program with the one that the project names, as probe-rs."""
        folder = self._build.project.root
        texts = (self._core.runner.read_text(above / ".cargo" / name) for above in _up_to(folder, self._root) for name in ("config.toml", "config"))
        machine = next(filter(None, (built_for(text) for text in texts if text)), "")
        return bool(machine) and not runs_here(machine, platform.system(), platform.machine())

    def _with_program(self, test: Test, profile: str) -> Test:
        crate = None if doc_place(test.name) else self._crate_of(test.name)
        program = self._programs.get((profile, self._id(crate))) if crate is not None else None
        if program is None:
            return test
        name = test.name.removeprefix(self._id(crate) + "::")
        arguments = ("--exact", name, "--include-ignored", "--nocapture") if crate.harness else ()
        said = (("CARGO_MANIFEST_DIR", str(crate.folder)),)
        return dataclasses.replace(
            test, command=(str(program), *arguments), folder=str(crate.folder), environment=said
        )

    def _crate_of(self, name: str) -> Crate | None:
        return next((crate for crate in self._build.project.crates if crate.tested and is_in(name, self._id(crate))), None)

    def _options(self, profile: str) -> tuple[Option, ...]:
        project, on = self._build.project, self._features_on()
        by_default = on_by_default(project)
        about = "What is built and tested: debug is quick to build, release is quick to run"
        return (
            Option(_PROFILE, "core", "combo", profile, tuple(self._build.profiles()), about),
            *(
                Option(name, "base", "boolean", name in on, (), "a feature, on by default" if of in by_default else "a feature")
                for name, of in feature_names(project).items()
            ),
        )

    def _defaults_on(self) -> bool:
        return all(self._features.get(name, True) for name, (_package, feature) in feature_names(self._build.project).items() if feature == DEFAULT)

    def _features_on(self) -> set[str]:
        by_default = on_by_default(self._build.project) if self._defaults_on() else set()
        return {name for name, of in feature_names(self._build.project).items() if of in by_default or self._features.get(name, False)}

    def configure(self, name: str, value: str) -> RunResult:
        """Choose the profile to build and test with ("profile"), or turn a feature of the project on or off ("true" or "false")."""
        if name == _PROFILE:
            self.select(value)
            return RunResult("", 0, False, 0.0)
        features, on = feature_names(self._build.project), value.lower() == "true"
        if name not in features:
            raise ToolError(f"no feature named {name!r}")
        if not on and features[name][1] != DEFAULT and self._defaults_on() and features[name] in on_by_default(self._build.project):
            raise ToolError(f"{name} is on by default: turn off default, then turn on the others")
        self._features = {**self._features, name: on}
        self._save(features=self._features)
        self._core.post(self._tell)
        return RunResult("", 0, False, 0.0)

    def _restore(self, saved: dict) -> None:
        chosen = saved.get("features")
        self._features = {str(name): bool(on) for name, on in chosen.items()} if isinstance(chosen, dict) else {}

    # Building

    def _cargo(self) -> str:
        return programs.find("cargo", outside=[self._root]) or "cargo"

    def _asked(self, folder: pathlib.Path, *crates: Crate) -> list[str]:
        """The profile, and what is built: everything without `crates`."""
        return [*profile_flags(folder.name), *self._chosen(*crates)]

    def _chosen(self, *crates: Crate) -> list[str]:
        """What is built, and the features."""
        packages = list(dict.fromkeys(crate.package for crate in crates))
        chosen = [flag for package in packages for flag in ("-p", package)] + [
            flag for flags in dict.fromkeys(crate.flags for crate in crates) for flag in flags  # one --lib is for all of them
        ]
        everything = ["--workspace"] if not crates and len(self._build.project.packages) > 1 else []
        features = [
            flag for package in (packages if len(packages) == 1 else [""])
            for flag in feature_flags(self._build.project, self._chosen_features(), self._defaults_on(), package)
        ]
        return [*everything, *chosen, *features]

    def _chosen_features(self) -> list[str]:
        features = feature_names(self._build.project)
        return [name for name, on in self._features.items() if on and name in features and features[name][1] != DEFAULT]

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        crates = [self._crate_named(target) for target in targets]
        return [self._cargo(), "build", *self._asked(folder, *crates), FORMAT]

    def _crate_named(self, target: str) -> Crate:
        found = next((crate for crate in self._build.project.crates if crate.shown == target and (crate.runs or crate.kind in ("lib", "bench"))), None)
        if found is None:
            raise ToolError(f"no target named {target!r}")
        return found

    def _built(self, argv_of, whole: bool) -> RunResult:
        return self._cargo_run(argv_of, whole=whole)[0]

    def _cargo_run(self, argv_of, messages=None, **how) -> tuple[RunResult, Finished | None]:
        env = {**PROGRESS, **(how.pop("env", None) or {})}
        return self._run(argv_of, messages or Messages(self._build.project.root, self._root), env=env, cwd=self.folder, **how)

    def check(self) -> RunResult:
        """Read the project with clippy, cargo's linter; what it says shows in Problems, beside what the build says."""
        argv_of = lambda folder: [self._cargo(), "clippy", *self._asked(folder), "--all-targets", FORMAT]  # noqa: E731
        return self._cargo_run(argv_of, source=CHECK_SOURCE)[0]

    def _said(self, argv: list[str]) -> str:
        return " ".join(["cargo", *(word for word in argv[1:] if word != FORMAT)])

    def _ended(self, folder: pathlib.Path, messages: Messages) -> None:
        """Where the programs are."""
        profile = folder.name
        crates = {(crate.source, crate.kind == "lib"): crate for crate in self._build.project.crates}
        for program, artifact in messages.programs.items():
            target = artifact["target"]
            crate = crates.get((pathlib.Path(target["src_path"]), target["kind"] not in (["bin"], ["example"], ["test"], ["bench"])))
            if crate is None:
                continue
            if artifact["profile"]["test"]:
                self._programs[profile, self._id(crate)] = program
            else:
                self._built_at[profile, crate.shown] = program

    def wipe_rebuild(self) -> RunResult:
        """Delete what the active profile built (`cargo clean`), then build everything again."""
        wiped = self._on_active(
            lambda folder: [self._cargo(), "clean", *(profile_flags(folder.name) or ["--profile", "dev"])], False, cwd=self.folder
        )
        return wiped if wiped.exit_code != 0 or wiped.cancelled else self.build()

    # Testing

    def test(self, names: list[str] | None = None, coverage: bool = False) -> RunResult:
        """Run the tests with cargo, or only those of `names` (a test, a module or a file of `cargo.tests`); their results become
        facts. `coverage`: also which lines they ran, as facts of kind "coverage" (it needs cargo-llvm-cov, and builds apart)."""
        return self._test(names or [], coverage)

    def build_test(self, name: str) -> RunResult:
        """Build the program that runs a test, without running it."""
        if doc_place(name):
            raise ToolError("cargo runs the documentation's examples itself: they are no program")
        crate = self._crate_of(name)
        if crate is None:
            raise ToolError(f"no test named {name!r}")
        return self._built(lambda folder: [self._cargo(), "test", "--no-run", *self._asked(folder, crate), FORMAT], False)

    def test_command(self, name: str) -> Target:
        """What runs one test alone, from the folder of the crate it is in: the command, that folder and what is set for it."""
        self._check_trusted()
        if doc_place(name):
            raise ToolError("an example of the documentation is named by its line, which is another one in an older commit")
        crate = self._crate_of(name)
        if crate is None:
            raise ToolError(f"no test named {name!r}")
        build_folder = self._core.workspace.active_build or self._build.folders()[0]  # it says which profile the tests run with
        runs = self._these([name], told=False) if crate.harness else self._of_own_harness(crate, told=False)
        return Target(name, "test", name, (), folder=str(self.folder), command=tuple(runs(build_folder)))

    def find_errors(self) -> RunResult:
        """Run all the tests in Miri, Rust's interpreter: it stops at undefined behaviour and at a data race between threads, and says what was
        never freed. What it cannot run, as a function of a C library, is skipped."""
        self._check_trusted()
        miri = self._miri()
        project = self._build.project
        messages = MiriMessages(project.root, self._root)

        def ran(crates: list[Crate], words: list[str]) -> tuple[RunResult, list[str]]:
            argv_of = lambda folder: [*miri, "test", *self._asked(folder, *crates), *words]  # noqa: E731
            result, finished = self._cargo_run(argv_of, messages, env={**_LOOKING_ENV, "MIRIFLAGS": f"{os.environ.get('MIRIFLAGS', '')} {_MIRI_FLAGS}".strip()})
            return result, list(finished.lines) if finished is not None else []

        results: list[TestResult] = []
        said: list[RunResult] = []
        for crate in [crate for crate in project.crates if crate.tested and crate.harness]:
            read = functools.partial(results_of, id_of=lambda _program, crate=crate: self._id(crate), shown=self._printed)
            found, runs = in_rounds(functools.partial(ran, [crate]), read, self._id(crate))
            results, said = results + found, said + runs
            if runs[-1].cancelled:
                return runs[-1]
        if any(crate.kind == "lib" for crate in project.crates):
            result, lines = ran([], ["--doc", "--no-fail-fast"])
            results, said = results + results_of(lines, self._crate_run_by, self._printed), [*said, result]
            if result.cancelled:
                return result
        if not said:
            raise ToolError("no test here that cargo runs itself")
        ended = next((run.exit_code for run in said if run.exit_code), 0)  # the last run counts the problems of all
        whole = dataclasses.replace(said[-1], command=" ".join(["cargo", *_MIRI, "test"]), exit_code=ended, seconds=sum(run.seconds for run in said))
        return self._keep_results(tuple(results), [whole], all(crate.harness for crate in project.crates if crate.tested), watched=True)

    def _miri(self) -> list[str]:
        """What runs it; ToolError when it is not there, for `cargo +nightly` would download a toolchain."""
        rustup_ = rustup.beside(self._cargo())
        if not rustup_.is_file():
            raise ToolError("Miri, which finds memory errors, comes with Rust's own installer: https://rustup.rs")
        code, _said = self._answered([str(rustup_), "which", "--toolchain", "nightly", "cargo-miri"], _LOOKING_ENV)
        if code != 0:
            raise ToolError(f"Miri, which finds memory errors, is not installed: File > Set Up Tools installs it ({rustup.INSTALL_MIRI})")
        return [self._cargo(), *_MIRI]

    def _test(self, names: list[str], coverage: bool = False) -> RunResult:
        chosen = self._known(names)
        docs = [name for name in chosen if doc_place(name)]
        crates = {name: self._crate_of(name) for name in chosen if not doc_place(name)}
        if unknown := [name for name, crate in crates.items() if crate is None]:
            raise ToolError(f"no test named {unknown[0]!r}")
        own = list(dict.fromkeys(crate for crate in crates.values() if not crate.harness))
        ours = [name for name, crate in crates.items() if crate.harness]
        runs = [self._every_test()] if not names else [*([self._these(ours)] if ours else []), *map(self._of_own_harness, own)]
        counter, started = self._counter() if coverage else Counter(), time.time()
        if counting := coverage and not counter.lacks:
            self._ask_counter(counter, "clean", "--profraw-only")
            runs = [_counted_by(counter, argv_of) for argv_of in runs]
        if docs or (counting and not names and any(crate.kind == "lib" for crate in self._build.project.crates)):
            runs.append(self._docs(docs))  # cargo-llvm-cov leaves them out
        done = []
        for argv_of in runs:
            done.append(self._cargo_run(argv_of, env={**OWN_COLOURS, **counter.env}))
            if done[-1][0].cancelled:
                return done[-1][0]
        lines = [line for _result, finished in done if finished is not None for line in finished.lines]
        with_their_own = {self._id(crate): crate.name for crate in self._build.project.crates if not crate.harness}
        results = tuple(results_of(lines, self._crate_run_by, self._printed, with_their_own))
        lines = self._lines_of(counter, started) if counting and results else Counted(said=_LACKS.get(counter.lacks, ""))
        return self._keep_results(results, [result for result, _finished in done], not names, lines)

    def _counter(self) -> Counter:
        self._check_trusted()  # the toolchain is the one the project names
        _code, said = self._answered([programs.find("rustc", outside=[self._root]) or "rustc", "--print", "sysroot"], _LOOKING_ENV, self.folder)
        found = rust_coverage.counter(said[-1] if said else "", [self._root])
        return dataclasses.replace(found, env={**found.env, "CARGO": self._cargo(), "CARGO_LLVM_COV_SETUP": "no"})  # it installs nothing

    def _ask_counter(self, counter: Counter, *words: str) -> None:
        if (folder := self._core.workspace.active_build) is not None:
            argv = [counter.program, "llvm-cov", *words]
            self._jobs.run(folder.name, argv, self.folder, cancellable=True, channel=COVERAGE_CHANNEL, env={**self.env, **counter.env})

    def _lines_of(self, counter: Counter, started: float) -> Counted:
        with tempfile.TemporaryDirectory(prefix="candide-coverage-") as place:
            report = pathlib.Path(place) / "lcov.info"
            self._ask_counter(counter, "report", "--lcov", f"--output-path={report}", *profile_flags(self._core.workspace.active_build.name))
            return self._count(from_lcov(self._core.runner.read_text(report) or ""), started)

    def _of_own_harness(self, crate: Crate, told: bool = True):
        return lambda folder: [self._cargo(), "test", *self._asked(folder, crate), *([FORMAT] if told else [])]

    def _every_test(self):
        return lambda folder: [self._cargo(), "test", "--no-fail-fast", *self._asked(folder), FORMAT]

    def _these(self, names: list[str], told: bool = True):
        """`told`: cargo also says what each test did as JSON, which a search of the commit that broke it does not read."""
        by_crate: dict[Crate, list[str]] = {}
        for name in names:
            crate = self._crate_of(name)
            by_crate.setdefault(crate, []).append(name.removeprefix(self._id(crate) + "::"))
        said = list(dict.fromkeys(name for of_crate in by_crate.values() for name in of_crate))
        return lambda folder: [
            self._cargo(), "test", "--no-fail-fast", *self._asked(folder, *by_crate), *([FORMAT] if told else []),
            "--", "--exact", "--include-ignored", *said,
        ]

    def _docs(self, names: list[str]):
        words = list(dict.fromkeys(map(doc_filter, names)))
        return lambda folder: [self._cargo(), "test", "--doc", "--no-fail-fast", *self._asked(folder), FORMAT, "--", *words]

    def _crate_run_by(self, program: pathlib.Path) -> str:
        whole = pathlib.Path(os.path.normpath(self.folder / program))
        return next((crate for (_profile, crate), known in self._programs.items() if known == whole), program.name)

    def _printed(self, file: str) -> str:
        """A file as cargo names it, as it is shown."""
        return shown(resolve(file, self._build.project.root), self._root)
