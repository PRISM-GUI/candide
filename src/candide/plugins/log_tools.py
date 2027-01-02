"""What a log of the project says, for agents: how many entries, how bad, the kinds of messages, and those one looks for."""

from __future__ import annotations

import contextlib
import pathlib
from collections.abc import Iterator

from candide.core import log_format
from candide.core.core import Core
from candide.core.extensions import read_all
from candide.core.files import is_own_file
from candide.core.log_file import Entry, LogError, LogFile, Wanted

_MOST = 200  # told at once
_KINDS = 20  # in log.about
_LONGEST = 4000  # letters of an entry with its lines


class LogTools:
    def __init__(self, core: Core):
        self._root: pathlib.Path = core.workspace.root
        core.commands.command("log.about")(self.about)
        core.commands.command("log.entries")(self.entries)
        core.commands.command("log.patterns")(self.patterns)

    def about(self, path: str) -> dict:
        """What a log file of the project holds, of any format Candide knows: the format, from when to when, how many entries of each level, and the
        most frequent kinds of messages, where <n>, <ip>, <hex> and <id> stand for what changes."""
        with self._log(path) as log:
            return {
                "format": log.format or "none known: each line is an entry", "lines": log.lines, "entries": log.entries, "levels": _named(log.levels()),
                "from": _said(log.first), "to": _said(log.last), "patterns": [_pattern(each) for each in log.patterns(_KINDS)],
            }

    def entries(self, path: str, words: str = "", level: str = "", pattern: str = "", first: int = 0, most: int = 50) -> dict:
        """Entries of a log file, each with its line in the file and the lines under it, such as a traceback. `words`: a regular expression, or words, that
        the entry has. `level`: error, warning, info or debug, that bad or worse. `pattern`: a kind as log.about and log.patterns tell it. `first`: how
        many to skip. At most `most`, 200 at the most."""
        with self._log(path, words, level, pattern) as log:
            found = log.rows(max(first, 0), _within(most))
            return {"count": log.count, "entries": [_entry(log, each) for each in found]}

    def patterns(self, path: str, words: str = "", level: str = "", most: int = 50) -> dict:
        """The kinds of messages of a log file, the most frequent first, each with its worst level and the first line that has it. `words` and `level` as for
        log.entries. At most `most`, 200 at the most."""
        with self._log(path, words, level) as log:
            return {"entries": log.count, "patterns": [_pattern(each) for each in log.patterns(_within(most))]}

    @contextlib.contextmanager
    def _log(self, path: str, words: str = "", level: str = "", pattern: str = "") -> Iterator[LogFile]:
        if not is_own_file(self._root, path):
            raise LogError(f"{path} is no file of the project")
        if level and level not in log_format.LEVELS:
            raise LogError(f"level is one of {', '.join(log_format.LEVELS)}")
        log = LogFile(self._root / path, read_all("logs", log_format.make)[0])
        try:
            log.show(Wanted(words, level, pattern))
            yield log
        finally:
            log.close()


def _within(most: int) -> int:
    return min(max(most, 1), _MOST)


def _said(at) -> str | None:
    return None if at is None else at.isoformat()


def _named(levels: dict[str, int]) -> dict[str, int]:
    return {level or "none said": count for level, count in levels.items()}


def _pattern(each) -> dict:
    return {"pattern": each.text, "count": each.count, "level": each.level, "first_line": each.first}


def _entry(log: LogFile, each: Entry) -> dict:
    return {"line": each.line, "time": _said(each.at), "level": each.level, "source": each.source, "text": log.text(each.line)[:_LONGEST]}


def activate(core: Core) -> None:
    LogTools(core)
