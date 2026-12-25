"""Rust projects: built, tested and told of by cargo, through the core's runner. A build folder is a profile here. Cargo
runs programs the project brings (build scripts, macros), so nothing of it runs in a folder the user does not trust."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import pathlib
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor

from candide.core import programs
from candide.core.facts import Fact
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins.build_model import BuildModel, Option, ReadText, Target, Test, TestResult
from candide.plugins.build_plugin import BuildPlugin, result_of
from candide.plugins.cargo_messages import FORMAT, Messages
from candide.plugins.cargo_project import (
    DEFAULT, CargoProject, Crate, feature_flags, feature_names, on_by_default, profile_flags, profiles_of, project_of,
)
from candide.plugins.cargo_tests import doc_filter, doc_place, results_of, tests_of
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import resolve, shown
from candide.plugins.meson_jobs import Finished, RunResult

_LOGGER = logging.getLogger(__name__)
_FILE = "Cargo.toml"
_OTHERS = ("meson.build", "CMakeLists.txt", "fpga.toml")  # one of them at the root builds the project
_PROFILE = "profile"
_LOOK_SECONDS = 30.0
_SETTLE_SECONDS = 0.5  # several files are saved together
_ENV = {"CARGO_TERM_COLOR": "always", "CARGO_TERM_PROGRESS_WHEN": "never"}
_LOOKING_ENV = {"RUSTUP_AUTO_INSTALL": "0"}  # to look at a project downloads no toolchain
_SUFFIX = ".exe" if os.name == "nt" else ""


def activate(core):
    root = core.workspace.root
    manifest = manifest_of(root)
    if manifest is None or any((root / other).is_file() for other in _OTHERS):
        return None
    return CargoPlugin(core, manifest).stop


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


class CargoError(ValueError):
    """What was asked cannot be done; the message says why."""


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


class CargoPlugin(BuildPlugin):
    title = "Cargo"

    def __init__(self, core, manifest: str):
        self.file = manifest
        self._root = core.workspace.root
        self._features: dict[str, bool] = {}  # those the user turned on or off
        self._written: list[Test] = []  # the tests of the sources
        self._met: dict[str, Test] = {}  # those only a run tells of: the documentation's, a macro's
        self._results: dict[str, tuple[TestResult, ...]] = {}  # of a profile's last run
        self._programs: dict[tuple[str, str], pathlib.Path] = {}  # (profile, crate): what runs its tests
        self._built_at: dict[tuple[str, str], pathlib.Path] = {}  # (profile, target): where cargo said it is
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-cargo")
        self._later: threading.Timer | None = None
        self._closed = False
        super().__init__(core, CargoBuild(self._root / manifest, core.runner.read_text))
        self._unwatch = core.workspace.observe(self._files_changed)
        self._look_soon(0)

    def stop(self) -> None:
        self._closed = True
        self._unwatch()
        if self._later is not None:
            self._later.cancel()
        super().stop()
        self._worker.shutdown(cancel_futures=True)

    def _commands(self):
        return {
            "folders": (self.folders, False),
            "model": (self.model, False),
            "tests": (self.tests, False),
            "select": (self.select, True),
            "build": (self.build, True),
            "build_target": (self.build_target, True),
            "test": (self.test, True),
            "test_one": (self.test_one, True),
            "build_test": (self.build_test, True),
            "wipe_rebuild": (self.wipe_rebuild, True),
            "configure": (self.configure, True),
            "cancel": (self.cancel, False),
        }

    # The project, as cargo tells it

    def _files_changed(self, paths: set[str]) -> None:
        if any(path.endswith(".rs") or pathlib.PurePath(path).name == _FILE for path in paths):
            self._look_soon(_SETTLE_SECONDS)

    def _look_soon(self, seconds: float) -> None:
        if self._later is not None:
            self._later.cancel()
        self._later = threading.Timer(seconds, self._look_now)
        self._later.daemon = True
        self._later.start()

    def _look_now(self) -> None:
        if not self._closed and Trust().trusts(self._root):
            try:
                self._worker.submit(self._look)
            except RuntimeError:  # it was closed just now
                pass

    def _look(self) -> None:
        """Asks cargo what the project builds, and reads its tests; the window is told."""
        self._build.project = self._ask_cargo() or self._build.project
        self._written = self._read_tests()
        self._core.post(self._tell)

    def _tell(self) -> None:
        workspace = self._core.workspace
        folder = next((each for each in self._build.folders() if workspace.active_build and each.name == workspace.active_build.name), None)
        if folder is not None and folder != workspace.active_build:
            workspace.set_active_build(folder)  # what is built goes elsewhere than beside the Cargo.toml
        else:
            workspace.tell_model()

    def _ask_cargo(self) -> CargoProject | None:
        lines: list[str] = []
        argv = [self._cargo(), "metadata", "--no-deps", "--format-version=1", *self._manifest()]
        try:
            handle = self._core.runner.run(argv, self._root, lines.append, env=_LOOKING_ENV)
            if handle.wait(_LOOK_SECONDS) == 0:
                return project_of(json.loads(next(line for line in lines if line.startswith("{"))))
            self._say(next((line for line in lines if line.startswith("error")), "cannot read the project"))
        except Exception as error:  # no cargo, or one that did not answer: what was known stays
            _LOGGER.warning("cannot ask cargo about the project", exc_info=True)
            self._say(f"cannot be asked about the project: {error}")
        return None

    def _say(self, problem: str) -> None:
        self._core.post(lambda: self._core.set_status(f"Cargo: {problem}"))

    def _read_tests(self) -> list[Test]:
        project, found = self._build.project, {}
        for crate in project.crates:
            if crate.tested:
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
            targets=tuple(self._target(folder, crate) for crate in project.crates if crate.kind == "lib" or crate.runs),
            tests=tuple(self._with_program(test, folder.name) for test in self._all_tests()),
            results=self._results.get(folder.name, ()),
            options=self._options(folder.name) if Trust().trusts(self._root) else (),
            printed_from=project.root,
        )

    def _target(self, folder: pathlib.Path, crate: Crate) -> Target:
        source = self._id(crate)
        if not crate.runs:
            return Target(crate.shown, "library", crate.package, ())
        program = self._built_at.get((folder.name, crate.shown)) or crate.program(folder, _SUFFIX)
        return Target(crate.shown, "executable", crate.package, (str(program),), source=source, folder=str(self._root))

    def _all_tests(self) -> list[Test]:
        """One written once and run in several cases shows as its cases, once they are known."""
        written = {test.name for test in self._written}
        cases = {name.rpartition("::")[0] for name in self._met}
        return [*(test for test in self._written if test.name not in cases), *(test for name, test in self._met.items() if name not in written)]

    def _with_program(self, test: Test, profile: str) -> Test:
        crate = None if doc_place(test.name) else self._crate_of(test.name)
        program = self._programs.get((profile, self._id(crate))) if crate is not None else None
        if program is None:
            return test
        name = test.name.removeprefix(self._id(crate) + "::")
        said = (("CARGO_MANIFEST_DIR", str(crate.folder)),)
        return dataclasses.replace(
            test, command=(str(program), "--exact", name, "--include-ignored", "--nocapture"), folder=str(crate.folder), environment=said
        )

    def _crate_of(self, name: str) -> Crate | None:
        return next((crate for crate in self._build.project.crates if crate.tested and _is_in(name, self._id(crate))), None)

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
            raise CargoError(f"no feature named {name!r}")
        if not on and features[name][1] != DEFAULT and self._defaults_on() and features[name] in on_by_default(self._build.project):
            raise CargoError(f"{name} is on by default: turn off default, then turn on the others")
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

    def _manifest(self) -> list[str]:
        return [] if self.file == _FILE else ["--manifest-path", self.file]

    def _asked(self, folder: pathlib.Path, *crates: Crate) -> list[str]:
        """The profile, what is built (everything without `crates`) and the features."""
        packages = list(dict.fromkeys(crate.package for crate in crates))
        chosen = [flag for package in packages for flag in ("-p", package)] + [
            flag for flags in dict.fromkeys(crate.flags for crate in crates) for flag in flags  # one --lib is for all of them
        ]
        everything = ["--workspace"] if not crates and len(self._build.project.packages) > 1 else []
        features = [
            flag for package in (packages if len(packages) == 1 else [""])
            for flag in feature_flags(self._build.project, self._chosen_features(), self._defaults_on(), package)
        ]
        return [*profile_flags(folder.name), *everything, *chosen, *features, *self._manifest()]

    def _chosen_features(self) -> list[str]:
        features = feature_names(self._build.project)
        return [name for name, on in self._features.items() if on and name in features and features[name][1] != DEFAULT]

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        crates = [self._crate_named(target) for target in targets]
        return [self._cargo(), "build", *self._asked(folder, *crates), FORMAT]

    def _crate_named(self, target: str) -> Crate:
        found = next((crate for crate in self._build.project.crates if crate.shown == target and (crate.runs or crate.kind == "lib")), None)
        if found is None:
            raise CargoError(f"no target named {target!r}")
        return found

    def _built(self, argv_of, whole: bool) -> RunResult:
        result, _finished = self._run(argv_of, whole)
        return result

    def _run(self, argv_of, whole: bool) -> tuple[RunResult, Finished | None]:
        """One run of cargo; its errors and warnings become facts, and what it made is known."""
        messages, ended = Messages(self._build.project.root, self._root), []

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            ended.append(finished)
            found = messages.problems(finished.exit_code != 0, list(finished.lines))
            self._note_programs(folder.name, messages)
            self._replace_build_facts(found)
            self._record(finished, messages, found, whole)
            severities = [fact.data["severity"] for fact in found]
            return result_of(finished, errors=severities.count("error"), warnings=severities.count("warning"))

        result = self._on_active(argv_of, True, facts, read=messages.read, env=_ENV)
        return result, ended[0] if ended else None

    def _on_active(self, argv_of, cancellable: bool, then=None, **how) -> RunResult:
        if not Trust().trusts(self._root):
            raise CargoError("cargo runs programs the project brings: trust this folder first")
        return super()._on_active(argv_of, cancellable, then, **how)

    def _said(self, argv: list[str]) -> str:
        return " ".join(["cargo", *(word for word in argv[1:] if word != FORMAT)])

    def _note_programs(self, profile: str, messages: Messages) -> None:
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

    def _record(self, finished: Finished, messages: Messages, found: list[Fact], whole: bool) -> None:
        if messages.compiled or found:
            ok = finished.exit_code == 0  # cargo tells again of what it did not compile again: a whole build says it all
            self._core.facts.record(BUILD_SOURCE, found, commit=self._core.commit(), complete=whole and ok, ok=ok, seconds=finished.seconds)

    def wipe_rebuild(self) -> RunResult:
        """Delete what the active profile built (`cargo clean`), then build everything again."""
        wiped = self._on_active(lambda folder: [self._cargo(), "clean", *(profile_flags(folder.name) or ["--profile", "dev"]), *self._manifest()], False)
        return wiped if wiped.exit_code != 0 or wiped.cancelled else self.build()

    # Testing

    def test(self, names: list[str] | None = None) -> RunResult:
        """Run the tests with cargo, or only those of `names` (a test, a module or a file of `cargo.tests`); their results become facts."""
        return self._test(names or [])

    def build_test(self, name: str) -> RunResult:
        """Build the program that runs a test, without running it."""
        if doc_place(name):
            raise CargoError("cargo runs the documentation's examples itself: they are no program")
        crate = self._crate_of(name)
        if crate is None:
            raise CargoError(f"no test named {name!r}")
        return self._run(lambda folder: [self._cargo(), "test", "--no-run", *self._asked(folder, crate), FORMAT], False)[0]

    def _test(self, names: list[str]) -> RunResult:
        chosen = self._known(names)
        docs = [name for name in chosen if doc_place(name)]
        ours = [name for name in chosen if not doc_place(name)]
        runs = [self._every_test()] if not names else [*([self._these(ours)] if ours else []), *([self._docs(docs)] if docs else [])]
        done = []
        for argv_of in runs:
            done.append(self._run(argv_of, False))
            if done[-1][0].cancelled:
                return done[-1][0]
        return self._tested([finished for _result, finished in done if finished is not None], [result for result, _finished in done], not names)

    def _known(self, names: list[str]) -> list[str]:
        """Each test of a module or a file that is named."""
        tests = [test.name for test in self._all_tests()]
        return list(dict.fromkeys(test for name in names for test in ([each for each in tests if _is_in(each, name)] or [name])))

    def _every_test(self):
        return lambda folder: [self._cargo(), "test", "--no-fail-fast", *self._asked(folder), FORMAT]

    def _these(self, names: list[str]):
        by_crate: dict[Crate, list[str]] = {}
        for name in names:
            if (crate := self._crate_of(name)) is None:
                raise CargoError(f"no test named {name!r}")
            by_crate.setdefault(crate, []).append(name.removeprefix(self._id(crate) + "::"))
        said = list(dict.fromkeys(name for of_crate in by_crate.values() for name in of_crate))
        return lambda folder: [
            self._cargo(), "test", "--no-fail-fast", *self._asked(folder, *by_crate), FORMAT, "--", "--exact", "--include-ignored", *said
        ]

    def _docs(self, names: list[str]):
        words = list(dict.fromkeys(map(doc_filter, names)))
        return lambda folder: [self._cargo(), "test", "--doc", "--no-fail-fast", *self._asked(folder), FORMAT, "--", *words]

    def _tested(self, runs: list[Finished], said: list[RunResult], complete: bool) -> RunResult:
        folder = self._core.workspace.active_build
        lines = [line for finished in runs for line in finished.lines]
        results = tuple(results_of(lines, self._crate_run_by, self._printed))
        errors, warnings = (sum(getattr(result, name) for result in said) for name in ("errors", "warnings"))
        seconds, code = sum(result.seconds for result in said), next((result.exit_code for result in said if result.exit_code), 0)
        failed: tuple[str, ...] = ()
        if results and folder is not None:
            self._note_met(results)
            self._results[folder.name] = results
            finished = Finished(code, False, seconds, ())
            failed = self._keep_tests(self._read_model(folder.path), finished, complete and not errors)
        self._core.post(self._tell)
        return RunResult(" && ".join(result.command for result in said), code, False, seconds, errors, warnings, failed)

    def _crate_run_by(self, program: pathlib.Path) -> str:
        whole = pathlib.Path(os.path.normpath(self._root / program))
        return next((crate for (_profile, crate), known in self._programs.items() if known == whole), program.name)

    def _printed(self, file: str) -> str:
        """A file as cargo names it, as it is shown."""
        return shown(resolve(file, self._build.project.root), self._root)

    def _note_met(self, results: tuple[TestResult, ...]) -> None:
        written = {test.name: test for test in self._written}
        for result in results:
            if result.name not in written:
                of = written.get(result.name.rpartition("::")[0])  # the test it is a case of
                path, line = doc_place(result.name) or ((of.path, of.line) if of else ("", 0))
                self._met[result.name] = Test(result.name, (), path, line)


def _is_in(name: str, group: str) -> bool:
    return name == group or name.startswith(f"{group}::")
