"""Completion in the agent's prompt: /commands of the agent, @files and #symbols of the
project, and #numbers of its GitHub issues and pull requests. It completes the word at the caret."""

from __future__ import annotations

import functools
import re
from collections.abc import Callable
from dataclasses import dataclass

import prism

from candide.agents.events import Command
from candide.core.code_model import Symbol
from candide.ui.quick_open import moved, rank
from candide.ui.symbols import symbol_label

_LIMIT = 8
_DESCRIPTION = 70
_TITLES = 3  # issues found by a word of their title, under the symbols of that name


@dataclass(frozen=True)
class Match:
    label: str
    text: str  # replaces the word


def last_word(prompt: str) -> str:
    """The word being typed, `prompt` ending at the caret: "" after a space."""
    return re.search(r"\S*$", prompt).group()


def completed(prompt: str, caret: int, match: Match) -> tuple[str, int]:
    """The prompt with the word at the caret replaced, and the caret after it."""
    before, after = prompt[:caret], prompt[caret:]
    before = before[: len(before) - len(last_word(before))] + match.text + " "
    return before + re.sub(r"^\S*\s?", "", after), len(before)


def command_matches(commands: tuple[Command, ...], word: str) -> list[Match]:
    by_name = {command.name: command for command in commands}
    return [_command_match(by_name[name]) for name in rank(list(by_name), word[1:], limit=_LIMIT)]


def _command_match(command: Command) -> Match:
    return Match(f"/{command.name}  {_short(command.description)}", f"/{command.name}")


def file_matches(paths: list[str]) -> list[Match]:
    return [Match(path, f"@{path}") for path in paths]


def symbol_matches(symbols: list[Symbol]) -> list[Match]:
    return [
        Match(
            symbol_label(symbol, True),
            f"`{symbol.name}` ({symbol.location.path}:{symbol.location.range.start.line + 1})",
        )
        for symbol in symbols[:_LIMIT]
    ]


def issue_matches(titles: dict[int, str], word: str) -> list[Match]:
    """The issues and pull requests whose number starts like `word`, or whose title holds it. Only
    the number goes in the prompt: anyone can write a title."""
    if word.isdecimal():
        found = [number for number in sorted(titles) if str(number).startswith(word)][:_LIMIT]
    else:
        found = [number for number in sorted(titles, reverse=True) if word.lower() in titles[number].lower()][:_TITLES]
    return [Match(f"#{number}  {_short(titles[number])}", f"#{number}") for number in found]


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= _DESCRIPTION else line[: _DESCRIPTION - 1] + "\u2026"


def mentioned(prompt: str, files: list[str]) -> list[str]:
    """The project's files the prompt names with an @."""
    return [
        path
        for path in files
        if f"@{path}" in prompt and re.search(re.escape(f"@{path}") + r"(?![\w/-]|\.\w)", prompt)
    ]


class PromptCompletion:
    """Held by the Agents panel; the window `w` has the prompt, and the matches are lines under it: a list would take
    its share of the panel for a match or two. The keys move the one Enter takes, marked so."""

    def __init__(
        self, window, commands: Callable[[], tuple[Command, ...]], issues: Callable[[], dict[int, str]]
    ):
        """`issues`: the titles of the project's GitHub issues and pull requests, by number."""
        self.w = window
        self._commands, self._issues = commands, issues
        self._matches: list[Match] = []
        self._selected: int | None = None
        self._places = window.new_field(prism.list_field([]), "ag_match_places")
        self._lines: list = []
        self._caret = ("", 0)  # the text it was last told for, and where it is in it
        window.ag_prompt.on_caret(lambda text, caret: setattr(self, "_caret", (text, caret)))
        window.ag_prompt.observe(self._typed)
        window.ag_prompt.on_key(self._key)

    def accept(self) -> bool:
        """Enter: completes with the selected match; False when there is none to complete with."""
        index = self._selected
        if not self._matches or index is None:
            return False
        return self._fill(index)

    def insert(self, text: str) -> None:
        """Puts `text` at the prompt's caret, as a word of its own, and the caret after it."""
        prompt = self.w.ag_prompt.value
        caret = self._caret_in(prompt)
        if last_word(prompt[:caret]):
            text = " " + text
        self._set(prompt[:caret] + text + prompt[caret:], caret + len(text))

    def _set(self, text: str, caret: int) -> None:
        self._caret = (text, caret)
        self.w.ag_prompt.set_text(text, caret)

    def _caret_in(self, prompt: str) -> int:
        text, caret = self._caret
        return caret if text == prompt else len(prompt)  # set by the program: at its end

    def _typed(self, prompt: str) -> None:
        before = prompt[: self._caret_in(prompt)]
        word = last_word(before)
        if word.startswith("/") and word == before:
            matches = command_matches(self._commands(), word)
            self._show([] if any(match.text == word for match in matches) else matches, first=True)
        elif word.startswith("@"):
            if word == "@":
                self.w._quick.files.look(lambda: None)
            is_whole = word[1:] in self.w.core.workspace.files()
            self._show([] if is_whole else file_matches(self.w._quick.files.ranked(word[1:], self.w._recent, _LIMIT)), first=True)
        elif word.startswith("#") and word[1:].isdecimal():
            self._show(issue_matches(self._issues(), word[1:]))  # none selected, as for symbols
        elif word.startswith("#") and len(word) > 1:
            self._ask_symbols(prompt, word[1:])
        else:
            self._show([])

    def _ask_symbols(self, prompt: str, name: str) -> None:
        future = self.w.core.code_model.workspace_symbols_async(name)
        future.add_done_callback(
            lambda done: self.w._post(functools.partial(self._symbols_found, prompt, done))
        )

    def _symbols_found(self, prompt: str, future) -> None:
        if self.w.ag_prompt.value != prompt:
            return  # typed on: a newer question is on its way
        failed = future.cancelled() or future.exception() is not None
        symbols = [] if failed else symbol_matches(future.result() or [])
        # none selected: Enter still sends a prompt that ends with a "#word"
        word = last_word(prompt[: self._caret_in(prompt)])
        self._show(symbols + issue_matches(self._issues(), word[1:]))

    def _show(self, matches: list[Match], *, first: bool = False) -> None:
        self._matches = matches
        self.w.ag_matches_show.value = bool(matches)
        for at, match in enumerate(matches):
            self._line(at).text = match.label
        if len(self._places.to_list()) != len(matches):
            self._places.replace_all([str(at) for at in range(len(matches))])
        self._select(0 if matches and first else None)

    def shown(self) -> list[str]:
        """The matches offered, the one Enter takes marked with "> "."""
        return [("> " if at == self._selected else "") + match.label for at, match in enumerate(self._matches)]

    def build(self, vb) -> None:
        vb.each(self._places, lambda part, at: part.widget(self._lines[int(at)]))

    def _line(self, at: int):
        if at == len(self._lines):
            line = self.w.new_field(prism.command_link(""), f"ag_match_{at}")
            line.observe(lambda _clicks: self._fill(at))
            self._lines.append(line)
        return self._lines[at]

    def _select(self, row: int | None) -> None:
        self._selected = row
        for at, line in enumerate(self._lines):
            line.note = "Enter" if at == row else ""

    def _key(self, key: str) -> bool:
        row = moved(self._selected, key, len(self._matches))
        if row is not None:
            self._select(row)
        return row is not None

    def _fill(self, index: int) -> bool:
        if index >= len(self._matches):
            return False
        prompt = self.w.ag_prompt.value
        self._set(*completed(prompt, self._caret_in(prompt), self._matches[index]))
        return True
