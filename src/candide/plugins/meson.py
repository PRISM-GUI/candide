import importlib.util
import os
import pathlib
import re
import shlex
import shutil
import sys
from collections.abc import Callable, Sequence

from candide.core import memory_checks
from candide.core.build_sources import PROJECT_FILES, TOP, chosen, made_from, named_in, source_of, sources_of
from candide.core.by_files import ByFiles
from candide.core.files import save_text
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.plugins import gcov_coverage
from candide.plugins.meson_jobs import Finished, RunResult
from candide.plugins.build_plugin import result_of
from candide.plugins.build_model import BuildModel, ReadText, folder_of, json_list, json_of
from candide.plugins.set_up_plugin import SetUpPlugin
from candide.plugins.configure_messages import with_the_error, with_the_log
from candide.plugins.setup_choices import OPTIONS_GIVEN, SetupChoices, cross_to_begin_with, machine_files, meson_options, options_given
from candide.plugins.meson_model import files_of_tests, python_of, read_model
from candide.plugins.meson_wraps import (
    Wrap,
    copies_and_diffs,
    lost_keys,
    parse_wrap_status,
    read_wraps,
    restore_keys,
    with_the_patch_files,
)
from candide.plugins.stale_build import changed_since
from candide.plugins.target_links import uses_in_ninja
from candide.plugins.test_reports import with_reports

# Meson reads the name as a pattern of names: one wrap only, never `*`.
_WRAP_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")
_COPIED = "The files of packagefiles were copied. Its patches were not applied again: they are there since the download."
_DIFF = re.compile(r"\bdiff", re.IGNORECASE)  # what Meson says when a diff of a wrap does not apply
WRAPS_CHANNEL = "wraps"  # in no panel: a wrap command must not clear the output of a running build
# The machine file template's [binaries]: Meson's name for each tool, the program looked up.
_TOOLS = (("c", "cc"), ("cpp", "c++"), ("ar", "ar"), ("strip", "strip"), ("pkg-config", "pkg-config"))

_PREFERRED_BUILD = "builddir"


class MesonBuild:
    name = "meson"

    def __init__(self, root: pathlib.Path, read_text: ReadText, sources: Callable[[], Sequence[str]] = lambda: (TOP,)):
        """`sources`: the folders of the project that can be set up."""
        self.root, self.sources = pathlib.Path(root), sources
        self._read_text = read_text

    def folders(self) -> list[BuildFolder]:
        folders = [
            folder_of(folder, self.root, read_model(folder, self._read_text))
            for above in dict.fromkeys((TOP, *self.sources()))
            for folder in (self.root / above).iterdir()
            if (folder / "meson-info" / "intro-targets.json").is_file()  # not there when its first set-up failed: Meson refuses to build it
        ]
        return sorted(folders, key=_first)

    def made_from(self, path: pathlib.Path) -> str | None:
        said = json_of(self._read_text, path / "meson-info" / "meson-info.json")
        directories = said.get("directories") if isinstance(said, dict) else None
        return made_from(self.root, self.sources(), str(directories.get("source") or "")) if isinstance(directories, dict) else None


def _start(core, _wanted):
    for key, value in ninja_env().items():
        os.environ.setdefault(key, value)  # the meson we run finds ninja through it
    return MesonPlugin(core).stop


def _is_project(core) -> bool | None:
    return bool(sources_of(core.workspace.root, core.workspace.files(), "meson.build")) or None


