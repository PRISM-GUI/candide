"""Where a program's time goes: a Python file through candide/sampler.py, an executable target through Linux's perf.
The last profile stays, for the Profile tab and for agents."""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import re
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import replace

from candide.core import hot_lines, perf, processes, profiles, program_map, setup, thread_times, trace_events
from candide.core.ansi import OWN_COLOURS
from candide.core.build_system import COMPILED, build_system
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.files import folder_in, read_regular
from candide.core.profile_processes import FOLDER, with_processes
from candide.core.profiles import Profile
from candide.core.programs import find
from candide.core.python_env import names_its_needs
from candide.core.run_as_module import as_module
from candide.core.run_options import of_target
from candide.core.script_env import script_python
from candide.core.trust import Trust
from candide.core.workspace import is_library, is_vendored, project_python
from candide.plugins.assembly import NoAssembly
from candide.plugins.meson_jobs import Finished
from candide.plugins.program_sizes import read_sizes
from candide.plugins.pytest_tests import refuse_option, reporter_env
from candide.plugins.run import Program, RunPlugin, exit_line, kind_of, python_env

SAMPLER = pathlib.Path(__file__).parent.parent / "sampler.py"
NOTHING = "Nothing was profiled yet: run.profile_file and run.profile_target do it"
_JOINED_SECONDS = 10
_KEPT = 10  # profiles in the project's folder; the older ones go
_CLOCK = "the time that went by: waiting counts"
_WORK = "time at work: waiting does not count"
_MOST_TITLE = 60
_LONGEST_COUNTS = 100_000
_MOST_WITH_TEXT, _LONGEST_FILE, _LONGEST_TEXT = 500, 4_000_000, 120
_LOGGER = logging.getLogger(__name__)

Observer = Callable[[Profile, bool], None]


class ProfileError(ValueError):
    """There is no profile to show; the message says why."""


