"""The agent sessions this folder had, so one can be continued after Candide closed. Only what
finds a conversation again is kept here: the agent stores the conversation, and replays it."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pydantic

from candide.core.files import read_regular, write_atomic

_LOGGER = logging.getLogger(__name__)
_KEPT = 30
_MAX_BYTES = 4 * 1024 * 1024
_TITLE_LENGTH = 60


@dataclass(frozen=True)
class Past:
    agent: str
    conversation: str  # the agent's own id for it
    place: str
    worktree: str  # its name; "" for a folder session
    title: str
    when: float


_FILE = pydantic.TypeAdapter(list[Past])


def title_of(prompt: str) -> str:
    line = next((line.strip() for line in prompt.splitlines() if line.strip()), "")
    return line if len(line) <= _TITLE_LENGTH else line[: _TITLE_LENGTH - 1] + "\u2026"


class History:
    """Newest first. `file` None keeps nothing between runs. Any thread may call."""

    def __init__(self, file: Path | None, read: Callable[[str], str] = str):
        """`read`: what the user wrote of a prompt."""
        self._file, self._read = file, read
        self._lock = threading.Lock()
        self._entries = _read(file)

    def entries(self) -> list[Past]:
        with self._lock:
            return list(self._entries)

    def prompted(self, agent: str, conversation: str, place: str, worktree: str, prompt: str) -> None:
        """The conversation goes first; its title stays its first prompt."""
        with self._lock:
            known = next((past for past in self._entries if past.conversation == conversation), None)
            now = time.time()
            past = replace(known, when=now) if known else Past(agent, conversation, place, worktree, title_of(self._read(prompt) or prompt), now)
            others = [entry for entry in self._entries if entry.conversation != conversation]
            self._save([past, *others][:_KEPT])

    def forget_worktree(self, name: str) -> None:
        with self._lock:
            kept = [entry for entry in self._entries if entry.worktree != name]
            if kept != self._entries:
                self._save(kept)

    def _save(self, entries: list[Past]) -> None:
        self._entries = entries
        if self._file is None:
            return
        try:
            write_atomic(self._file, _FILE.dump_json(entries, indent=1).decode())
        except OSError as error:
            _LOGGER.warning("agent sessions not saved: %s", error)


def _read(file: Path | None) -> list[Past]:
    if file is None or file.is_symlink():
        return []
    try:
        return _FILE.validate_json(read_regular(file, _MAX_BYTES, allow_symlink=False))[:_KEPT]
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        _LOGGER.warning("ignoring %s: %s", file, error)
        return []
