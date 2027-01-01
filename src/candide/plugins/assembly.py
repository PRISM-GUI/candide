"""The assembly of some lines of a C or C++ file: the file compiled alone, by the project's own command, in a private
folder. For the window's Assembly tab and, as text, for agents."""

from __future__ import annotations

import logging
import os
import pathlib
import platform
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Literal

from candide.core import compiler_views, loop_cycles, programs
from candide.core.assembly import Function, Listing, about, holding, lines_around, listing, mangled, parse, readable, starting_in, undecorated
from candide.core.compile_flags import (
    entry_words, expanded, is_msvc, is_optimized, is_plain, said, split_command, with_level, without_outputs,
)
from candide.core.core import Core
from candide.core.files import read_regular
from candide.core.imports import CPP_SUFFIXES
from candide.core.trust import Trust
from candide.plugins.compile_commands import nearest_compiled, read_entries, users_of

Level = Literal["", "-O0", "-O1", "-O2", "-O3", "-Os", "-Og"]
View = Literal["assembly", "macros", "optimizer"]
SECONDS = 60.0  # to compile one file
_SYMBOL_SECONDS = 3.0
_CYCLES_SECONDS = 10.0
_LLVM_PLACES = ("/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin")  # Homebrew keeps it off the PATH
_NAMES_SECONDS = 10.0
_BARE = ("--no-access-specifier", "--no-calling-convention", "--no-return-type", "--no-member-type")  # as c++filt says a name
_MOST_BYTES = 300_000_000  # of assembly: 74 of one file full of templates, not optimized
_MOST_SAID = 200  # lines of errors
_MOST_REMARKS = 50_000  # lines of an optimizer
_MOST_ROWS = 20_000  # shown
_FUNCTIONS = frozenset({"function", "method", "constructor", "operator"})
_ERROR = re.compile(r"\berror: ")
_ERROR_WORDS = re.compile(r"\berror: (.{1,200}?)\.?$", re.MULTILINE)
_UNKNOWN = re.compile(r"error: (?:unknown|unsupported) (?:argument|option):? '([^']+)'")
_OPTIMIZED = "-O2"
_NOTHING = {
    "macros": "Nothing of these lines is left once the macros are replaced: they are comments, or left out by an #if.",
    "optimizer": "The optimizer says nothing of these lines. Of a template, or of a static function that nothing uses, it never does.",
}
_LOGGER = logging.getLogger(__name__)


class NoAssembly(Exception):
    """Why there is none, in the user's words."""


@dataclass(frozen=True)
class Asked:
    path: str  # relative to the project
    text: str  # the file as it is in the editor
    first: int  # the lines, from 1
    last: int
    level: Level = ""  # empty: the project's own
    view: View = "assembly"
    compiler: str = ""  # empty: the project's own
    more: tuple[str, ...] = ()  # flags after the project's
    function: bool = False  # these lines are a whole function
    unasked: bool = False  # for an agent, which no user approved: nothing but an installed compiler runs
    again: bool = False  # by itself, as the file changed: only that, or the compiler the user saw run, with harmless flags


@dataclass(frozen=True)
class Answer:
    listing: Listing
    said: str  # the compiler and its flags, in a few words
    note: str = ""  # what to know of it
    source: str = ""  # the file compiled: the one asked for, or for a header one that includes it


@dataclass(frozen=True)
class Job:
    """One compile of a file, as the project makes it."""

    compiler: str  # the program that runs
    flags: list[str]  # what it is given besides
    folder: pathlib.Path  # where it runs
    source: str  # the file compiled: the one asked for, or for a header one that includes it