class Profiler:
    def __init__(self, core: Core, run: RunPlugin):
        self._core, self._run = core, run
        self._root = core.workspace.root
        self._observers: list[Observer] = []
        self.latest: Profile | None = None
        self._totals: dict[tuple[str, str], float] = {}  # by title and unit
        for name, function, mutating in (
            ("run.profile_file", self.file, True),
            ("run.profile_target", self.target, True),
            ("run.profile_test", self.test, True),
            ("run.profile_build_test", self.build_test, True),
            ("run.profile_compiling", self.compiling, True),
            ("run.sizes", self.sizes, True),
            ("run.open_profile", self.open, False),
            ("run.hottest", self.hottest, False),
        ):
            core.commands.command(name, mutating=mutating)(function)
        core.commands.command("run.profile_running", always_asks=True)(self.running)
        core.tool_checks.append(self._tool_checks)

    def observe(self, callback: Observer) -> Callable[[], None]:
        """`callback(profile, asked)`: a new one, on any thread; `asked` when it is to be shown whatever is in front."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback)

    # The commands

    def file(self, path: str) -> str:
        """Run a Python file as run.file does and note where its time goes; run.hottest then says it, and the user's
        Profile tab shows it."""
        language = self._core.languages.for_path(path)
        if language is None or language.name != "python":
            return f"No way to profile {kind_of(path, language)} files"
        python = self._python_of(path)
        if python is None:
            return f"{path} names the packages it needs: run it once, for uv to install them, then profile it"
        return self._run.repeatable(lambda: self._sample(language.run, python, path))

    def test(self, id: str) -> str:
        """Run pytest tests, given as tests.run takes them (`file::test`, a file...), and note where their time goes;
        run.hottest then says it, and the user's Profile tab shows it. What pytest itself does is one box."""
        refuse_option(id)
        python = project_python(self._root)
        return self._run.repeatable(lambda: self._sample_test(python, id))

    def target(self, target: str) -> str:
        """Build an executable target of the active build folder, run it there and note where its time goes, with
        Linux's perf; run.hottest then says it, and the user's Profile tab shows it."""
        if (missing := self._no_perf()) is not None:
            return missing
        built = self._run.built(target)
        if isinstance(built, str):
            return built
        started = Program([str(built.executable)], built.folder, {})
        return self._run.repeatable(lambda: self._record(target, self._run.as_wanted(of_target(target), started), of_target(target)))

    def build_test(self, name: str) -> str:
        """Build what a test of Meson, CMake or Cargo runs, run it as they do and note where its time goes, with Linux's perf;
        run.hottest then says it, and the user's Profile tab shows it."""
        if (missing := self._no_perf()) is not None:
            return missing
        found = self._run.built_test(name)
        if isinstance(found, str):
            return found
        model, test = found
        started = Program(list(test.command), model.folder / test.folder, dict(test.environment))
        return self._run.repeatable(lambda: self._record(name, started))

    def running(self, pid: int) -> str:
        """Note for ten seconds where the time of a program that runs already goes, by the number of its process
        (monitor.programs has them): with Linux's perf, or from inside for one in Python 3.14 or later. It goes on. run.hottest then
        says it, and the user's Profile tab shows it. An agent can only look into what was started from here."""
        return self._run.repeatable(lambda: self._look_into(pid), again=lambda: self._look_again(pid))

    def compiling(self, path: str) -> str:
        """Compile a C or C++ file with clang, as the project does, and note where the compiler's time goes: the headers
        it reads, the templates it makes. run.hottest then says it, and the user's Profile tab shows it."""
        assembler = self._core.assembler
        if assembler is None:
            return "No way to compile C++ here"
        try:
            made, command = assembler.times(path, self._run.aside)
            recording = trace_events.read(made).renamed(assembler.demangled)
        except (NoAssembly, ValueError, OSError) as error:
            return f"unavailable: {error}"
        profile = _recorded(recording, f"Compiling {path}", command)
        if not profile.stacks:
            return "It was too short to profile"
        self._show(profile, asked=False)
        return f"Compiled in {profiles.amount(profile.total, 's')}, {len(profile.rows)} steps, headers and templates"

    def sizes(self, target: str) -> str:
        """Build an executable target of the active build folder and note what fills it, in bytes: its code, constants and variables, by file
        and by name; run.hottest then says it, and the user's Profile tab shows it. For a microcontroller, what fills the flash and the RAM."""
        if not Trust().trusts(self._root):
            return "The tools of the project's compiler read the program: trust this folder first"
        built = self._run.built(target)
        if isinstance(built, str):
            return built
        try:
            profile = read_sizes(self._core, target, built.executable)
        except (program_map.NoMap, RuntimeError) as error:
            return f"unavailable: {error}"
        self.show(profile)
        return f"{profiles.amount(profile.total, profile.unit)}, {len(profile.rows)} names"

    def show(self, profile: Profile) -> None:
        self._show(profile, asked=False)

    def for_cell(self) -> pathlib.Path:
        """Where a notebook's kernel is to write the profile of a cell."""
        return self._new_file()

    def cell(self, out: pathlib.Path, title: str, notebook: str) -> str:
        """Shows what the kernel left in `out`, and those the cell started in a folder beside it; says how it went."""
        folder = out.with_name(f"{out.name}.processes")
        text, said = with_processes(_text_of(out), folder)
        shutil.rmtree(folder, ignore_errors=True)
        out.write_text(text, encoding="utf-8")
        note = "; ".join(filter(None, [_CLOCK, said]))
        profile = replace(profiles.read(text, title, unit="s", per_unit=1e6, threads=True, note=note), notebook=notebook)
        if not profile.stacks:
            out.unlink(missing_ok=True)
            return "The cell was too short to profile"
        self._show(profile, asked=True)
        return f"Profiled: {profiles.amount(profile.total, 's')}, {len(profile.rows)} functions"

    def open(self, path: str) -> str:
        """Show a profile that is a file of the project in the user's Profile tab; run.hottest then reads it. Folded text
        (`main;load;read 12` a line: py-spy's `--format raw`, the stackcollapse scripts), or a recording in Chrome's trace
        format (PRISM's prism-trace, clang's -ftime-trace, viztracer)."""
        whole = (self._root / path).resolve()
        if not whole.is_relative_to(self._root):
            raise ProfileError(f"{path} is not in the project")
        data = read_regular(whole, profiles.MOST_BYTES, allow_symlink=False)
        try:
            profile = _recorded(trace_events.read(data), path, _CLOCK) if whole.suffix.lower() == ".json" else profiles.read(data.decode("utf-8", "replace"), path)
        except ValueError as error:
            raise ProfileError(f"{path} is no profile: {error}") from None
        if not profile.stacks:
            raise ProfileError(f"{path} has no line such as `main;load;read 12`")
        self._show(profile, asked=True)
        return f"{len(profile.rows)} functions"

    def hottest(self, limit: int = 20) -> str:
        """The functions the last profile gives the most time to, or bytes, each with its file and line when they are known."""
        if self.latest is None:
            return NOTHING
        if self.latest.outside and CALLER.get() is not None:
            return "The last profile is of a program that was not started from here: only the user sees it, and can send it to you"
        return profiles.hottest(self.latest, self._root, limit)

    # Python

    def _python_of(self, path: str) -> pathlib.Path | None:
        """The Python that runs it; None for a script whose packages uv did not install yet."""
        if names_its_needs(self._root / path):
            return script_python(self._root / path, self._root)
        return project_python(self._root)

    def _sample(self, command: list[str], python: pathlib.Path, path: str) -> str:
        out = self._new_file()
        module = as_module(self._root, path)
        env = python_env(self._core, path if module is None else "")
        sampled = [str(SAMPLER), str(out), *([path] if module is None else ["-m", module.name])]
        argv = [each for part in command for each in (sampled if part == "{path}" else [part.format(python=python)])]
        return self._run_sampled(out, path, self._run.as_wanted(path, Program(argv, self._root, env if module is None else module.importable(env))), name=path)

    def _sample_test(self, python: pathlib.Path, id: str) -> str:
        out = self._new_file()
        argv = [str(python), str(SAMPLER), str(out), "-m", "pytest", "-p", "candide_pytest", "--rootdir=.", id]
        env = {**OWN_COLOURS, **python_env(self._core), **reporter_env(self._core), "CANDIDE_PYTEST_ONE_PROCESS": "1"}
        return self._run_sampled(out, id, Program(argv, self._root, env), shown=without_pytest)

    def _run_sampled(self, out: pathlib.Path, title: str, program: Program, shown: Callable[[str], str] = str, name: str = "") -> str:
        """`name`: whose options say whether it is answered in the Terminal panel."""
        with tempfile.TemporaryDirectory(prefix="candide-profile-", ignore_cleanup_errors=True) as folder:
            finished = self._run.answered(name, replace(program, env={**program.env, FOLDER: folder}))
            text, said = with_processes(_text_of(out), pathlib.Path(folder))
        out.write_text(text, encoding="utf-8")
        return self._read(out, shown(text), title, finished, "; ".join(filter(None, [_CLOCK, said])))

    def _look_again(self, pid: int) -> str:
        if CALLER.get() is not None:
            return "Not run again: run.profile_running does it, and asks the user"
        return self._look_into(pid)

    def _look_into(self, pid: int) -> str:
        if why := processes.not_for_an_agent(pid):
            return why
        if (program := processes.find(pid, self._root)) is None:
            return f"No program of yours to profile has the number {pid}"
        if why := processes.refusal() if program.is_python else self._no_perf():
            return why
        outside = not processes.is_started_here(pid)
        out = _aside() if outside else self._new_file()  # an agent reads what is in the project
        try:
            about, counted, refused, threads = (self._sample_running if program.is_python else self._record_running)(program, out)
            return self._joined(out, program, about, counted, refused, outside, threads)
        finally:
            if outside and not out.with_name(out.name + ".py").exists():  # one that did not answer may still run it: nobody else is to write one there
                shutil.rmtree(out.parent, ignore_errors=True)

    def _sample_running(self, program: processes.Running, out: pathlib.Path) -> tuple[str, str, str, tuple[thread_times.Thread, ...]]:
        """Only the Python it runs in can bring something into it. What the times are, what was counted, why there may be nothing, and the threads."""
        if (python := processes.executable(program.pid)) is None:
            return "", "", "Its Python was not found", ()
        said: list[str] = []
        argv = [python, "-I", str(SAMPLER), str(out), "--join", str(program.pid), str(_JOINED_SECONDS)]
        self._run.aside(argv, self._root, said.append)
        return _CLOCK, "", " ".join(said), ()

    # C and C++

    def _no_perf(self) -> str | None:
        if sys.platform != "linux":
            return "Compiled programs are profiled on Linux only"
        return None if self._perf() else "perf is not installed: File > Set Up Tools says how to get it"

    def _perf(self) -> str | None:
        return find("perf", outside=[self._root])

    def _record(self, title: str, started: Program, name: str = "") -> str:
        program = self._perf() or "perf"
        out = self._new_file()
        data, counts = out.with_suffix(".perf"), out.with_suffix(".counts")
        watch = thread_times.Watch(lambda: thread_times.children_of(data))
        watch.start()
        try:
            try:
                finished = self._run.answered(name, replace(started, argv=perf.record_command(program, data, counts, started.argv)))
            finally:
                threads = watch.stop()  # before `perf script`, whose command line holds `data` too
            counted = _counted(counts)
            reader = self._read_perf(program, data)
            out.write_text(self._lines_of(reader) + reader.folded(), encoding="utf-8")
        finally:
            data.unlink(missing_ok=True)  # it can be as large as gigabytes
            counts.unlink(missing_ok=True)
        about = "; ".join(filter(None, [_WORK, reader.note]))
        return self._read(out, _text_of(out), title, finished, about, perf.refused(list(finished.lines)), counted, threads)

    def _record_running(self, program: processes.Running, out: pathlib.Path) -> tuple[str, str, str, tuple[thread_times.Thread, ...]]:
        perf_program, said = self._perf() or "perf", []
        data, counts = out.with_suffix(".perf"), out.with_suffix(".counts")
        watch = thread_times.Watch(lambda: [program.pid])
        watch.start()
        try:
            try:
                self._run.aside(perf.join_command(perf_program, data, counts, program.pid, _JOINED_SECONDS), self._root, said.append)
            finally:
                threads = watch.stop()
            counted = _counted(counts)
            reader = self._read_perf(perf_program, data)
            out.write_text(self._lines_of(reader) + reader.folded(), encoding="utf-8")
        finally:
            data.unlink(missing_ok=True)
            counts.unlink(missing_ok=True)
        return "; ".join(filter(None, [_WORK, reader.note])), counted, perf.refused(said), threads

    def _read_perf(self, program: str, data: pathlib.Path) -> perf.Reader:
        reader = perf.Reader(self._is_built_here)
        for offsets in (True, False):  # a perf before 6.4 says nothing at all when asked for them
            if data.is_file() and not reader.stacks:
                self._run.aside(perf.script_command(program, data, offsets), self._root, reader.line)
        return reader

    def _is_built_here(self, file: str) -> bool:
        return file.startswith("/") and not is_library(self._root, file)

    def _lines_of(self, reader: perf.Reader) -> str:
        """Which lines of the project's own code the samples were in, for a program with its debug information; "" without."""
        tool = find("addr2line", outside=[self._root]) or find("llvm-addr2line", outside=[self._root])
        if not reader.hits or tool is None:
            return ""
        wanted = dict.fromkeys(place for places, _ in reader.hits.most_common() for place in places)
        found: dict[tuple[str, int], tuple[str, int] | None] = {}
        for binary, places in _by_binary(list(wanted)[: hot_lines.MOST_PLACES]).items():
            address_of = hot_lines.loaded_at(pathlib.Path(binary))
            addresses = {place: address for place in places if (address := address_of(place[1])) is not None}
            said: list[str] = []
            if addresses and self._run.aside([tool, "-a", "-i", "-e", binary, *map(hex, addresses.values())], self._root, said.append):
                chains = hot_lines.places(said)
                found |= {place: next(filter(self._is_own_line, chains.get(address, [])), None) for place, address in addresses.items()}
        lines: Counter[tuple[str, int]] = Counter()
        for places, samples in reader.hits.items():
            if (line := next(filter(None, map(found.get, places)), None)) is not None:
                lines[line] += round(samples * 1_000_000 / perf.RATE)
        return hot_lines.written(lines)

    def _is_own_line(self, place: tuple[str, int]) -> bool:
        path = pathlib.PurePath(place[0])
        return path.is_relative_to(self._root) and not is_vendored(path.relative_to(self._root).as_posix()) and not is_library(self._root, place[0])

    def _tool_checks(self) -> list[setup.Check]:
        if sys.platform != "linux" or build_system(self._core) not in COMPILED:
            return []
        manager = setup.package_manager()
        watcher = find("valgrind", outside=[self._root]) or ""
        return [
            setup.Check("perf", "Shows where a program's time goes", self._perf() or "", fix=setup.install("perf", manager)),
            setup.Check("valgrind", "Finds memory errors of a program without another build", watcher, fix=setup.install("valgrind", manager)),
        ]

    # What they leave

    def _read(
        self,
        out: pathlib.Path,
        text: str,
        title: str,
        finished: Finished,
        about: str,
        refused: str = "",
        counted: str = "",
        threads: tuple[thread_times.Thread, ...] = (),
    ) -> str:
        """The run's outcome, once its profile is shown."""
        profile = profiles.read(text, title, unit="s", per_unit=1e6, threads=True, note=about)
        ended = exit_line(finished)
        if not profile.stacks:
            out.unlink(missing_ok=True)
            return f"{ended}. {refused or 'It was too short to profile'}"
        self._show(_with_threads(replace(profile, counts=counted), threads), asked=False)
        return f"{ended}. Profiled: {profiles.amount(profile.total, 's')}, {len(profile.rows)} functions"

    def _joined(
        self,
        out: pathlib.Path,
        program: processes.Running,
        about: str,
        counted: str,
        refused: str,
        outside: bool,
        threads: tuple[thread_times.Thread, ...],
    ) -> str:
        profile = profiles.read(_text_of(out), f"{program.name[:_MOST_TITLE]} ({program.pid})", unit="s", per_unit=1e6, threads=True, note=about)
        if not profile.stacks:
            out.unlink(missing_ok=True)
            return refused or "It did nothing: it waits. Debug > Debug a Running Program shows where"
        self._show(_with_threads(replace(profile, outside=outside, counts=counted), threads), asked=False)
        return f"Profiled for {_JOINED_SECONDS} seconds: {len(profile.rows)} functions. The program goes on"

    def _show(self, profile: Profile, asked: bool) -> None:
        own = tuple(each for each in profile.lines if profiles.is_cell(each.path) or self._is_own_line((each.path, each.line)))
        measured = profile.title, profile.unit
        self.latest = profile = replace(profile, lines=self._with_text(own), before=0.0 if asked else self._totals.get(measured, 0.0))
        if not asked:  # one that is opened was not measured now
            self._totals[measured] = profile.total
        for callback in list(self._observers):
            try:
                callback(profile, asked)
            except Exception:
                _LOGGER.exception("a profile's observer failed")

    def _with_text(self, lines: tuple[hot_lines.Line, ...]) -> tuple[hot_lines.Line, ...]:
        """The hottest, with what is written there."""
        known: dict[str, list[str]] = {}
        for path in dict.fromkeys(each.path for each in lines[:_MOST_WITH_TEXT] if not profiles.is_cell(each.path)):
            with contextlib.suppress(OSError):
                known[path] = read_regular(pathlib.Path(path), _LONGEST_FILE, allow_symlink=False).decode("utf-8", "replace").split("\n")
        return tuple(
            each._replace(text=known[each.path][each.line - 1].strip()[:_LONGEST_TEXT]) if each.line <= len(known.get(each.path, ())) else each for each in lines
        )

    def _new_file(self) -> pathlib.Path:
        """In the project's own `.candide`, or a temporary folder nobody else can write in: others are made beside it."""
        if (folder := self._folder()) is None:
            return _aside()
        handle, name = tempfile.mkstemp(suffix=".folded", prefix="profile-", dir=folder)
        os.close(handle)
        return pathlib.Path(name)

    def _folder(self) -> pathlib.Path | None:
        if (folder := folder_in(self._core.persist_dir, "profiles")) is None:
            return None
        try:
            _forget_old(folder)
        except OSError:
            return None
        return folder


