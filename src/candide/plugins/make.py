"""C and C++ projects with a Makefile, written by hand or by `configure`: built, tested, run and debugged through make. What it would run says how
each file is compiled, for the language server, and which programs there are."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import pathlib
import re
import sys
import threading
import time
from collections.abc import Callable, Iterable

from candide.core import machine, programs
from candide.core.ansi import OWN_COLOURS
from candide.core.build_system import built_before
from candide.core.by_files import ByFiles
from candide.core.compile_flags import entry_words, is_compiler, split_command
from candide.core.facts import Fact
from candide.core.files import read_regular
from candide.core.imports import CPP_SUFFIXES
from candide.core.trust import user_state
from candide.core.workspace import BuildFolder, CompileCommands, is_network_path, is_vendored, vendored_part
from candide.plugins import make_goals
from candide.plugins.clang_tidy_check import ClangTidyCheck
from candide.plugins.build_model import GOAL, MAX_OUTPUT_CHARS, BuildModel, Target, Test, TestResult
from candide.plugins.chip_messages import build_diagnostics
from candide.plugins.compiler_output import shown
from candide.plugins.make_dry_run import MOVES, Made, Planned, planned
from candide.plugins.make_goals import Database, Goal
from candide.plugins.meson_jobs import RunResult
from candide.plugins.stack_depth import StackDepth
from candide.plugins.toolchain import ToolchainPlugin, ToolError

_LOGGER = logging.getLogger(__name__)
FILES = ("GNUmakefile", "makefile", "Makefile")  # the first there is, as make looks for them
CONFIGURE, _OF_NGINX = "configure", "auto/configure"  # each is run from the project's folder
_CONFIGURED_BY = ("configure.ac", "configure.in", CONFIGURE, _OF_NGINX)
_MAKERS = ("autogen.sh", "bootstrap", "bootstrap.sh", "buildconf")  # what writes `configure` in a clone, when the project has its own way
_BUILT_BY_OTHERS = (
    "meson.build", "CMakeLists.txt", "Cargo.toml", "go.mod", "go.work", "package.json", "pyproject.toml", "setup.py", "sketch.yaml", "platformio.ini", "fpga.toml",
)
_COMMANDS, _KNOWN = "compile_commands.json", "known.json"
_TALKS = frozenset({"run", "start", "serve", "demo", "monitor", "qemu", "repl", "menuconfig"})  # goals that start something one uses
_CLEAN = "clean"
_HOST = re.compile(r"(?:gcc|g\+\+|cc|c\+\+|clang|clang\+\+)(?:-[\d.]+)?")
_NOTHING_DONE = re.compile(r"^\S*make\S*: (?:Nothing to be done for|.* is up to date\.)")
_GROUPS_OUTPUT = 4 if os.name != "nt" else sys.maxsize  # the first version with --output-sync. On Windows a make that another one starts refuses it
_MOST_OF_A_MAKEFILE = 20_000_000  # bytes
# Files that `configure` writes and a Makefile written by hand reads, as FFmpeg's: make, or that Makefile, says when one is not there.
_READ_NOT_FOUND = re.compile(r"^\S+:\d+: (\S+): No such file or directory$|: \*\*\* No rule to make target [`']([^']+)'|\b((?:[\w./-]*/)?config\.(?:mak|mk))\b")
_IS_CONFIGURED = re.compile(r"(?:^|/)[\w.-]*(?:config[\w.-]*|\.(?:mak|mk|inc))$")
_PLAIN = {"LC_ALL": "C"}  # what is read is in English


def there_in(root: pathlib.Path, names: Iterable[str]) -> list[str]:
    """Those of `names` that are files, once each and as the disk names them: Windows and macOS find "Makefile" as "makefile" too."""
    return list(dict.fromkeys(_as_the_disk_says(root, name) for name in names if (root / name).is_file()))


def _as_the_disk_says(root: pathlib.Path, name: str) -> str:
    folder, _, own = name.rpartition("/")
    listed = os.listdir(root / folder)
    real = own if own in listed else next((one for one in listed if one.lower() == own.lower()), own)
    return f"{folder}/{real}" if folder else real


def makefile_of(root: pathlib.Path) -> str:
    """Not the one of gnulib, which only says that `configure` was not run, when it is the only one."""
    there = there_in(root, FILES)
    return "" if there == [FILES[0]] and (root / _CONFIGURED_BY[0]).is_file() else next(iter(there), "")


def _configure_of(root: pathlib.Path) -> str:
    """"" when there is none yet."""
    return next((name for name in (CONFIGURE, _OF_NGINX) if (root / name).is_file()), "")


def waits_for_configure(root: pathlib.Path, lines: Iterable[str]) -> bool:
    """Whether make failed with these `lines` because the project's `configure` was not run."""
    if not _configure_of(root):
        return False
    found = (match[1] or match[2] or match[3] for line in lines if (match := _READ_NOT_FOUND.search(line[:500])))
    return any(_IS_CONFIGURED.search(path) and not is_network_path(path) and not (root / path).exists() for path in found)


