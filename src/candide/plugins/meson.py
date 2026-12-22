import dataclasses
import importlib.util
import json
import logging
import os
import pathlib
import shutil
import sys
import time

from candide.core.facts import Fact
from candide.core.files import read_json, save_text
from candide.core.location import Location, Position, Range
from candide.core.workspace import BuildFolder
from candide.plugins import coverage_model, meson_coverage
from candide.plugins.compiler_output import SOURCE as BUILD_SOURCE
from candide.plugins.compiler_output import diagnostics
from candide.plugins.meson_jobs import Finished, Jobs, RunResult
from candide.plugins.meson_model import MesonModel, ReadText, compiled_files, python_paths, read_model
from candide.plugins.ninja_log import Step, made, read_steps
from candide.plugins.meson_wraps import (
    Wrap,
    lost_keys,
    parse_wrap_status,
    read_wraps,
    restore_keys,
)

WRAPS_CHANNEL = "wraps"  # in no panel: a wrap command must not clear the output of a running build
_LOGGER = logging.getLogger(__name__)
TEST_SOURCE = "meson.test"
_FAILED = {"FAIL", "TIMEOUT", "ERROR", "UNEXPECTEDPASS"}
_SAVED = "meson.json"
_MAX_SAVED_BYTES = 100_000
# The machine file template's [binaries]: Meson's name for each tool, the program looked up.
_TOOLS = (("c", "cc"), ("cpp", "c++"), ("ar", "ar"), ("strip", "strip"), ("pkg-config", "pkg-config"))

_PREFERRED_BUILD = "builddir"
_TOP = Range(Position(0, 0), Position(0, 0))


class MesonBuild:
    name = "meson"

    def __init__(self, root: pathlib.Path, read_text: ReadText):
        self.root = pathlib.Path(root)
        self._read_text = read_text

    def folders(self) -> list[BuildFolder]:
        folders = [
            _build_folder(folder, self._read_text)
            for folder in self.root.iterdir()
            if (folder / "meson-info").is_dir()
        ]
        return sorted(folders, key=_first)


def activate(core):
    if not (core.workspace.root / "meson.build").is_file():
        return None
    for key, value in ninja_env().items():
        os.environ.setdefault(key, value)  # the meson we run finds ninja through it
    return MesonPlugin(core).stop


def meson_program() -> list[str]:
    """The meson on PATH (the user's choice), else the one Candide depends on.

    A macOS app started from the Dock does not see the shell's PATH (Homebrew), so the
    bundled one keeps Build working there."""
    found = shutil.which("meson")
    if found:
        return [found]
    if importlib.util.find_spec("mesonbuild") is not None:
        return [sys.executable, "-m", "mesonbuild.mesonmain"]
    return ["meson"]  # the run then says it cannot start


def ninja_env() -> dict[str, str]:
    """NINJA pointing at the bundled ninja when none is on PATH (Meson reads it)."""
    if shutil.which("ninja") or importlib.util.find_spec("ninja") is None:
        return {}
    import ninja

    program = pathlib.Path(ninja.BIN_DIR) / ("ninja.exe" if os.name == "nt" else "ninja")
    return {"NINJA": str(program)} if program.exists() else {}