def _aside() -> pathlib.Path:
    out = pathlib.Path(tempfile.mkdtemp(prefix="candide-profile-")) / "profile-.folded"
    out.touch()
    return out


def _counted(counts: pathlib.Path) -> str:
    try:
        return perf.counted(read_regular(counts, _LONGEST_COUNTS, allow_symlink=False).decode("utf-8", "replace"))
    except OSError:
        return ""


def _by_binary(places: list[tuple[str, int]]) -> dict[str, list[tuple[str, int]]]:
    found: dict[str, list[tuple[str, int]]] = {}
    for place in places:
        found.setdefault(place[0], []).append(place)
    return found


def _text_of(out: pathlib.Path) -> str:
    return read_regular(out, profiles.MOST_BYTES, allow_symlink=False).decode("utf-8", "replace")


def _with_threads(profile: Profile, threads: tuple[thread_times.Thread, ...]) -> Profile:
    """As it is when nothing was seen of its threads."""
    return replace(profile, threads=threads) if threads else profile


def _recorded(recording: trace_events.Recording, title: str, note: str) -> Profile:
    profile = profiles.read(recording.folded, title, unit="s", per_unit=1e6, threads=True, note=note)
    return profiles.with_steps(profile, recording.steps)


_PYTESTS_OWN = re.compile(r"[\\/](?:site|dist)-packages[\\/](?:_pytest|pytest|pluggy)[\\/]|[\\/]pytest_reporter[\\/]")


def without_pytest(folded: str) -> str:
    """Its frames and pluggy's, about thirty round each test, as one; no line of theirs is among the slowest."""
    stacks, lines = hot_lines.split(folded)
    return "\n".join([*map(_one_pytest, stacks.splitlines()), *(line for line in lines.splitlines() if not _PYTESTS_OWN.search(line))])


def _one_pytest(line: str) -> str:
    stack, blank, amount = line.rpartition(" ")
    frames = ["pytest" if _PYTESTS_OWN.search(frame) else frame for frame in stack.split(";")]
    kept = [frame for frame, before in zip(frames, ["", *frames]) if (frame, before) != ("pytest", "pytest")]
    return ";".join(kept) + blank + amount


def _forget_old(folder: pathlib.Path) -> None:
    found = [path for path in folder.iterdir() if path.name.startswith("profile-")]
    for path in sorted(found, key=lambda path: path.lstat().st_mtime, reverse=True)[_KEPT - 1 :]:
        path.unlink(missing_ok=True)
