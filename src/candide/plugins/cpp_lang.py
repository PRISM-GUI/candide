"""C and C++: clangd, with the active build folder's compile_commands.json, and the assembly of a file's lines."""

from __future__ import annotations

import dataclasses
import hashlib
import pathlib
import re
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING

from candide.core import clang_tidy, setup, struct_layout, tools
from candide.core.build_system import OF_C, build_system
from candide.core.core import Core
from candide.core.files import read_regular
from candide.core.manual_pages import manual_page
from candide.core.output import OutputEvent
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder
from candide.lsp.file_names import as_a_server_names
from candide.plugins import clang_tidy_check, esp_idf
from candide.plugins.assembly import Assembler
from candide.plugins.binary_sizes import BinarySizes
from candide.plugins.build_compilers import for_another_machine
from candide.plugins.compile_commands import FileCommands, commands_file
from candide.plugins.lsp_language import LspLanguage, Spec

if TYPE_CHECKING:
    from candide.core.documents import Document
    from candide.lsp.session import Diagnostic, LspSession

_COMMANDS = "compilationDatabaseChanges"  # clangd's own: https://clangd.llvm.org/extensions#compilation-commands

# Of the command that compiles the file, on its first line: options of GCC or of another version, which clangd does not
# know. The compiler that builds the project is the one to say whether they are right.
_UNUSED_INCLUDES, _MOST_SETTINGS = b"UnusedIncludes", 100_000
_OF_THE_COMMAND = ("drv_unknown_argument", "drv_unsupported_opt", "-Wunknown-warning-option", "-Wunused-command-line-argument")
_NO_HEADER, _LACKS_ONE = "pp_file_not_found", "' file not found"  # the second in a header that is there


class CppLanguage(LspLanguage):
    def __init__(self, core: Core, spec: Spec):
        self._commands = FileCommands(core, self._tell_commands, partial(_compilers, core))
        self._told: LspSession | None = None  # the newest session, also while it starts
        super().__init__(core, spec)
        self._unsubscribe_output = core.output.observe(self._ran)

    def stop(self) -> None:
        self._unsubscribe_output()
        self._commands.stop()
        super().stop()

    def _ran(self, event: OutputEvent) -> None:
        """Any thread. A build may have made the headers that were missing."""
        if event.kind != "finish" or event.channel != "build" or self._running is None:
            return
        for path in list(self._open):
            said = (fact for fact in self._core.facts.of(path, "diagnostic") if fact.source == self._spec.source)
            if any(_is_no_header((fact.data or {}).get("code"), fact.message) for fact in said):
                self._running.read_again(path)

    def _document_event(self, event: str, document: Document | None) -> None:
        if document is not None and document.language == self._spec.language and self._core.documents.is_file(document.path):
            if event == "open":
                self._commands.opened(document.path)  # before the server reads it
            elif event == "close":
                self._commands.closed(document.path)
        super()._document_event(event, document)

    def _start_session(self) -> LspSession | None:
        session = super()._start_session()
        if session is not None:
            self._told = session
            self._tell_commands(self._commands.of_open())
        return session

    def _told_now(self) -> tuple[list[str], dict] | None:
        told = super()._told_now()
        if told is None or not any(map(esp_idf.makes_for_its_chips, _compilers(self._core))):
            return told
        (program, *arguments), settings = told
        if not pathlib.PurePath(program).name.startswith("clangd"):
            return told
        return [esp_idf.clangd(esp_idf.find()) or program, *arguments], settings

    def _read_of_build(self) -> str:
        """clangd looks at the commands again only when a file is edited."""
        return hashlib.sha256((self._core.runner.read_text(commands_file(self._core)) or "").encode()).hexdigest()

    def _tell_commands(self, commands: dict[str, dict]) -> None:
        if commands and self._told is not None:
            self._told.configure({_COMMANDS: {as_a_server_names(path): command for path, command in commands.items()}})

    def _publish_diagnostics(self, path: str, version: int | None, items: list[Diagnostic]) -> None:
        said = [item for item in items if not item.code.startswith(_OF_THE_COMMAND)]
        if not commands_file(self._core).is_file():
            said = _without_what_follows(said)
        super()._publish_diagnostics(path, version, said if self._wants_exact_includes() else [_as_advice(item) for item in said])

    def _wants_exact_includes(self) -> bool:
        """The project has clangd look at them, by its own settings."""
        try:
            settings = read_regular(self._core.workspace.root / ".clangd", _MOST_SETTINGS, allow_symlink=False)
        except (OSError, ValueError):
            return False
        return _UNUSED_INCLUDES in settings


