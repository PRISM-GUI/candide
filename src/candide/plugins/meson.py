import importlib.util
import os
import pathlib
import re
import shutil
import sys
from collections.abc import Sequence

from candide.core import memory_checks
from candide.core.files import save_text
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins import gcov_coverage
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.build_model import BuildModel, ReadText, json_list, json_of, python_paths
from candide.plugins.set_up_plugin import SetUpPlugin
from candide.plugins.setup_choices import OPTIONS_GIVEN, SetupChoices, machine_files, meson_options, options_given
from candide.plugins.meson_model import files_of_tests, read_model
from candide.plugins.meson_wraps import (
    Wrap,
    lost_keys,
    parse_wrap_status,
    read_wraps,
    restore_keys,
)
from candide.plugins.stale_build import changed_since
from candide.plugins.target_links import uses_in_ninja
from candide.plugins.test_reports import with_reports

WRAPS_CHANNEL = "wraps"  # in no panel: a wrap command must not clear the output of a running build
# The machine file template's [binaries]: Meson's name for each tool, the program looked up.
_TOOLS = (("c", "cc"), ("cpp", "c++"), ("ar", "ar"), ("strip", "strip"), ("pkg-config", "pkg-config"))

_PREFERRED_BUILD = "builddir"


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
        return [sys.executable, "-P", "-m", "mesonbuild.mesonmain"]
    return ["meson"]  # the run then says it cannot start


def ninja_env() -> dict[str, str]:
    """NINJA pointing at the bundled ninja when none is on PATH (Meson reads it)."""
    if shutil.which("ninja") or importlib.util.find_spec("ninja") is None:
        return {}
    import ninja

    program = pathlib.Path(ninja.BIN_DIR) / ("ninja.exe" if os.name == "nt" else "ninja")
    return {"NINJA": str(program)} if program.exists() else {}


_OF_ANOTHER_MESON = re.compile(r"ERROR: (Build directory has been generated with Meson version |Build data file .* references functions or classes that don't exist)")