class Stop:
    """What ends a compile that nobody waits for any more. Any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._handle = None
        self.asked = False

    def __call__(self) -> None:
        with self._lock:
            self.asked, handle = True, self._handle
        if handle is not None:
            handle.cancel(0)

    def ends(self, handle) -> None:
        with self._lock:
            self._handle, late = handle, self.asked
        if late:
            handle.cancel(0)


class Assembler:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._agreed: set[tuple] = set()  # compilers the user ran, and where
        core.commands.command("code.assembly")(self.for_agent)

    def for_agent(self, path: str, line: int, level: Level = "", view: View = "assembly", limit: int = 150) -> str:
        """What the compiler makes of the C or C++ function at the 1-based `line` of `path`, each part after the source line it comes from.
        `view`: its "assembly", its code with the "macros" replaced, or what the "optimizer" did (vectorized, inlined) and what it could not
        do, and why. By the project's own flags; `level` (-O2) for another optimisation. `limit`: lines."""
        try:
            answer = self.compile(replace(self.asked_at(self._inside(path), line, level), unasked=True, view=view))
        except (NoAssembly, OSError, ValueError) as error:
            return f"unavailable: {error}"
        return _as_text(answer, os.path.realpath(self._root / path), max(1, limit))

    def asked_at(self, path: str, line: int, level: Level = "") -> Asked:
        """The function at a line; the line alone when none is known there. Worker thread."""
        text = self.text_of(path)
        extent = self._extent(path, line)
        first, last = extent or (line, line)
        return Asked(path, text, first, last, level, function=extent is not None)

    def compile(self, asked: Asked, stop: Stop | None = None) -> Answer:
        """Blocks until the compiler is done: call it from a worker thread. NoAssembly says what went wrong."""
        if not Trust().trusts(self._root):
            raise NoAssembly("compiling runs what the project's files say: trust this folder first")
        stop = stop or Stop()
        if stop.asked:
            raise NoAssembly("stopped")
        folder, command, source = self._command_for(asked.path)
        project_compiler, project_flags = split_command(command)
        compiler = self._program(asked.compiler or project_compiler, folder)
        own, more = (self._flags(some, folder, source) for some in (project_flags, asked.more))
        flags = [*with_level(own, asked.level), *more]
        note = f"Compiled in {source}, with this file as saved." if source != asked.path else ""
        if asked.view == "optimizer" and not is_optimized(flags):
            flags = with_level(flags, _OPTIMIZED)
            note = " ".join(filter(None, (f"The project does not optimize here: this is with {_OPTIMIZED}.", note)))
        job = Job(compiler, flags, folder, source)
        self._check(asked, job)
        if asked.view != "assembly":
            made = self._viewed(job, asked, stop)
            return Answer(made, said(compiler, flags), note if made.text else " ".join(filter(None, (_NOTHING[asked.view], note))), source)
        functions = self._compiled(job, asked, stop)
        found, known = _chosen(functions, os.path.realpath(self._root / asked.path), asked)
        names = self._readable_names(found)
        cycles, reckoned = self._cycles(found, compiler, flags)
        known = " ".join(filter(None, (readable(known, names), note, reckoned)))
        return Answer(listing(found, names, _MOST_ROWS, cycles), said(compiler, flags), known, source)

    def _cycles(self, functions: list[Function], compiler: str, flags: list[str]) -> tuple[dict[tuple[int, int], str], str]:
        """What llvm-mca reckons of their loops, and what to know of it. Nothing where it is not installed."""
        found, program = loop_cycles.loops(functions), _llvm_mca(self._root)
        if not found or program is None:
            return {}, ""
        try:
            machine = _first_line([compiler, *_targets(flags), "-dumpmachine"])
            whose = _processor(machine, flags)
            argv = [program, "-json", f"-iterations={loop_cycles.TURNS}", "-resource-pressure=false", *whose]
            text = loop_cycles.written(found, is_arm=_is_arm32(machine))
            done = subprocess.run(argv, input=text, capture_output=True, text=True, timeout=_CYCLES_SECONDS)
            if done.returncode != 0:
                raise ValueError(_why_no_cycles(done.stderr))
            cycles, processor = loop_cycles.notes(done.stdout, found)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            return {}, f"No cycles for its loops: {error}."
        whom = "an average one, since the flags name none" if processor == "generic" else processor
        return cycles, f"Cycles: llvm-mca's estimate for {whom}, when the memory never makes it wait. After an instruction: until its result is ready."

    def times(self, path: str, run: Callable[[list[str], pathlib.Path, Callable[[str], None]], bool]) -> tuple[bytes, str]:
        """What clang does while it compiles `path` as its project does (its `-ftime-trace`), and the command in a few
        words. `run(argv, folder, on_line)` runs a program to its end. NoAssembly says what went wrong."""
        if not Trust().trusts(self._root):
            raise NoAssembly("compiling runs what the project's files say: trust this folder first")
        path = self._inside(path)
        folder, command, source = self._command_for(path)
        compiler, own = split_command(command)
        job = Job(self._clang(compiler, folder), self._flags(own, folder, source), folder, source)
        self._check(Asked(path, "", 1, 1, unasked=True), job)
        for _try in range(2):
            made, lines = self._timed(job, run)
            if made or not (unknown := set(_UNKNOWN.findall("\n".join(lines)))):
                break
            job = replace(job, flags=[flag for flag in job.flags if flag not in unknown])  # GCC's own
        if not made:
            raise NoAssembly(self._errors(lines) or "clang was stopped")
        return made, said(job.compiler, job.flags)

    def _clang(self, compiler: str, folder: pathlib.Path) -> str:
        """The project's own when it is one: GCC does not say where its time goes."""
        name = pathlib.PurePath(compiler).stem.lower()
        if "clang" in name and name != "clang-cl":
            return self._program(compiler, folder)
        found = programs.find("clang" if re.search(r"(?:^|-)(?:gcc|cc)\b", name) else "clang++", outside=[self._root])
        if found is None:
            raise NoAssembly("only clang says where its time goes, and it is not installed")
        return found

    def _timed(self, job: Job, run) -> tuple[bytes, list[str]]:
        """What clang wrote, empty when it failed, and its first lines."""
        whole, lines = self._root / job.source, []
        with tempfile.TemporaryDirectory(prefix="candide-times-") as place:
            copy, out = pathlib.Path(place) / whole.name, pathlib.Path(place) / "compiled.o"
            copy.write_text(f"#line 1 {_quoted(whole.as_posix())}\n{self.text_of(job.source).removeprefix(chr(0xFEFF))}", encoding="utf-8", newline="")
            ours = ["-w", "-fdiagnostics-color=never", "-ftime-trace", "-c", "-o", str(out), str(copy)]
            argv = [job.compiler, "-iquote", str(whole.parent), *job.flags, *ours]
            try:
                went = run(argv, job.folder, lambda line: lines.append(line[:1000]) if len(lines) < _MOST_SAID else None)
            except OSError as error:
                raise NoAssembly(f"{job.compiler} does not start: {error.strerror}") from None
            return read_regular(out.with_suffix(".json"), _MOST_BYTES, allow_symlink=False) if went else b"", lines

    def _check(self, asked: Asked, job: Job) -> None:
        """What the user did not ask for runs a known compiler with harmless flags: an agent may have changed the command."""
        run = (job.compiler, _state(job.compiler), os.path.realpath(job.folder))
        if not (asked.unasked or asked.again):
            self._agreed.add(run)
            return
        is_known = self._is_installed(job.compiler) or asked.again and run in self._agreed
        if is_known and pathlib.PurePath(job.source).suffix.lower() in CPP_SUFFIXES and is_plain(job.compiler, job.flags):
            return
        if asked.again:
            raise NoAssembly("its command has a compiler or a flag that may run something else: choose Show Assembly to run it again")
        raise NoAssembly("its command has a compiler or a flag that may run something else: the user can ask for it, with Show Assembly")

    def text_of(self, path: str) -> str:
        document = self._core.documents.get(path)
        if document is not None:
            return document.text
        text = self._core.runner.read_text(self._root / path)
        if text is None:
            raise NoAssembly(f"{path} cannot be read")
        return text

    def _inside(self, path: str) -> str:
        whole = (self._root / path).resolve()
        if not whole.is_relative_to(self._root):
            raise NoAssembly(f"{path} is not in the project")
        return whole.relative_to(self._root).as_posix()

    def _extent(self, path: str, line: int) -> tuple[int, int] | None:
        """The lines of the function at `line`, as the language server sees it; the innermost of those there."""
        try:
            symbols = self._core.code_model.document_symbols_async(path).result(_SYMBOL_SECONDS)
        except Exception:  # no server, not ready, or a file it cannot read: the assembly tells instead
            _LOGGER.info("no symbols of %s", path, exc_info=True)
            return None
        extents = [
            (symbol.extent.start.line + 1, symbol.extent.end.line + 1)
            for symbol in symbols if symbol.kind in _FUNCTIONS and symbol.extent is not None
        ]
        return min((one for one in extents if one[0] <= line <= one[1]), key=lambda one: one[1] - one[0], default=None)

    def _command_for(self, path: str) -> tuple[pathlib.Path, list[str], str]:
        """Where a file is compiled, by which command, and the source compiled: for a header, one that includes it."""
        entries = self._entries()
        source = path if path in entries else self._including(path, entries)
        if source is None:
            raise NoAssembly(f"no target of {self._build_name()} compiles {path}, nor a file that includes it")
        entry = entries[source]
        return pathlib.Path(entry["directory"]), entry_words(entry), source

    def _entries(self) -> dict[str, dict]:
        try:
            return read_entries(self._core)
        except ValueError:
            raise NoAssembly("no compile commands: set up a build folder first (Build menu)") from None

    def _build_name(self) -> str:
        build = self._core.workspace.active_build
        return build.name if build is not None else "compile_commands.json"

    def _including(self, path: str, entries: dict[str, dict]) -> str | None:
        return nearest_compiled(path, entries, users_of(self._core.module_map.uses() if self._core.module_map is not None else ()))

    def _program(self, compiler: str, folder: pathlib.Path) -> str:
        if not compiler:
            raise NoAssembly("the compile command names no compiler")
        if is_msvc(compiler):
            raise NoAssembly("the assembly of Microsoft's compiler is not read: choose another compiler")
        if os.path.dirname(compiler):
            return os.path.normpath(folder / compiler)
        found = programs.find(compiler, outside=[self._root])
        if found is None:
            raise NoAssembly(f"{compiler} is not installed")
        return found

    def _is_installed(self, compiler: str) -> bool:
        """Not one an agent may just have written: on the PATH, or where the user cannot write."""
        on_path = programs.find(os.path.basename(compiler), outside=[self._root])
        if on_path is not None and os.path.realpath(on_path) == os.path.realpath(compiler):
            return True
        inside = pathlib.Path(os.path.realpath(compiler)).is_relative_to(self._root)
        return not inside and not os.access(compiler, os.W_OK) and not os.access(os.path.dirname(compiler), os.W_OK)

    def _flags(self, flags: Iterable[str], folder: pathlib.Path, source: str) -> list[str]:
        whole = list(expanded(flags, lambda name: self._core.runner.read_text(folder / name)))
        return without_outputs(self._without_source(whole, folder, source))

    def _without_source(self, flags: list[str], folder: pathlib.Path, source: str) -> list[str]:
        whole = os.path.realpath(self._root / source)
        name = os.path.basename(source)
        return [flag for flag in flags if os.path.basename(flag) != name or os.path.realpath(folder / flag) != whole]

    def _compiled(self, job: Job, asked: Asked, stop: Stop) -> list[Function]:
        lines = ["-gdwarf", "-g1"] if _is_clang(job.compiler) else ["-g1"]  # clang for Windows tells them in Visual Studio's way, else
        text, _said = self._written([*lines, "-S"], job, asked, stop)
        return parse(about(text, os.path.basename(asked.path)), str(job.folder), os.path.realpath)

    def _viewed(self, job: Job, asked: Asked, stop: Stop) -> Listing:
        """Of the lines asked for; of the whole file when that is one line, and no function is known there."""
        file = os.path.realpath(self._root / asked.path)
        lines = (asked.first, asked.last) if asked.function or asked.first != asked.last else (1, sys.maxsize)
        if asked.view == "macros":
            text, _said = self._written(compiler_views.EXPAND, job, asked, stop)
            return compiler_views.expanded(text, file, lines, str(job.folder), os.path.realpath)
        is_clang = _is_clang(job.compiler)
        ours = [*compiler_views.optimizer_flags(is_clang), "-S"]
        _text, told = self._written(ours, job, asked, stop, most=_MOST_REMARKS, says_whose=not is_clang)
        found = compiler_views.remarks(self.demangled("\n".join(told)).splitlines(), str(job.folder), os.path.realpath)
        return compiler_views.told(found, asked.text.splitlines(), file, lines)

    def _written(
        self, ours: list[str], job: Job, asked: Asked, stop: Stop, most: int = _MOST_SAID, says_whose: bool = True,
    ) -> tuple[str, list[str]]:
        """What it writes in its file, and its first lines, `most` of them. The compiler gets a copy of the text, which says whose copy it is:
        errors and lines name the file itself. Clang's remarks lose their lines by that: without `says_whose` they are renamed here."""
        whole = self._root / job.source
        text = asked.text if job.source == asked.path else self.text_of(job.source)
        with tempfile.TemporaryDirectory(prefix="candide-assembly-") as place:
            copy, out = pathlib.Path(place) / whole.name, pathlib.Path(place) / "out" / "made"
            out.parent.mkdir()
            named = whole.as_posix()  # with `/` on Windows too, as the editor names a file
            first = f"#line 1 {_quoted(named)}\n" if says_whose else ""
            copy.write_text(first + text.removeprefix(chr(0xFEFF)), encoding="utf-8", newline="")
            argv = [job.compiler, "-iquote", str(whole.parent), *job.flags, "-w", "-fdiagnostics-color=never", *ours, "-o", str(out), str(copy)]
            told = self._run(argv, job.folder, place, stop, most, (str(copy), named))
            if out.stat().st_size > _MOST_BYTES:
                raise NoAssembly(f"what the compiler makes is too long to read ({out.stat().st_size / 1e6:.0f} MB)")
            return out.read_text(encoding="utf-8", errors="replace"), told

    def _run(self, argv: list[str], folder: pathlib.Path, place: str, stop: Stop, most: int, copy_of: tuple[str, str]) -> list[str]:
        lines: list[str] = []

        def keep(line: str) -> None:
            if len(lines) < most:
                lines.append(line.replace(*copy_of)[:1000])

        try:
            handle = self._core.runner.run(argv, folder, keep, env=dict.fromkeys(("TMPDIR", "TMP", "TEMP"), place))
        except OSError as error:
            raise NoAssembly(f"{argv[0]} does not start: {error.strerror}") from None
        stop.ends(handle)
        try:
            code = handle.wait(SECONDS)
        except subprocess.TimeoutExpired:
            handle.cancel(0)
            raise NoAssembly(f"compiling took more than {SECONDS:g} s") from None
        if stop.asked:
            raise NoAssembly("stopped")
        if code != 0:
            raise NoAssembly(self._errors(lines) or f"{os.path.basename(argv[0])} ended with code {code}")
        return lines

    def _errors(self, lines: list[str]) -> str:
        """The errors alone, a line each, files named as in the project."""
        errors = [line for line in lines if _ERROR.search(line)] or lines[:3]
        return "\n".join(errors).replace(f"{self._root.as_posix()}/", "")

    def _readable_names(self, functions: Iterable[Function]) -> dict[str, str]:
        names = mangled(functions)
        others = [name for name in names if not name.startswith("?")]
        lines = self.demangled("\n".join(others)).splitlines() if others else []
        return self._undecorated([name for name in names if name.startswith("?")]) | (dict(zip(others, lines)) if len(lines) == len(others) else {})

    def _undecorated(self, names: list[str]) -> dict[str, str]:
        """Those of Visual C++, which c++filt does not know."""
        program = programs.find("llvm-undname", outside=[self._root]) if names else None
        done = _filtered([program, *_BARE], "\n".join(names) + "\n") if program else None
        return undecorated(done.stdout) if done else {}  # also when one of them is no name, which is an error for it

    def demangled(self, text: str) -> str:
        """`text` with the C++ names in it as people write them; as it is without a program that does it."""
        program = programs.find("c++filt", outside=[self._root]) or programs.find("llvm-cxxfilt", outside=[self._root])
        if program is None:
            return text
        done = _filtered([program], text)
        return done.stdout if done is not None and done.returncode == 0 else text