def _is_no_header(code: str | None, message: str) -> bool:
    return code == _NO_HEADER or _LACKS_ONE in message


def _without_what_follows(items: list[Diagnostic]) -> list[Diagnostic]:
    """Of a file read without its build's command, the headers not found alone: the twenty errors that come of them are not of the file."""
    return [item for item in items if _is_no_header(item.code, item.message)] or items


def _as_advice(item: Diagnostic) -> Diagnostic:
    """A header that brings others, as Arduino's or an SDK's, is no mistake: clangd says so of each by default."""
    return dataclasses.replace(item, severity="hint") if item.code == "unused-includes" else item


def _arguments(core: Core, folder: BuildFolder | None) -> list[str]:
    if folder is None:
        said = core.compile_commands
        return [] if said is None else _told(said.folder, said.compilers)
    if folder.compile_commands is None:  # Cargo writes none
        return []
    return _told(folder.path, _compilers(core))


_PATTERN = re.compile(r"[,*?\[\]{}]")


def _compilers(core: Core) -> Sequence[str]:
    """Those of another processor, which may be run."""
    folder = core.workspace.active_build
    if folder is None:
        return core.compile_commands.compilers if core.compile_commands is not None else []
    if core.firmware is not None:
        return core.firmware.compilers(folder.path)
    if core.compile_commands is not None and core.compile_commands.folder == folder.path:
        return core.compile_commands.compilers
    return for_another_machine(folder.path, core.runner.read_text) if Trust().trusts(core.workspace.root) else []


def _told(folder: pathlib.Path, compilers: Sequence[str]) -> list[str]:
    """clangd asks these compilers where their headers are: it does not know those of another processor. It reads the list as
    patterns between commas: a name that has some would allow others."""
    compilers = [each for each in compilers if not _PATTERN.search(each)]
    return [f"--compile-commands-dir={folder}", *([f"--query-driver={','.join(compilers)}"] if compilers else [])]


def activate(core: Core):
    plugin = CppLanguage(core, Spec("cpp", arguments=partial(_arguments, core)))
    core.assembler = Assembler(core)
    BinarySizes(core)
    core.commands.command("cpp.install_clang_tidy", mutating=True)(install_clang_tidy)

    @core.commands.command("cpp.manual_page")
    def _manual_page(name: str) -> str:
        """What `man` says of a function of the C library or of the system, on this computer."""
        return manual_page(name, core.workspace.root)

    @core.commands.command("cpp.structure_layout")
    def _structure_layout(path: str, line: int) -> str:
        """How the C or C++ structure round the 1-based `line` of `path` lies in memory: its size, where each field starts, the bytes lost
        between two, and the size it would have with the most aligned fields first."""
        try:
            return struct_layout.as_text(struct_layout.layout_at(core.code_model, path, line - 1))
        except (struct_layout.NoLayout, TimeoutError) as error:
            return f"unavailable: {error or 'the language server did not answer'}"

    @core.commands.command("cpp.fix_check", mutating=True)
    def _fix_check(path: str, line: int, check: str = "", all_like_it: bool = False) -> str:
        """Make the change clang-tidy itself proposes for the problem it found at the 1-based `line` of `path`, or with all_like_it
        for every problem of `check` in the project: the one Build > Check the Code put in Problems."""
        return clang_tidy_check.fix_check(core, path, line, check, all_like_it)

    core.tool_checks.append(partial(_tool_checks, core))
    return plugin.stop


def install_clang_tidy() -> str:
    """Install clang-tidy, which looks for mistakes in C and C++, among Candide's own tools."""
    tools.install(clang_tidy.NAME)
    return "clang-tidy is installed"


def _tool_checks(core: Core) -> list[setup.Check]:
    if build_system(core) not in OF_C:
        return []
    found = clang_tidy.program(core.workspace.root) or ""
    return [setup.Check("clang-tidy", "Looks for likely mistakes in C and C++", found, fix=setup.OwnCommand("cpp.install_clang_tidy"))]