def _kept_for(root: pathlib.Path) -> pathlib.Path:
    """What is known of a project, out of it: who writes in the project must not say that make was asked about it."""
    return user_state() / "make" / hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]


def _digest(file: pathlib.Path) -> str:
    try:
        return hashlib.sha256(read_regular(file, _MOST_OF_A_MAKEFILE, allow_symlink=True)).hexdigest()
    except OSError:
        return ""


def _is_a_makefile(path: str) -> bool:
    """And not one that a build writes, as the lists of headers that it includes."""
    name = pathlib.PurePath(path).name
    return name in (*FILES, *_CONFIGURED_BY, "Makefile.am", "Makefile.in") or name.endswith((".mk", ".mak"))


class MakeBuild:
    name = "make"

    def __init__(self, folder: pathlib.Path):
        """`folder`: Candide's own, where the commands of the compiled files are kept."""
        self.folder = folder

    def folders(self) -> list[BuildFolder]:
        commands = self.folder / _COMMANDS
        return [BuildFolder(self.folder, self.name, commands if commands.is_file() else None, [])]


class MakeMessages:
    """What make prints, without where it goes; a compiler names a file from the folder that make was in."""

    def __init__(self, root: pathlib.Path):
        self._root = root
        self._folders = [root]
        self._said: list[tuple[pathlib.Path, list[str]]] = []
        self.compiled = False
        self.lines: list[str] = []
        self.printed: list[str] = []  # with where it goes

    def read(self, line: str) -> list[str]:
        self.printed.append(line)
        if move := MOVES.match(line):
            self._folders = [*self._folders, pathlib.Path(move["folder"])] if move["how"] == "Entering" else self._folders[:-1] or [self._root]
            return []
        if not self._said or self._said[-1][0] != self._folders[-1]:
            self._said.append((self._folders[-1], []))
        self._said[-1][1].append(line)
        self.lines.append(line)
        self.compiled = self.compiled or not _NOTHING_DONE.match(line)
        return [line]

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        return [fact for folder, lines in self._said for fact in build_diagnostics(lines, folder, self._root)]