def _filtered(argv: list[str], text: str) -> subprocess.CompletedProcess | None:
    """What a program makes of `text`; None when it does not run."""
    try:
        return subprocess.run(argv, input=text, capture_output=True, text=True, timeout=_NAMES_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None


def _llvm_mca(project: pathlib.Path | None) -> str | None:
    names = ["llvm-mca", *(f"llvm-mca-{version}" for version in range(30, 13, -1))]
    places = [*os.environ.get("PATH", os.defpath).split(os.pathsep), *_LLVM_PLACES]
    return next(filter(None, (programs.find(name, places, outside=[project] if project else []) for name in names)), None)


def _why_no_cycles(told: str) -> str:
    said = next(iter(_ERROR_WORDS.findall(told)), "")
    return said if said and "scheduling information" not in said else "llvm-mca has no figures for this processor"


def _first_line(argv: list[str]) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, timeout=_NAMES_SECONDS, stdin=subprocess.DEVNULL)
    return next(iter(done.stdout.splitlines()), "").strip()


def _targets(flags: list[str]) -> list[str]:
    """Those of clang that name the machine compiled for."""
    return [flag for at, flag in enumerate(flags) if flag.startswith("--target=") or "-target" in (flag, flags[at - 1] if at else "")]


def _is_arm32(machine: str) -> bool:
    """A 32-bit Arm (arm-none-eabi, armv7em-...), not a 64-bit one (arm64-apple-darwin, aarch64-linux-gnu): only that one is
    read as Thumb."""
    kind = machine.partition("-")[0]
    return kind.startswith(("arm", "thumb")) and not kind.startswith("arm64")