activate = ByFiles(_is_project, _start, PROJECT_FILES)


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
        # The folder the active build is made from -> wrap name -> section -> key -> value an update
        # dropped, until restored: kept across updates, or updating another wrap would silently forget them.
        self.lost_wrap_keys: dict[pathlib.Path, dict[str, dict[str, dict[str, str]]]] = {}
        super().__init__(core, MesonBuild(core.workspace.root, core.runner.read_text, self.sources))
        self._register({
            "machine_template": (self.machine_template, True),
            "python": (self.python, False),
            "wraps": (self.wraps, False),
            "wrap_status": (self.wrap_status, False),
            "wrap_update": (self.wrap_update, True),
            "wrap_restore": (self.wrap_restore, True),
            "wrap_lost": (self.wrap_lost, False),
            "wrap_search": (self.wrap_search, False),
            "wrap_install": (self.wrap_install, True),
            "wrap_redownload": (self.wrap_redownload, True),
            "wrap_copy_patch_files": (self.wrap_copy_patch_files, True),
        })

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        return with_reports(read_model(folder, self._core.runner.read_text), self._core.workspace.root)

    def python(self) -> str:
        """The Python the active folder was set up with, "" when the project looks for none by its name."""
        folder = self._core.workspace.active_build
        return "" if folder is None else python_of(folder.path, self._core.runner.read_text)

    def _uses(self, model: BuildModel) -> dict[str, set[str]]:
        text = self._core.runner.read_text(model.folder / "build.ninja")
        if text is None:
            raise ValueError("only a folder that ninja builds says which target uses which")
        return uses_in_ninja(text, model.targets, model.folder)

    def _changed_files(self, folder: pathlib.Path) -> list[str]:
        files = json_list(self._core.runner.read_text, folder / "meson-info" / "intro-buildsystem_files.json")
        # Not meson-info.json, which a failed run writes too; ninja compares with this one as well.
        root = self._core.workspace.root
        wraps = [str(wrap.path) for wrap in read_wraps(root / (self._build.made_from(folder) or TOP))]  # ninja does not look at these: the build goes on with the old library
        return changed_since(root, [*map(str, files), *wraps], folder / "build.ninja")

    def _build_argv(self, folder: pathlib.Path, targets: list[str]) -> list[str]:
        return [*meson_program(), "compile", "-C", str(folder), *self._jobs_asked(), *targets]

    def _on_active(self, argv_of, cancellable: bool, then=None, cwd: pathlib.Path | None = None, **how) -> RunResult:
        """A run may configure the folder again, and the commands of the files change with it."""
        folder, before = self._core.workspace.active_build, self._commands_made()
        result = super()._on_active(argv_of, cancellable, then, cwd, **({} if folder is None else {"read": self._reader(folder.path)}), **how)
        if self._commands_made() != before:
            self._core.post(self._core.workspace.tell_model)
        return result

    def _mended(self, folder: BuildFolder, lines: Sequence[str]) -> bool:
        """A folder that another version of Meson made is configured again, as Meson says to: it keeps its options."""
        if not any(map(_OF_ANOTHER_MESON.match, lines)):
            return False
        argv = self._set_up_again("--reconfigure", folder.path)
        return self._jobs.run(folder.name, argv, self._core.workspace.root, cancellable=False).exit_code == 0

    def _reader(self, folder: pathlib.Path, source: str | None = None) -> Callable[[str], list[str]]:
        """`source`: what `folder` is made from, when it does not say it yet."""
        log = lambda: self._core.runner.read_text(folder / "meson-logs" / "meson-log.txt") or ""
        info = lambda: json_of(self._core.runner.read_text, folder / "meson-info" / "meson-info.json")
        wraps = lambda: self._core.workspace.root / (source or self._build.made_from(folder) or TOP)
        return lambda line: [
            hinted for each in with_the_log(line, log) for shown in with_the_error(each, info) for hinted in with_the_patch_files(shown, wraps)
        ]

    def _set_up_again(self, how: str, folder: pathlib.Path) -> list[str]:
        """Meson looks for the project where it runs, not where the folder says it is."""
        source = self._build.made_from(folder) or TOP
        return [*meson_program(), "setup", how, str(folder), *([] if source == TOP else [source])]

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
        source: str = "",
    ) -> RunResult:
        """Set up a new build folder `name` with these machine files and -D options; it becomes
        the active one. `source`: which of setup_choices' sources, when there are several."""
        source = chosen(self.sources(), source)
        argv = [*meson_program(), "setup", name, *([] if source == TOP else [source]), f"--buildtype={buildtype}"]
        argv += [f"--native-file={path}" for path in native_files or []]
        argv += [f"--cross-file={path}" for path in cross_files or []]
        argv += [f"-D{option}" for option in options or []]
        finished = self._jobs.run(name, argv, self._core.workspace.root, cancellable=False, read=self._reader(self._core.workspace.root / name, source))
        self._say_configured(self._core.workspace.root / name, finished, source)
        if finished.exit_code == 0:
            self.select(name)
        return result_of(finished, command=" ".join(argv))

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
        return self._on_active(lambda folder: self._set_up_again("--reconfigure", folder), False)

    def wipe_rebuild(self) -> RunResult:
        """Empty the active folder and set it up again with the same options, then build it."""
        wiped = self._on_active(lambda folder: self._set_up_again("--wipe", folder), True)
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

    def setup_choices(self, source: str = "") -> SetupChoices:
        """`source`: one of the folders that can be set up, its sources. The project's options with their defaults, and its machine files. No option in a folder that is not trusted: Meson has to be
        started there to tell them, and the panel asks by itself."""
        sources = self.sources()
        if not sources:
            return SetupChoices()
        source = chosen(sources, source or sources[0])
        native, cross = machine_files(self._core.workspace.files(), self._own_text)
        file = named_in(source, "meson.build")
        first = cross_to_begin_with(self._own_text(file) or "", cross)
        if not Trust().trusts(self._core.workspace.root):
            return SetupChoices((), native, cross, sources=sources, cross=first)
        argv = [*meson_program(), "introspect", "--buildoptions", file]
        said = self._jobs.run("choices", argv, self._core.workspace.root, cancellable=False, channel=WRAPS_CHANNEL)
        options = meson_options(next((line for line in said.lines if line.startswith("[")), ""), self._own_text(file) or "")
        return SetupChoices(options, native, cross, sources=sources, cross=first)

    def wraps(self) -> list[Wrap]:
        """The project's wraps (its `subprojects/*.wrap` files)."""
        return read_wraps(self._with_wraps())

    def _with_wraps(self) -> pathlib.Path:
        """What the active folder is made from; without one, the first that can be set up."""
        source = source_of(self._core.workspace, self._core.workspace.active_build)
        return self._core.workspace.root / (source or next(iter(self.sources()), TOP))

    def wrap_status(self) -> dict[str, str]:
        """Which wraps are out of date, from `meson wrap status`."""
        finished = self._wrap_command(["wrap", "status"])
        if finished.exit_code != 0:  # else a broken project would read as all up to date
            raise RuntimeError(finished.lines[-1] if finished.lines else "meson wrap status failed")
        return parse_wrap_status("\n".join(finished.lines))

    def wrap_update(self, name: str | None = None) -> dict[str, dict[str, dict[str, str]]]:
        """Update one wrap (or all of them); the keys this update dropped, by wrap (also kept)."""
        wraps = self.wraps()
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
                self._lost_for()[wrap.name] = dropped  # kept now: a wrap that fails next must not lose them
        return lost

    def _lost_for(self) -> dict[str, dict[str, dict[str, str]]]:
        """The keys the updates dropped in the folder the active build is made from, by wrap."""
        return self.lost_wrap_keys.setdefault(self._with_wraps(), {})

    def wrap_lost(self) -> dict[str, dict[str, dict[str, str]]]:
        """The keys updates dropped and nobody restored yet, by wrap."""
        return dict(self._lost_for())

    def wrap_restore(self, name: str) -> bool:
        """Write the keys an update dropped back into the wrap file; True if any were kept."""
        lost = self._lost_for()
        kept = lost.get(name)
        if not kept:
            return False
        path = self._with_wraps() / "subprojects" / f"{name}.wrap"
        save_text(path, restore_keys(path.read_text(encoding="utf-8"), kept))
        lost.pop(name)  # only once written: a failure leaves what a retry needs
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
        if purge.cancelled or purge.exit_code != 0:  # else a download that worked would hide it
            return False, "\n".join(purge.lines)
        download = self._wrap_run([*meson_program(), "subprojects", "download", name])
        return download.exit_code == 0, "\n".join(purge.lines) + "\n" + "\n".join(download.lines)

    def wrap_copy_patch_files(self, name: str) -> tuple[bool, str]:
        """Copy a subproject's files of `subprojects/packagefiles/<patch_directory>` into its downloaded folder again,
        over those there: `meson subprojects packagefiles --apply`. Nothing else of the folder changes. A wrap that also
        has `diff_files` fails there, once its files are copied: they were there already, and so were its patches."""
        wrap = next((each for each in self.wraps() if each.name == name), None) if _WRAP_NAME.fullmatch(name) else None
        if wrap is None:
            return False, f"{name}: no such wrap in this project"
        ok, said = self._wrap_result(["subprojects", "packagefiles", "--apply", "--", name])
        if ok or not copies_and_diffs(wrap) or not _DIFF.search(said):
            return ok, said
        return True, f"{_COPIED}\n{said}"

    def _wrap_command(self, parts: list[str]) -> Finished:
        return self._wrap_run([*meson_program(), *parts])

    def _wrap_run(self, argv: list[str]) -> Finished:
        return self._jobs.run("wraps", argv, self._with_wraps(), cancellable=True, channel=WRAPS_CHANNEL)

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
        return [f"--ninja-args={shlex.join(files)}"] if files else []

    def _counts_lines(self, model: BuildModel) -> bool:
        return any(option.name == "b_coverage" and option.value is True for option in model.options)

    def _compiler(self, folder: pathlib.Path) -> tuple[str, str]:
        return gcov_coverage.meson_compiler(self._core.runner.read_text(folder / "meson-info" / "intro-compilers.json"))


def _first(folder: BuildFolder) -> tuple[bool, str]:
    return folder.name != _PREFERRED_BUILD, folder.name
