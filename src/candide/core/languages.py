import dataclasses
import fnmatch
import pathlib
import sys
from collections.abc import Collection
from dataclasses import dataclass, field

from candide.core import released
from candide.core.extensions import files_of, is_own, read_all

FOLDER = "languages"


@dataclass(frozen=True)
class Server:
    name: str
    command: list[str]
    settings: dict = field(default_factory=dict)
    untrusted: dict = field(default_factory=dict)  # settings more, in a folder the user does not trust
    install: str | None = None  # a bare pip project name that installs the server's program
    npm: list[str] = field(default_factory=list)  # the packages npm installs for it, when pip has none
    release: dict[str, str] = field(default_factory=dict)  # where its maker publishes it for each system: see candide.core.released
    get: str = ""  # for one Candide does not install: the command the user runs in a terminal, or its page
    # It runs what the project brings or names, or asks the network what its files say. Each program without it has its
    # reason in tests/core/test_language_trust.py.
    trusted_only: bool = False
    cannot: list[str] = field(default_factory=list)  # LSP methods that make it end, whatever it says of itself: never sent

    @property
    def installable(self) -> bool:
        return bool(self.install or self.npm or released.archive_for(self.release))


@dataclass(frozen=True)
class Formatter:
    """A program that reads a file's text and writes it formatted. "{path}" in the command is the file's path, for
    the project's own rules; "{text}" a copy of the text in a file, for one that does not read its standard input. An empty command: the language server formats. `imports` is the same for what only puts
    the imports in order; empty: the language server does. `lines` is added to the command to format only some, from
    "{first}" to "{last}" ("{after}": the one after it); empty: it cannot."""

    name: str
    command: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    install: str | None = None  # a bare pip project name that installs the program
    npm: list[str] = field(default_factory=list)  # as a Server's
    release: dict[str, str] = field(default_factory=dict)  # as a Server's
    get: str = ""  # as a Server's
    trusted_only: bool = False  # as a Server's

    @property
    def installable(self) -> bool:
        return bool(self.install or self.npm or released.archive_for(self.release))


@dataclass(frozen=True)
class Debugger:
    """A Debug Adapter Protocol adapter. `{python}` in the command is a Python that has the
    adapter's module, `{node}` the node Candide brings, `{downloaded}` the program of `download`, `{port}` where Candide listens
    for an adapter that calls it back, `{server}` where the adapter is to listen (candide.dap); the launch arguments take
    "{path}", "{root}", "{exe}", "{build}", "{node}" (the project's) and "{project_python}" (see candide.core.debug_adapters)."""

    name: str
    command: list[str]
    launch: dict
    install: str | None = None  # a bare pip project name (also its module) that installs the adapter
    # Else an archive of one folder, named as the adapter: `url`, `size`, `sha256`, and `program`, its file in that folder.
    download: dict = field(default_factory=dict)
    attach: dict = field(default_factory=dict)  # how it joins a program that runs: a value "{pid}" is its number; empty: it cannot
    in_terminal: dict | None = None  # what the launch says more to have the program in a terminal; None: it cannot
    helper: str = ""  # "python", "gdb" or "lldb": its console runs Python, which can write a large value to a file (candide.debug_helper)
    needs: str = ""  # another program, which `command` only starts
    # What the adapter does not know the language calls as a program goes wrong: its reason to stop, to the `label` of the box and the `function`.
    stops: dict[str, dict[str, str]] = field(default_factory=dict)
    views: str = ""  # "rustc": the compiler that brings what shows its types in lldb

    @property
    def installable(self) -> bool:
        return bool(self.install or self.download)


@dataclass(frozen=True)
class Language:
    name: str
    patterns: list[str]
    highlight: str = ""  # empty: what the file's name says
    display: str = ""
    servers: list[Server] = field(default_factory=list)  # the first one is the default
    formatters: list[Formatter] = field(default_factory=list)  # the first one found is the default
    debuggers: list[Debugger] = field(default_factory=list)  # the first one found is used
    # The command that runs a file, "{python}", "{node}" and "{path}" filled in; empty: none to run.
    run: list[str] = field(default_factory=list)
    # What makes a program of one file alone, where no build system does: "{path}", "{exe}" (the program) and "{made}" (a
    # folder for what else the compiler leaves) filled in; empty: such a file does not run.
    compile: list[str] = field(default_factory=list)
    # Beside the code (settings, build files): nobody is told that its server is missing, and no search starts it.
    aside: bool = False
    members: list[str] = field(default_factory=list)  # what is written before a member's name: the completions open after it
    ids: dict[str, str] = field(default_factory=dict)  # what the protocol calls the files of a pattern, when not `name`

    @property
    def display_name(self) -> str:
        return self.display or self.name.capitalize()

    def id_of(self, path: str) -> str:
        """What the language server protocol calls this file's language."""
        name = pathlib.PurePath(path).name
        return next((id for pattern, id in self.ids.items() if fnmatch.fnmatch(name, pattern)), self.name)


def _is_gdb_on_a_mac(debugger: Debugger) -> bool:
    """gdb starts no program of a Mac with an Apple processor: it reads the program, and stops nowhere. For a board it is another one (plugins.mcu_debug).
    https://sourceware.org/pipermail/gdb/2023-November/050996.html"""
    return sys.platform == "darwin" and debugger.helper == "gdb"


def _language(name: str, data: dict) -> Language:
    data = {"name": name, **data}
    servers = [Server(**entry) for entry in data.pop("servers", [])]
    debuggers = [each for each in (Debugger(**entry) for entry in data.pop("debuggers", [])) if not _is_gdb_on_a_mac(each)]
    formatters = [Formatter(**entry) for entry in data.pop("formatters", [])]
    return Language(**data, servers=servers, formatters=formatters, debuggers=debuggers)


def _careful(language: Language) -> Language:
    """Nobody checked what the programs of a user's own language do in a folder that is not trusted: they wait until it is."""
    waiting = {part: [dataclasses.replace(each, trusted_only=True) for each in getattr(language, part)] for part in ("servers", "formatters")}
    return dataclasses.replace(language, **waiting)


class Languages:
    wrong: list[tuple[str, str]] = []  # the files of the user that cannot be used, each with why

    def __init__(self, languages: list[Language]):
        self._languages = languages
        self.primary: tuple[str, ...] = ()  # those the settings count as code, though they are beside it in most projects

    def count_as_code(self, names: Collection[str]) -> None:
        self.primary = tuple(language.name for language in self._languages if language.aside and language.name in names)
        self._languages = [dataclasses.replace(each, aside=False) if each.name in self.primary else each for each in self._languages]

    @classmethod
    def load_builtin(cls) -> "Languages":
        """And the user's own; those first, for a pattern that one of ours has too."""
        found, wrong = read_all(FOLDER, _language)
        files = files_of(FOLDER)
        in_order = sorted(found, key=lambda name: (not is_own(FOLDER, files[name]), name))
        made = cls([found[name] if not is_own(FOLDER, files[name]) else _careful(found[name]) for name in in_order])
        made.wrong = wrong
        return made

    def for_path(self, path: str) -> Language | None:
        name = pathlib.Path(path).name
        return next(
            (
                language
                for language in self._languages
                if any(fnmatch.fnmatch(name, pattern) for pattern in language.patterns)
            ),
            None,
        )

    def code_for_path(self, path: str) -> Language | None:
        """The same, none for what is only beside the code."""
        language = self.for_path(path)
        return None if language is None or language.aside else language

    def all(self) -> list[Language]:
        return list(self._languages)

    def get(self, name: str) -> Language | None:
        return next(
            (language for language in self._languages if language.name == name), None
        )