def _processor(machine: str, flags: list[str]) -> list[str]:
    """llvm-mca's words for the processor compiled for; none for this computer's own, which it finds by itself."""
    kind = machine.partition("-")[0]
    said_of = {word: value for word, _, value in (flag.partition("=") for flag in flags)}
    named = said_of.get("-mcpu") or (said_of.get("-march", "") if kind.startswith(("x86", "i")) else "")
    known = [f"-mcpu={named.partition('+')[0]}"] if named and named != "native" and not named.startswith("x86-64") else []
    here = platform.machine().lower().replace("amd64", "x86_64").replace("arm64", "aarch64")
    is_here = kind.replace("arm64", "aarch64") == here
    return known if is_here else [f"-mtriple={machine.replace('arm', 'thumb', 1) if kind == 'arm' else machine}", *(known or ["-mcpu=generic"])]


def _state(program: str) -> tuple[int, ...]:
    """Another one in its place has another: nobody sets a file's ctime."""
    try:
        status = os.stat(program)
    except OSError:  # it does not start either, which is said then
        return ()
    return status.st_ctime_ns, status.st_ino, status.st_dev, status.st_size


def _is_clang(compiler: str) -> bool:
    """Apple's `c++` and `g++` are clang, as others' `c++` may be."""
    return sys.platform == "darwin" and not re.search(r"-\d+$", compiler) or "clang" in os.path.basename(os.path.realpath(compiler))


