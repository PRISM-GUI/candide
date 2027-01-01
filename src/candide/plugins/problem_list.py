"""The problems of the project as an agent reads them: a language server reads the files that are open, so an empty list is said
together with what nobody read."""

from __future__ import annotations

import pathlib
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

from candide.core.code_model import Unavailable
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.workspace import is_vendored

_CHECK_SECONDS = 45.0  # an agent's tools wait a minute for an answer
_ONE_SECONDS = 20.0
_AT_ONCE = 8
_NAMED = 20
_KNOWN = (
    "select path, start_line, start_char, end_line, end_char, version, message, json_extract_string(data, '$.severity') as severity "
    "from facts where kind = 'diagnostic' order by path, start_line, start_char"
)


class ProblemList:
    """`files` opens documents and waits for their language server: the symbol graph's plugin."""

    def __init__(self, core: Core, files):
        self._core, self._files = core, files
        core.commands.command("diagnostics.list")(self.problems)

    def problems(self, path: str | None = None, check: bool = False) -> list[dict]:
        """The errors and warnings known, with 0-based lines. `path`: of that file, which its language server reads now when it is
        not open. Without it: of the files that are open, and what the last build and checks said; `check` has every file of the
        project read first, for up to 45 seconds. A last entry says which files nobody read: nothing is known of them."""
        wanted = [self._files.key(path)] if path else self._unread() if check else []
        found, unread = self._read(wanted, _ONE_SECONDS if path else _CHECK_SECONDS)
        rows = _each_once([*self._core.facts.query(_KNOWN), *(_row(fact) for facts in found.values() for fact in facts)])
        if path:
            rows = [row for row in rows if row["path"] == wanted[0]]
        return [*rows, *self._not_read(unread if wanted else self._unread())]

    def _unread(self) -> list[str]:
        """The project's own files that a server could read, and that are not open."""
        return [path for path in self._core.workspace.files() if not is_vendored(path) and self._reads(path) and self._core.documents.get(path) is None]

    def _reads(self, path: str) -> bool:
        return hasattr(self._server(path), "said_of")

    def _server(self, path: str):
        language = self._core.languages.for_path(path)
        return self._core.code_model.provider_of(language.name) if language else None

    def _read(self, paths: list[str], seconds: float) -> tuple[dict[str, list[Fact]], list[str]]:
        """What is said of each, and those that were not read in time."""
        end = time.monotonic() + seconds

        def one(path: str) -> list[Fact] | None:
            if (left := end - time.monotonic()) <= 0 or not self._reads(path):
                return None
            try:
                with self._files.opened(path, left):
                    return self._server(path).said_of(path, max(end - time.monotonic(), 0))
            except (Unavailable, TimeoutError, OSError, ValueError):
                return None

        with ThreadPoolExecutor(_AT_ONCE, thread_name_prefix="candide-problems") as pool:
            said = dict(zip(paths, pool.map(one, paths)))
        return {path: facts for path, facts in said.items() if facts is not None}, [path for path, facts in said.items() if facts is None]

    def _not_read(self, paths: list[str]) -> list[dict]:
        if not paths:
            return []
        more = f" and {len(paths) - _NAMED} more" if len(paths) > _NAMED else ""
        return [{"not_read": len(paths), "message": f"No language server read {', '.join(paths[:_NAMED])}{more}: ask with `check`, or for one by its path"}]


def _row(fact: Fact) -> dict:
    start, end = fact.location.range.start, fact.location.range.end
    return {
        "path": pathlib.PurePath(fact.location.path).as_posix(), "start_line": start.line, "start_char": start.character, "end_line": end.line,
        "end_char": end.character, "version": fact.version, "message": fact.message, "severity": (fact.data or {}).get("severity"),
    }


def _each_once(rows: Iterable[dict]) -> list[dict]:
    first: dict[tuple, dict] = {}
    for row in rows:
        first.setdefault((row["path"], row["start_line"], row["start_char"], row["message"]), row)
    return sorted(first.values(), key=lambda row: (row["path"], row["start_line"], row["start_char"]))
