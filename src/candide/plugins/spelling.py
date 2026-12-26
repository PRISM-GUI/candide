"""Misspelt words in the project's files and in what is typed."""

from __future__ import annotations

from candide.core import setup, spelling, tools
from candide.core.core import Core
from candide.core.spelling import Misspelt, NoProgram, RightWords

_NONE = "typos, which finds misspelt words, is not installed: File > Set Up Tools has it"


class SpellingPlugin:
    def __init__(self, core: Core):
        self._core = core
        self._right = RightWords(core.persist_dir / "words.txt" if core.persist_dir is not None else None)
        for name, function, mutating in (
            ("spelling.check", self.check, False),
            ("spelling.accept", self.accept, True),
            ("spelling.install", self.install, True),
        ):
            core.commands.command(name, mutating=mutating)(function)
        core.tool_checks.append(self._tool_checks)

    @property
    def is_there(self) -> bool:
        return spelling.program(self._core.workspace.root) is not None

    def of_text(self, text: str) -> list[Misspelt]:
        return self._right.among(spelling.in_text(self._program(), self._core.workspace.root, text))

    def of_project(self) -> dict[str, list[Misspelt]]:
        found = spelling.in_project(self._program(), self._core.workspace.root)
        return {path: words for path, all_words in found.items() if (words := self._right.among(all_words))}

    def still_wrong(self, found: list[Misspelt]) -> list[Misspelt]:
        return self._right.among(found)

    def check(self) -> list[str]:
        """The misspelt words of the project's files, as `path:line: word -> what it may be`. Names can be among them."""
        return [f"{path}:{each.line + 1}: {each.word} -> {', '.join(each.instead) or 'not a word here'}" for path, words in self.of_project().items() for each in words]

    def accept(self, word: str) -> str:
        """Keep a word as right in this project: it is not said to be misspelt any more."""
        self._right.accept(word)
        return f"{word} is right in this project"

    def install(self) -> str:
        """Install typos, which finds misspelt words, among Candide's own tools."""
        tools.install(spelling.NAME)
        return "typos is installed"

    def _program(self) -> str:
        if (found := spelling.program(self._core.workspace.root)) is None:
            raise NoProgram(_NONE)
        return found

    def _tool_checks(self) -> list[setup.Check]:
        """Nobody is told to install it for a project; only who asks for the underlines."""
        found = spelling.program(self._core.workspace.root) or ""
        if not found and not self._core.settings.current.spelling:
            return []
        return [setup.Check("typos", "Finds misspelt words, in code too", found, fix=setup.OwnCommand("spelling.install"))]


def activate(core: Core) -> None:
    core.spelling = SpellingPlugin(core)