class MakePlugin(ClangTidyCheck, StackDepth, ToolchainPlugin):
    title = "Make"

    def __init__(self, core):
        self._database = Database()
        self._made: dict[str, Made] = {}  # by path
        self._sources: dict[str, tuple[str, ...]] = {}  # of each
        self._entries: dict[tuple[str, str, str], dict] = {}  # by folder, file and what it gives
        self._making = threading.RLock()  # one make at a time
        self._looked = False
        self._read_as: dict[str, str] = {}  # each makefile, as it was when make was asked
        self._version = 0
        self._kept = _kept_for(core.workspace.root)
        super().__init__(core, MakeBuild(self._kept))

    def _commands(self):
        return {**super()._commands(), "wipe_rebuild": (self.wipe_rebuild, True), "configure": (self.configure, True), "reconfigure": (self.reconfigure, True),
                "outdated": (self.outdated, False), "check": (self.check, True), "stack": (self.stack, True)}

    @property
    def file(self) -> str:
        return makefile_of(self._root) or "Makefile"

    def _make(self) -> str:
        """GNU make where it has another name, on a BSD or on Windows."""
        return next((found for name in ("gmake", "make", "mingw32-make") if (found := programs.find(name, outside=[self._root]))), "make")

    def _matters(self, path: str) -> bool:
        return _is_a_makefile(path)

    # Asking make. A Makefile runs commands as it is read, so a changed one waits for the user: only the first look is Candide's own. And
    # make makes the files that its Makefile includes even to say what it would do: never beside a run, which makes them too

    def _ask(self) -> None:
        with self._making:
            first, self._looked = not self._looked, True
            if first and not self._read_kept():
                self._ask_make()  # it was never asked: the user trusts this folder

    def outdated(self) -> list[str]:
        """The makefiles that changed since make was asked what it would run: until it is again, the targets and the flags are the old ones."""
        asked = self._looked and makefile_of(self._root)  # before `configure` made one, there is nothing to ask
        return sorted(name for name, text in self._makefiles().items() if self._read_as.get(name) != text) if asked else []

    def _makefiles(self) -> dict[str, str]:
        """Those there are, with what tells whether they changed."""
        names = [name for name in (*self._database.files, *FILES, *_CONFIGURED_BY) if _is_a_makefile(name)]
        return {name: _digest(self._root / name) for name in there_in(self._root, names)}

    def reconfigure(self) -> RunResult:
        """Ask make again what it would run, after its Makefile changed. It builds nothing, but runs what the Makefile runs to be read."""
        self._check_trusted()
        with self._making:
            started = time.monotonic()
            self._ask_make()
        self._look_soon(0)
        return RunResult(f"make -n, in {self._root.name}", 0, False, time.monotonic() - started, 0, 0, ())

    def _ask_make(self) -> bool:
        """Whether it could tell all."""
        if not makefile_of(self._root):
            return False
        before = self._makefiles()  # what is written while make answers was not read
        code, lines = self._answered([self._make(), "--version"], _PLAIN)
        self._version = int(match[1]) if (match := re.match(r"GNU Make (\d+)", lines[0] if lines else "")) else 0
        code, lines = self._answered([self._make(), "-pRrq", ":"], _PLAIN)
        database = make_goals.database_of(lines)
        read = lambda name: self._core.runner.read_text(self._root / name) or ""  # noqa: E731
        if make_goals.is_of_automake(read(self.file)):
            database = database.for_people(read("Makefile.am"))
        plan = self._plan_of(database)
        self._add(plan, database, before)
        return not plan.is_cut

    def _plan(self) -> bool:
        """What a build would run now, added to what was known. Whether that is all: it may need a file that only a real run makes."""
        plan = self._plan_of(self._database)
        self._add(plan)
        return not plan.is_cut

    def _plan_of(self, database: Database) -> Planned:
        """Nothing of what is up to date, unless nothing is known. When nothing else runs."""
        plan = self._planned([])
        if not (plan.entries or self._entries) and not self._has_configure:  # built elsewhere: at most linked again, as `app` always is where it is app.exe
            whole = self._planned(["-B", *(word for file in database.files for word in ("-o", file))])
            return whole if whole.made or whole.entries else plan
        return plan

    @property
    def _has_configure(self) -> bool:
        """Its Makefile is made of others: asked to do everything, make would make it again."""
        return any((self._root / name).is_file() for name in _CONFIGURED_BY)

    def _planned(self, how: list[str]) -> Planned:
        code, lines = self._answered([self._make(), "-nwk", *how], _PLAIN)
        if code != 0 and not lines:
            _LOGGER.info("make does not say what it would run: code %s", code)
        return planned(lines, str(self._root))

    def _add(self, plan: Planned, database: Database | None = None, read: dict[str, str] | None = None) -> None:
        """`database`, when make was asked anew, with the makefiles as they were then."""
        self._made |= {made.path: made for made in plan.made}
        self._entries |= {(entry["directory"], entry["file"], entry["output"]): entry for entry in plan.entries}
        self._entries = {key: entry for key, entry in self._entries.items() if os.path.isfile(os.path.join(key[0], key[1]))}
        self._arrange()
        self._made = {path: made for path, made in self._made.items() if self._sources[path] or os.path.isfile(path)}
        if database is not None:  # after its programs: a model read before says nothing yet, not half of it
            self._database = database
            self._read_as = {**self._makefiles(), **(read or {})}
        self._kept.mkdir(parents=True, exist_ok=True)
        if self._entries:
            (self._kept / _COMMANDS).write_text(json.dumps(list(self._entries.values()), indent=1), encoding="utf-8")
        else:  # else the files that are gone would still be said compiled, here and when opened again
            (self._kept / _COMMANDS).unlink(missing_ok=True)
        known = {"version": self._version, **dataclasses.asdict(self._database), "read_as": self._read_as, "made": [dataclasses.asdict(made) for made in self._made.values()]}
        (self._kept / _KNOWN).write_text(json.dumps(known), encoding="utf-8")

    def _arrange(self) -> None:
        known = Planned(list(self._entries.values()), list(self._made.values()))
        self._sources = {made.path: known.sources_of(made) for made in known.made}
        self._tell_compilers()

    def _read_kept(self) -> bool:
        """What was known when the project was closed, and what the project has itself: bear, or its Makefile, wrote it. Whether make was asked once."""
        read = self._core.runner.read_text
        for file in (self._root / _COMMANDS, self._kept / _COMMANDS):
            for entry in _list_in(read(file)):
                if all(isinstance(entry.get(name), str) for name in ("directory", "file")):
                    self._entries[(entry["directory"], entry["file"], str(entry.get("output", "")))] = entry
        try:
            known = json.loads(read(self._kept / _KNOWN) or "")
            self._made = {one["path"]: Made(**{**one, "parts": tuple(one["parts"])}) for one in known["made"]}
            self._database = Database(tuple(Goal(**goal) for goal in known["goals"]), tuple(known["files"]), known["default"])
            self._version, self._read_as = known["version"], dict(known["read_as"])
        except (ValueError, KeyError, TypeError):
            return (self._kept / _KNOWN).exists()
        self._arrange()
        return True

    def _tell_compilers(self) -> None:
        """clangd may ask those of another processor where their headers are, when they are installed."""
        named = {os.path.basename(split_command(entry_words(entry))[0]) for entry in self._entries.values()}
        others = {name for name in named if is_compiler(name) and not _HOST.fullmatch(name.removesuffix(".exe"))}  # the project says these names
        found = {path for name in others if (path := programs.find(name, outside=[self._root])) and "," not in path}
        now = CompileCommands(self._kept, tuple(sorted(found)))
        self._core.post(lambda: setattr(self._core, "compile_commands", now))

    # What the window and the agents read

    def _read_tests(self) -> list[Test]:
        goal = self._test_goal
        return [] if goal is None else [Test(goal.name, (), *self._place_of(goal), typed=f"make {goal.name}")]

    @property
    def _test_goal(self) -> Goal | None:
        return make_goals.tests_of(self._database.goals)

    def _place_of(self, goal: Goal) -> tuple[str, int]:
        """The line of the target, above its first command."""
        file = next(iter(there_in(self._root, [goal.file or self.file])), goal.file or self.file)  # make says `makefile` where the disk takes it for `Makefile`
        text = self._core.runner.read_text(self._root / file) or ""
        rule = re.compile(rf"^{re.escape(goal.name)}(?:\s[^:=]*)?\s*::?(?!=)")
        found = next((number for number, line in enumerate(text.splitlines()) if rule.match(line)), max(0, goal.line - 1))
        return shown(self._root / file, self._root), found

    def _read_model(self, folder: pathlib.Path) -> BuildModel:
        made = list(self._made.values())
        goals = [self._goal(goal) for goal in self._database.goals if goal.name not in {one.name for one in made}]
        return BuildModel(
            folder, targets=(*map(self._target, made), *goals), tests=tuple(self._all_tests()), results=self._results.get(self._build.name, ()), printed_from=self._root,
        )

    def _target(self, made: Made) -> Target:
        path = pathlib.PurePath(made.path)
        name = shown(path, self._root)
        return Target(name, made.type, made.path, (made.path,), folder=str(self._root), declared=str(self._root / self.file), sources=self._sources.get(made.path, ()), part=vendored_part(name) or "")

    def _goal(self, goal: Goal) -> Target:
        path, line = self._place_of(goal)
        command = (self._make(), goal.name) if goal.name in _TALKS else ()
        return Target(goal.name, GOAL, goal.name, (), folder=str(self._root), command=command, declared=str(self._root / path), line=line)

    # Building

    def _argv(self, *words: str) -> list[str]:
        sync = ["-Otarget"] if self._version >= _GROUPS_OUTPUT else []  # else the errors of two files are mixed
        return [self._make(), f"-j{self._most_at_once or machine.processors()}", "-w", *sync, *words]

    def _said(self, argv: list[str]) -> str:
        """As the user would type it."""
        words = [word for word in argv[1:] if word not in ("-w", "-Otarget")]
        return " ".join(["make" if argv[0] == self._make() else shown(pathlib.PurePath(argv[0]), self._root), *words])

    def build(self) -> RunResult:
        """Build the project with make, after its `configure` when it was not run yet; the errors become facts."""
        return self._makes([], whole=True)

    def build_target(self, target: str) -> RunResult:
        """Build one program or library, or run one target of the Makefile. An agent's is a program or a library."""
        self._check_asked([target])
        made = next((one for one in list(self._made.values()) if shown(pathlib.PurePath(one.path), self._root) == target), None)
        if made is None:
            if target not in {goal.name for goal in self._database.goals}:
                raise ToolError(f"no target named {target!r}")
            return self._makes([target])
        inside = os.path.relpath(made.folder, self._root)
        return self._makes([*([] if inside == "." else ["-C", inside]), made.name])

    def _makes(self, words: list[str], whole: bool = False) -> RunResult:
        self._check_trusted()
        if not makefile_of(self._root) and ((set_up := self.configure()).exit_code != 0 or set_up.cancelled):
            return set_up
        result, lines = self._make_once(words, whole)
        if result.exit_code != 0 and not result.cancelled and waits_for_configure(self._root, lines):
            set_up = self.configure()
            result = self._make_once(words, whole)[0] if set_up.exit_code == 0 and not set_up.cancelled else set_up
        note = self._core.firmware.note(self._root) if self._core.firmware is not None and result.exit_code == 0 else ""
        return dataclasses.replace(result, note=", ".join(filter(None, [result.note, note])))

    def _make_once(self, words: list[str], whole: bool) -> tuple[RunResult, tuple[str, ...]]:
        """And what it printed."""
        messages = MakeMessages(self._root)
        with self._making:
            knows_all = self._ask_make() if self.outdated() else self._plan()  # before it is built: what is up to date says nothing
            tells = [] if knows_all else ["V=1"]  # by custom, each command is then printed in full
            result, ended = self._run(lambda _folder: self._argv(*words, *tells), messages, whole=whole)
            self._add(planned(messages.printed, str(self._root)))
        self._core.post(self._tell)
        return result, ended.lines if ended is not None else ()

    def configure(self) -> RunResult:
        """Run the project's `configure`, made first when a clone does not have it."""
        self._check_trusted()
        if not self._has_configure:
            raise ToolError("this project has no configure")
        if not _configure_of(self._root):
            own = next((name for name in _MAKERS if (self._root / name).is_file()), None)
            argv = ["sh", f"./{own}"] if own else [programs.find("autoreconf", outside=[self._root]) or "autoreconf", "-i"]
            with self._making:
                made = self._plain_run(argv, {"NOCONFIGURE": "1"})[0]
            if made.exit_code != 0 or made.cancelled:
                return made
        with self._making:
            result = self._plain_run(["sh", f"./{_configure_of(self._root) or CONFIGURE}"], {})[0]  # by its whole path, it would think that it builds elsewhere than in its sources
            if result.exit_code == 0:
                self._ask_make()
        self._core.post(self._tell)
        return result

    def wipe_rebuild(self) -> RunResult:
        """Delete what was built, with the Makefile's `clean`, then build all of it."""
        self._check_trusted()
        if _CLEAN not in {goal.name for goal in self._database.goals}:
            raise ToolError(f"the {self.file} has no target named {_CLEAN}")
        with self._making:
            wiped = self._plain_run([self._make(), _CLEAN], {})[0]
        return wiped if wiped.exit_code != 0 or wiped.cancelled else self.build()

    # Testing

    def test(self, names: list[str] | None = None) -> RunResult:
        """Run the project's tests: `make check` or `make test`. Their results become facts, those that the output names one by one."""
        return self._test(names or [])

    def _test(self, names: list[str]) -> RunResult:
        """All of them each time: make has no name for one."""
        self._check_trusted()
        if (goal := self._test_goal) is None:
            if not (self._root / self.file).is_file():
                raise ToolError(f"there is no {self.file} yet: the first build makes it, with {CONFIGURE}")
            raise ToolError(f"the {self.file} has no target named check or test")
        messages = MakeMessages(self._root)
        with self._making:
            result = self._run(lambda _folder: self._argv(goal.name), messages, env=OWN_COLOURS)[0]
        if result.cancelled or result.errors and not make_goals.tests_said(messages.lines):
            return result
        return self._keep_results(self._results_of(goal, result, messages.lines), [result], True)

    def _results_of(self, goal: Goal, result: RunResult, lines: list[str]) -> tuple[TestResult, ...]:
        said = [
            TestResult(one.name, one.result, 0.0, one.message, one.message, failed_at=self._own_place(one.place))
            for one in make_goals.tests_said(lines)
        ]
        names_the_failure = any(one.result in ("FAIL", "ERROR", "UNEXPECTEDPASS") for one in said)
        if said and (result.exit_code == 0 or names_the_failure):
            return tuple(said)
        ended = TestResult(goal.name, "OK" if result.exit_code == 0 else "FAIL", result.seconds, "" if result.exit_code == 0 else "\n".join(lines)[-MAX_OUTPUT_CHARS:])
        return (*said, ended)

    def _own_place(self, place: tuple[str, int] | None) -> tuple[str, int] | None:
        if place is None:
            return None
        path = shown(self._root / place[0], self._root)
        return (path, place[1]) if path in self._core.workspace.files() else None