class MesonPlugin(SetUpPlugin):
    """Meson's build folders, set up, built and tested through the core's runner."""

    title = "Meson"
    file = "meson.build"

    def __init__(self, core):
        # Wrap name -> section -> key -> value an update dropped, until restored: kept across
        # updates, or updating another wrap would silently forget them.
        self.lost_wrap_keys: dict[str, dict[str, dict[str, str]]] = {}
        super().__init__(core, MesonBuild(core.workspace.root, core.runner.read_text))
        self._register({
            "machine_template": (self.machine_template, True),
            "wraps": (self.wraps, False),
            "wrap_status": (self.wrap_status, False),
            "wrap_update": (self.wrap_update, True),
            "wrap_restore": (self.wrap_restore, True),
            "wrap_lost": (self.wrap_lost, False),
            "wrap_search": (self.wrap_search, False),
            "wrap_install": (self.wrap_install, True),
            "wrap_redownload": (self.wrap_redownload, True),
        })

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        return with_reports(read_model(folder, self._core.runner.read_text), self._core.workspace.root)

    def _uses(self, model: BuildModel) -> dict[str, set[str]]:
        text = self._core.runner.read_text(model.folder / "build.ninja")
        if text is None:
            raise ValueError("only a folder that ninja builds says which target uses which")
        return uses_in_ninja(text, model.targets, model.folder)

    def _changed_files(self, folder: pathlib.Path) -> list[str]:
        files = json_list(self._core.runner.read_text, folder / "meson-info" / "intro-buildsystem_files.json")
        # Not meson-info.json, which a failed run writes too; ninja compares with this one as well.
        root = self._core.workspace.root
        wraps = [str(wrap.path) for wrap in read_wraps(root)]  # ninja does not look at these: the build goes on with the old library
        return changed_since(root, [*map(str, files), *wraps], folder / "build.ninja")

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        return [*meson_program(), "compile", "-C", str(folder), *self._jobs_asked(), *targets]

    def _on_active(self, argv_of, *how, **more) -> RunResult:
        """A run may configure the folder again, and the commands of the files change with it."""
        before = self._commands_made()
        result = super()._on_active(argv_of, *how, **more)
        if self._commands_made() != before:
            self._core.post(self._core.workspace.tell_model)
        return result

    def _mended(self, folder: BuildFolder, lines: Sequence[str]) -> bool:
        """A folder that another version of Meson made is configured again, as Meson says to: it keeps its options."""
        if not any(map(_OF_ANOTHER_MESON.match, lines)):
            return False
        argv = [*meson_program(), "setup", "--reconfigure", str(folder.path)]
        return self._jobs.run(folder.name, argv, self._core.workspace.root, cancellable=False).exit_code == 0

    def _commands_made(self) -> int:
        folder = self._core.workspace.active_build
        try:
            return 0 if folder is None else os.stat(folder.path / "compile_commands.json").st_mtime_ns
        except OSError:
            return 0

    def _jobs_asked(self) -> list[str]:
        return ["-j", str(most)] if (most := self._most_at_once) else []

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

    def test(self, names: list[str] | None = None, repeat: int = 1, time_limit: bool = True) -> RunResult:
        """Run the active folder's tests, or only those of `names`; their results become facts.
        In a folder built with b_coverage, the lines they ran too. `repeat`: up to that many times, one after another,
        until one fails: for a test that fails now and then. Without `time_limit`, a slow one is not stopped."""
        # One at a time: a test beside itself fails for a file or a port that both use.
        again = ["--repeat", str(repeat), "--maxfail", "1", "--num-processes", "1"] if repeat > 1 else []
        return self._test(names or [], [*again, *([] if time_limit else ["--timeout-multiplier", "0"])])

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

    def configure_all(self, values: dict[str, str]) -> RunResult:
        """Set several options of the active folder at once: {name: value}, as `meson configure -D` takes them."""
        asked = [f"-D{name}={value}" for name, value in values.items()]
        return self._on_active(lambda folder: [*meson_program(), "configure", str(folder), *asked], False)

    def _clean_argv(self, folder: pathlib.Path) -> list[str]:
        return [*meson_program(), "compile", "-C", str(folder), "--clean"]

    def _install_argv(self, folder: pathlib.Path, part: str) -> list[str]:
        return [*meson_program(), "install", "-C", str(folder), "--no-rebuild", *(["--tags", part] if part else [])]

    def _parts_installed(self, folder: pathlib.Path) -> set[str]:
        """Its tags; what has none is installed only with the whole."""
        kinds = json_of(self._core.runner.read_text, folder / "meson-info" / "intro-install_plan.json")
        files = (file for kind in (kinds or {}).values() for file in kind.values())
        return {file["tag"] for file in files if file.get("tag")}

    def _package_argv(self, folder: pathlib.Path) -> list[str]:
        return [*meson_program(), "dist", "-C", str(folder), "--no-tests"]

    def _checking_options(self, kind: str) -> list[str]:
        folder = self._core.workspace.active_build
        kept = options_given(self._core.runner.read_text(folder.path / OPTIONS_GIVEN) or "") if folder else {}
        ours = memory_checks.meson_options(kind)
        replaced = {"buildtype", "debug", *(option.partition("=")[0] for option in ours)}
        return [*(f"{name}={value}" for name, value in kept.items() if name not in replaced), *ours]

    def setup_choices(self) -> SetupChoices:
        """The project's options with their defaults, and its machine files. No option in a folder that is not trusted: Meson has to be
        started there to tell them, and the panel asks by itself."""
        native, cross = machine_files(self._core.workspace.files(), self._own_text)
        if not Trust().trusts(self._core.workspace.root):
            return SetupChoices((), native, cross)
        argv = [*meson_program(), "introspect", "--buildoptions", "meson.build"]
        said = self._jobs.run("choices", argv, self._core.workspace.root, cancellable=False, channel=WRAPS_CHANNEL)
        options = meson_options(next((line for line in said.lines if line.startswith("[")), ""), self._own_text("meson.build") or "")
        return SetupChoices(options, native, cross)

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

    def _test(self, names: list[str], how: list[str] | None = None) -> RunResult:
        built = []
        if self._jobs_asked():  # `meson test` builds what it runs, with as many jobs as ninja likes
            compiled = self._built(lambda folder: [*self._build_argv(folder, []), *self._only_for(folder, names)], whole=not names)
            if compiled.cancelled or compiled.exit_code != 0:
                return compiled
            built = ["--no-rebuild"]
        how = how or []
        argv = [*built, "--print-errorlogs", *how, *names]
        return self._run_tests(names, lambda folder: [*meson_program(), "test", "-C", str(folder), *argv], "--repeat" in how)

    def _only_for(self, folder: pathlib.Path, names: list[str]) -> list[str]:
        """So that a build makes what the tests `names` run, and no more."""
        files = files_of_tests(folder, names, self._core.runner.read_text) if names else []
        return [f"--ninja-args={files}"] if files else []

    def _counts_lines(self, model: BuildModel) -> bool:
        return any(option.name == "b_coverage" and option.value is True for option in model.options)

    def _compiler(self, folder: pathlib.Path) -> tuple[str, str]:
        return gcov_coverage.meson_compiler(self._core.runner.read_text(folder / "meson-info" / "intro-compilers.json"))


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