class MesonPlugin:
    """Meson's build folders, set up, built and tested through the core's runner."""

    def __init__(self, core):
        self._core = core
        self._build = MesonBuild(core.workspace.root, core.runner.read_text)
        self._jobs = Jobs(core.runner, core.output)
        # Wrap name -> section -> key -> value an update dropped, until restored: kept across
        # updates, or updating another wrap would silently forget them.
        self.lost_wrap_keys: dict[str, dict[str, dict[str, str]]] = {}
        core.workspace.build_systems.append(self._build)
        self._activate(self._saved_choice())
        for name, function, mutating in (
            ("meson.tests", self.tests, False),
            ("meson.folders", self.folders, False),
            ("meson.model", self.model, False),
            ("meson.select", self.select, True),
            ("meson.setup", self.setup, True),
            ("meson.machine_template", self.machine_template, True),
            ("meson.build", self.build, True),
            ("meson.build_target", self.build_target, True),
            ("meson.test", self.test, True),
            ("meson.test_one", self.test_one, True),
            ("meson.reconfigure", self.reconfigure, True),
            ("meson.wipe_rebuild", self.wipe_rebuild, True),
            ("meson.configure", self.configure, True),
            ("meson.cancel", self.cancel, False),
            ("meson.wraps", self.wraps, False),
            ("meson.wrap_status", self.wrap_status, False),
            ("meson.wrap_update", self.wrap_update, True),
            ("meson.wrap_restore", self.wrap_restore, True),
            ("meson.wrap_lost", self.wrap_lost, False),
            ("meson.wrap_search", self.wrap_search, False),
            ("meson.wrap_install", self.wrap_install, True),
            ("meson.wrap_redownload", self.wrap_redownload, True),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def stop(self) -> None:
        self._jobs.cancel_all()

    def tests(self) -> list[str]:
        """List the tests of the active Meson build folder."""
        model = self.model()
        return [] if model is None else [test.name for test in model.tests]

    def folders(self) -> list[str]:
        """The project's Meson build folders, the active one first."""
        return [folder.name for folder in self._build.folders()]

    def model(self) -> MesonModel | None:
        """What Meson knows of the active build folder: targets, tests, machine files, results."""
        folder = self._core.workspace.active_build
        return None if folder is None else read_model(folder.path, self._core.runner.read_text)

    def select(self, name: str) -> str:
        """Make build folder `name` the active one; it stays active after a restart."""
        # What _activate chose, not workspace.active_build: the change lands later, on the UI thread.
        if self._activate(name) != name:
            raise ValueError(f"no Meson build folder named {name!r}")
        self._save_choice(name)
        return name

    def setup(
        self,
        name: str,
        buildtype: str = "debug",
        native_files: list[str] | None = None,
        cross_files: list[str] | None = None,
        options: list[str] | None = None,
    ) -> RunResult:
        """Set up a new build folder `name` with these machine files and -D options; it becomes
        the active one."""
        argv = [*meson_program(), "setup", name, f"--buildtype={buildtype}"]
        argv += [f"--native-file={path}" for path in native_files or []]
        argv += [f"--cross-file={path}" for path in cross_files or []]
        argv += [f"-D{option}" for option in options or []]
        finished = self._jobs.run(name, argv, self._core.workspace.root, cancellable=False)
        if finished.exit_code == 0:
            self.select(name)
        return RunResult(" ".join(argv), finished.exit_code, finished.cancelled, finished.seconds)

    def machine_template(self, name: str) -> str:
        """Write a machine file naming the compilers found on PATH (kept if it exists); returns
        its path in the workspace."""
        relative = f".candide/machines/{name}.ini"
        path = self._core.workspace.root / relative
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            found = [(key, shutil.which(program)) for key, program in _TOOLS]
            lines = ["[binaries]"] + [f"{key} = '{where}'" for key, where in found if where]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return relative

    def build(self) -> RunResult:
        """Build the active folder; its errors and warnings become facts."""
        return self._compile([])

    def build_target(self, target: str) -> RunResult:
        """Build one target of the active folder."""
        return self._compile([target])

    def test(self) -> RunResult:
        """Run the active folder's tests; their results become facts. In a folder built with
        b_coverage, the lines they ran too (it needs gcovr)."""
        return self._test([])

    def test_one(self, name: str) -> RunResult:
        """Run one test of the active folder."""
        return self._test([name])

    def cancel(self) -> None:
        """Stop the running builds and test runs (a setup or configure finishes first)."""
        self._jobs.cancel_all()

    def reconfigure(self) -> RunResult:
        """Run Meson again on the active folder (after a meson.build change)."""
        return self._on_active(lambda folder: [*meson_program(), "setup", "--reconfigure", str(folder)], False)

    def wipe_rebuild(self) -> RunResult:
        """Empty the active folder and set it up again with the same options, then build it."""
        wiped = self._on_active(lambda folder: [*meson_program(), "setup", "--wipe", str(folder)], True)
        if wiped.exit_code != 0 or wiped.cancelled:
            return wiped
        return self.build()

    def configure(self, name: str, value: str) -> RunResult:
        """Set option `name` of the active folder to `value` (as `meson configure -D` takes it)."""
        argv = lambda folder: [*meson_program(), "configure", str(folder), f"-D{name}={value}"]
        return self._on_active(argv, False)

    def wraps(self) -> list[Wrap]:
        """The project's wraps (its `subprojects/*.wrap` files)."""
        return read_wraps(self._core.workspace.root)

    def wrap_status(self) -> dict[str, str]:
        """Which wraps are out of date, from `meson wrap status`."""
        finished = self._wrap_command(["wrap", "status"])
        if finished.exit_code != 0:  # else a broken project would read as all up to date
            raise RuntimeError(finished.lines[-1] if finished.lines else "meson wrap status failed")
        return parse_wrap_status("\n".join(finished.lines))

    def wrap_update(self, name: str | None = None) -> dict[str, dict[str, dict[str, str]]]:
        """Update one wrap (or all of them); the keys this update dropped, by wrap (also kept)."""
        root = self._core.workspace.root
        wraps = read_wraps(root)
        if name is not None:
            wraps = [wrap for wrap in wraps if wrap.name == name]
        lost = {}
        for wrap in wraps:
            before = self._core.runner.read_text(wrap.path)
            argv = [*meson_program(), "wrap" if wrap.wrapdb else "subprojects", "update", wrap.name]
            finished = self._wrap_run(argv)
            if finished.exit_code != 0:  # its output shows in no panel: the error must reach the caller
                raise RuntimeError(finished.lines[-1] if finished.lines else f"updating {wrap.name} failed")
            after = self._core.runner.read_text(wrap.path)
            if before is None or after is None:
                continue
            dropped = lost_keys(before, after)
            if dropped:
                lost[wrap.name] = dropped
        self.lost_wrap_keys.update(lost)
        return lost

    def wrap_lost(self) -> dict[str, dict[str, dict[str, str]]]:
        """The keys updates dropped and nobody restored yet, by wrap."""
        return dict(self.lost_wrap_keys)

    def wrap_restore(self, name: str) -> bool:
        """Write the keys an update dropped back into the wrap file; True if any were kept."""
        kept = self.lost_wrap_keys.pop(name, None)
        if not kept:
            return False
        path = self._core.workspace.root / "subprojects" / f"{name}.wrap"
        save_text(path, restore_keys(path.read_text(encoding="utf-8"), kept))
        return True

    def wrap_search(self, query: str) -> list[str]:
        """The WrapDB wraps matching `query`, one name per line."""
        finished = self._wrap_command(["wrap", "search", query])
        if finished.exit_code != 0:  # else unreachable WrapDB would read as no such wrap
            raise RuntimeError(finished.lines[-1] if finished.lines else "meson wrap search failed")
        return [line.strip() for line in finished.lines if line.strip()]

    def wrap_install(self, name: str) -> tuple[bool, str]:
        """Add a WrapDB wrap to the project."""
        return self._wrap_result(["wrap", "install", name])

    def wrap_redownload(self, name: str) -> tuple[bool, str]:
        """Re-download a subproject's copy (purged first: this Meson has no `--redownload`)."""
        purge = self._wrap_run([*meson_program(), "subprojects", "purge", "--confirm", name])
        download = self._wrap_run([*meson_program(), "subprojects", "download", name])
        return download.exit_code == 0, "\n".join(purge.lines) + "\n" + "\n".join(download.lines)

    def _wrap_command(self, parts: list[str]) -> Finished:
        return self._wrap_run([*meson_program(), *parts])

    def _wrap_run(self, argv: list[str]) -> Finished:
        return self._jobs.run("wraps", argv, self._core.workspace.root, cancellable=True, channel=WRAPS_CHANNEL)

    def _wrap_result(self, parts: list[str]) -> tuple[bool, str]:
        finished = self._wrap_command(parts)
        return finished.exit_code == 0, "\n".join(finished.lines)

    def _compile(self, targets: list[str]) -> RunResult:
        before = self._ninja_steps()

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            found = diagnostics(finished.lines, folder, self._core.workspace.root)
            self._replace_build_facts(found)
            self._record_build(folder, finished, found, before, whole=not targets)
            severities = [fact.data["severity"] for fact in found]
            return _result(finished, errors=severities.count("error"), warnings=severities.count("warning"))

        return self._on_active(lambda folder: [*meson_program(), "compile", "-C", str(folder), *targets], True, facts)

    def _test(self, names: list[str]) -> RunResult:
        started, model = time.time(), self.model()
        counts_lines = model is not None and meson_coverage.counts_lines(model)
        if counts_lines:
            meson_coverage.forget_counts(model.folder)

        def facts(folder: pathlib.Path, finished: Finished) -> RunResult:
            results = read_model(folder, self._core.runner.read_text).results
            kept = self._replace_test_facts(results)
            lines, problem = self._lines_run(folder, started) if counts_lines else ([], "")
            if kept:
                history = [*kept, *map(coverage_model.for_history, lines)]
                self._core.facts.record(
                    TEST_SOURCE, history, commit=self._core.commit(), complete=not names,
                    ok=finished.exit_code == 0, seconds=finished.seconds,
                )
            failed = tuple(result.name for result in results if result.result in _FAILED)
            percent = coverage_model.total(lines)
            told = problem if percent is None else f"{percent:.0f} % of the lines run"
            return _result(finished, failed_tests=failed, coverage=told)

        argv = lambda folder: [*meson_program(), "test", "-C", str(folder), "--print-errorlogs", *names]
        return self._on_active(argv, True, facts)

    def _lines_run(self, folder: pathlib.Path, started: float) -> tuple[list[Fact], str]:
        lines, problem = meson_coverage.read_lines(self._core, self._jobs, folder, started)
        if lines:
            by_file = {fact.location.path: [fact] for fact in lines}
            self._core.facts.replace_source(meson_coverage.SOURCE, by_file)
        return lines, problem

    def _on_active(self, argv_of, cancellable: bool, then=None) -> RunResult:
        folder = self._core.workspace.active_build
        if folder is None:
            self._core.set_status("No Meson build folder: set one up first")
            return RunResult("", -1, False, 0.0)
        argv = argv_of(folder.path)
        finished = self._jobs.run(folder.name, argv, self._core.workspace.root, cancellable=cancellable)
        if finished.cancelled or then is None:
            return _result(finished, command=" ".join(argv))
        return dataclasses.replace(then(folder.path, finished), command=" ".join(argv))

    def _replace_build_facts(self, found: list[Fact]) -> None:
        by_path: dict[str, list[Fact]] = {}
        for fact in found:
            by_path.setdefault(fact.location.path, []).append(fact)
        self._core.facts.replace_source(BUILD_SOURCE, by_path)

    def _ninja_steps(self) -> dict[str, Step]:
        folder = self._core.workspace.active_build
        return {} if folder is None else read_steps(self._core.runner.read_text(folder.path / ".ninja_log"))

    def _record_build(
        self, folder: pathlib.Path, finished: Finished, found: list[Fact], before: dict[str, Step], whole: bool
    ) -> None:
        # simplify: ninja only; with another backend no step is seen and only failed builds are kept.
        steps = read_steps(self._core.runner.read_text(folder / ".ninja_log"))
        ran = made(before, steps)
        if not ran and not found:
            return  # nothing to do: not worth a run
        objects = compiled_files(folder, self._core.workspace.root, self._core.runner.read_text)
        ok = finished.exit_code == 0
        # Only a build that compiled every file prints every file's warnings.
        complete = whole and ok and all(output in ran for output in objects if output in steps)
        times = [
            Fact("compile", Location(path, _TOP), BUILD_SOURCE, None, value=ran[output].seconds)
            for output, path in objects.items()
            if output in ran
        ]
        self._core.facts.record(
            BUILD_SOURCE, [*found, *times], commit=self._core.commit(), complete=complete,
            ok=ok, seconds=finished.seconds,
        )

    def _replace_test_facts(self, results) -> list[Fact]:
        # simplify: Meson does not say where a test is defined; all point at the top meson.build.
        # Point at the test() call when the introspection gives its line.
        facts = [
            Fact("test", Location("meson.build", _TOP), TEST_SOURCE, None, result.result, result.duration,
                 data={"name": result.name, "duration": result.duration})
            for result in results
        ]
        self._core.facts.replace_source(TEST_SOURCE, {"meson.build": facts})
        return facts

    def _activate(self, preferred: str | None) -> str | None:
        """Make `preferred` (else the first folder) active; returns the chosen folder's name."""
        folders = self._build.folders()
        chosen = next((folder for folder in folders if folder.name == preferred), None)
        chosen = chosen or (folders[0] if folders else None)
        if chosen is None:
            return None
        self._core.post(lambda: self._core.workspace.set_active_build(chosen))
        return chosen.name

    def _saved_choice(self) -> str | None:
        if self._core.persist_dir is None:
            return None
        saved = read_json(self._core.persist_dir / _SAVED, _MAX_SAVED_BYTES, allow_symlink=False)
        try:
            return saved["active"]
        except (KeyError, TypeError):
            return None

    def _save_choice(self, name: str) -> None:
        if self._core.persist_dir is None:
            return
        try:
            (self._core.persist_dir / _SAVED).write_text(json.dumps({"active": name}), encoding="utf-8")
        except OSError:
            _LOGGER.exception("cannot save the active build folder")


def _result(finished: Finished, command: str = "", **counts) -> RunResult:
    return RunResult(command, finished.exit_code, finished.cancelled, finished.seconds, **counts)


def _first(folder: BuildFolder) -> tuple[bool, str]:
    return folder.name != _PREFERRED_BUILD, folder.name


def _build_folder(folder: pathlib.Path, read_text: ReadText) -> BuildFolder:
    compile_commands = folder / "compile_commands.json"
    return BuildFolder(
        path=folder,
        name=folder.name,
        compile_commands=compile_commands if compile_commands.is_file() else None,
        python_paths=python_paths(read_model(folder, read_text)),
    )