def _list_in(text: str | None) -> list[dict]:
    try:
        found = json.loads(text or "[]")
    except (ValueError, RecursionError):
        return []
    return [one for one in found if isinstance(one, dict)] if isinstance(found, list) else []


def is_make_project(root: pathlib.Path, files: Iterable[str]) -> bool:
    """One of C or C++ that make alone builds."""
    if any((root / other).is_file() for other in _BUILT_BY_OTHERS):
        return False
    if not makefile_of(root) and not any((root / name).is_file() for name in _CONFIGURED_BY):
        return False
    return any(pathlib.PurePath(path).suffix.lower() in CPP_SUFFIXES and not is_vendored(path) for path in files)


def is_mostly_c(root: pathlib.Path, files: Iterable[str], others: tuple[str, ...]) -> bool:
    """One that make builds, and in which a module of another language in a folder below, whose files end with `others`, is but a part."""
    files = [path for path in files if not is_vendored(path)]
    of_c = sum(pathlib.PurePath(path).suffix.lower() in CPP_SUFFIXES for path in files)
    return of_c > sum(path.endswith(others) for path in files) and is_make_project(root, files)


def _is_project(core) -> bool | None:
    return not built_before(core, "make") and is_make_project(core.workspace.root, core.own_files()) or None


activate = ByFiles(_is_project, lambda core, _wanted: MakePlugin(core).stop, ())
