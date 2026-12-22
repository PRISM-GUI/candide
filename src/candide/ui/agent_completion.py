"""Completion in the agent's prompt: /commands of the agent, @files and #symbols of the project.

simplify: completes the last word of the prompt, since a text field does not tell where its caret
is; a caret position in PRISM's text field would let it complete in the middle."""

from __future__ import annotations

import functools
import re
from collections.abc import Callable
from dataclasses import dataclass

from candide.agents.events import Command
from candide.core.code_model import Symbol
from candide.ui.quick_open import moved, rank
from candide.ui.symbols import symbol_label

_LIMIT = 8
_DESCRIPTION = 70


@dataclass(frozen=True)
class Match:
    label: str
    text: str  # replaces the word


def last_word(prompt: str) -> str:
    """The word being typed: "" after a space."""
    return re.search(r"\S*$", prompt).group()


def completed(prompt: str, match: Match) -> str:
    return prompt[: len(prompt) - len(last_word(prompt))] + match.text + " "


def command_matches(commands: tuple[Command, ...], word: str) -> list[Match]:
    by_name = {command.name: command for command in commands}
    return [_command_match(by_name[name]) for name in rank(list(by_name), word[1:], limit=_LIMIT)]


def _command_match(command: Command) -> Match:
    about = " ".join(command.description.split())
    if len(about) > _DESCRIPTION:
        about = about[: _DESCRIPTION - 1] + "\u2026"
    return Match(f"/{command.name}  {about}", f"/{command.name}")


def file_matches(files: list[str], word: str, recent: list[str]) -> list[Match]:
    return [Match(path, f"@{path}") for path in rank(files, word[1:], recent, limit=_LIMIT)]


def symbol_matches(symbols: list[Symbol]) -> list[Match]:
    return [
        Match(
            symbol_label(symbol, True),
            f"`{symbol.name}` ({symbol.location.path}:{symbol.location.range.start.line + 1})",
        )
        for symbol in symbols[:_LIMIT]
    ]


def mentioned(prompt: str, files: list[str]) -> list[str]:
    """The project's files the prompt names with an @."""
    return [
        path
        for path in files
        if f"@{path}" in prompt and re.search(re.escape(f"@{path}") + r"(?![\w/-]|\.\w)", prompt)
    ]


class PromptCompletion:
    """Held by the Agents panel; the window `w` has the prompt and the list under it."""

    def __init__(self, window, commands: Callable[[], tuple[Command, ...]]):
        self.w = window
        self._commands = commands
        self._matches: list[Match] = []
        self._moving = False
        window.ag_prompt.observe(self._typed)
        window.ag_prompt.on_key(self._key)
        window.ag_matches.observe_selected(self._clicked)

    def accept(self) -> bool:
        """Enter: completes with the selected match; False when there is none to complete with."""
        index = self.w.ag_matches.selected
        if not self._matches or index is None:
            return False
        return self._fill(index)

    def _typed(self, prompt: str) -> None:
        word = last_word(prompt)
        if word.startswith("/") and word == prompt:
            matches = command_matches(self._commands(), word)
            self._show([] if any(match.text == word for match in matches) else matches, first=True)
        elif word.startswith("@"):
            files = self.w.core.workspace.files()
            self._show([] if word[1:] in files else file_matches(files, word, self.w._recent), first=True)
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
        # none selected: Enter still sends a prompt that ends with "issue #12"
        self._show([] if failed else symbol_matches(future.result() or []))

    def _show(self, matches: list[Match], *, first: bool = False) -> None:
        self._matches = matches
        self.w.ag_matches_show.value = bool(matches)
        self.w.ag_matches.replace_all([match.label for match in matches])
        if matches and first:
            self._select(0)

    def _select(self, row: int) -> None:
        self._moving = True  # the list reports this at once; only a click completes
        try:
            self.w.ag_matches.selected = row
        finally:
            self._moving = False

    def _key(self, key: str) -> bool:
        row = moved(self.w.ag_matches.selected, key, len(self._matches))
        if row is not None:
            self._select(row)
        return row is not None

    def _clicked(self, index: int | None) -> None:
        if not self._moving and index is not None:
            self._fill(index)

    def _fill(self, index: int) -> bool:
        if index >= len(self._matches):
            return False
        self.w.ag_prompt.value = completed(self.w.ag_prompt.value, self._matches[index])
        return True