def _quoted(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _chosen(functions: list[Function], file: str, asked: Asked) -> tuple[list[Function], str]:
    """The functions of the lines asked for, else those that hold them, and what to know of them."""
    around = None if asked.function or asked.first != asked.last else lines_around(functions, file, asked.first)
    first, last = around or (asked.first, asked.last)
    own, inside = starting_in(functions, file, first, last), holding(functions, file, first, last)
    if own:
        return own, ""
    if inside and first == last and not around or inside and asked.function:  # no function around: its own is not there
        return inside, f"It has no assembly of its own: it is inlined in {_named(inside)}."
    if inside:
        return inside, ""
    return [], (
        "No assembly comes from it: a template, an inline or a static function is only compiled where it is used, "
        "and the compiler leaves out what has no effect."
    )


def _named(functions: list[Function]) -> str:
    names = list(dict.fromkeys(one.name for one in functions))
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _as_text(answer: Answer, file: str, limit: int) -> str:
    """`12 | mov ...`: the source line stands before the first of the instructions it gave; of another file, its name too."""
    rows, before, notes = [], None, dict(answer.listing.notes)
    for at, (text, place) in enumerate(zip(answer.listing.text.split("\n"), answer.listing.places)):
        where = "" if place is None or place == before else str(place[1]) if place[0] == file else f"{os.path.basename(place[0])}:{place[1]}"
        note = f"  ; {notes[at]}" if at in notes else ""
        rows.append(f"{where:>6} | {text}{note}" if text else "")
        before = place or before
    more = len(rows) - limit + answer.listing.left_out
    return "\n".join([
        *filter(None, (answer.said, answer.note)), *rows[:limit], *([f"... and {more} more lines"] if more > 0 else []),
    ])


_COMPILERS = {
    "C++": re.compile(r"(?:[\w.]+-)*(?:g\+\+|clang\+\+)(?:-[\d.]+)?(?:\.exe)?"),
    "C": re.compile(r"(?:[\w.]+-)*(?:gcc|clang)(?:-[\d.]+)?(?:\.exe)?"),
}


def installed_compilers(path: str) -> list[str]:
    """The compilers of the PATH that take the file `path`, each once, by its shortest name."""
    name = _COMPILERS["C" if path.endswith(".c") else "C++"]
    found: dict[tuple[int, int], str] = {}
    for place in filter(os.path.isabs, os.environ.get("PATH", "").split(os.pathsep)):
        try:
            programs_there = sorted((one for one in os.listdir(place) if name.fullmatch(one)), key=lambda one: (len(one), one))
            for one in programs_there:
                status = os.stat(os.path.join(place, one))
                found.setdefault((status.st_dev, status.st_ino) if status.st_ino else (0, hash(one)), one)
        except OSError:  # a folder that is not there, a link that leads nowhere
            continue
    return sorted(set(found.values()), key=lambda one: (len(one), one))
