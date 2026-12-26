"""The names a running kernel knows, among an editor's completions: the columns of a table, the keys of a dictionary."""

from collections.abc import Callable

from candide.core.code_model import Completion
from candide.core.kernel_completions import read
from candide.core.location import Position
from candide.core.notebook_session import Session
from candide.ui.editor_lsp import completion_items, line_of, location_at


class KernelNames:
    """The editor must be answered at once: the kernel is asked, and the open list follows when it answers."""

    def __init__(self, post: Callable[[Callable[[], None]], None]):
        self._post = post
        self._place: tuple | None = None  # of the caret, last: the user is at one place at a time
        self._found: list[Completion] = []
        self._asking = False  # one question at a time: a kernel that thinks refuses the next one

    def with_those_of(self, session: Session | None, known: list[tuple], document, code: str, line: int, byte: int) -> list[tuple]:
        """`known`, and what the kernel adds at that place of `code`. `document`: whose list it is."""
        if session is None or not session.alive or session.busy:
            return known
        place = (id(session), session.gave, code, line, byte)
        if place != self._place:
            self._place, self._found = place, []
            self._ask(session, document)
        names = {item[0].strip("\"'") for item in known}
        before = line_of(code, line).encode()[:byte].decode(errors="ignore")
        own = [each for each in self._found if each.label.strip("\"'") not in names and _fits(each, before)]
        return [*known, *completion_items(own, code, line, byte)]

    def _ask(self, session: Session, document) -> None:
        if self._asking:
            return
        self._asking = True
        place = self._place
        code, at = place[2], _caret_in(place)
        session.complete(code, at).add_done_callback(lambda future: self._post(lambda: self._came(place, future, document)))

    def _came(self, place: tuple, future, document) -> None:
        self._asking = False
        typed_on, refused = place != self._place, future.exception() is not None
        if typed_on or refused:  # asked again when the list is made next, for where the caret is then
            self._place = None
        else:
            self._found = read(future.result(), place[2], _caret_in(place))
        if typed_on or self._found:
            document.refresh_completion()


def _caret_in(place: tuple) -> int:
    _session, _gave, code, line, byte = place
    return _characters(code, location_at("", code, line, byte).range.start)


def _fits(completion: Completion, before: str) -> bool:
    """IPython lists its `%commands` and the folder's files after any word."""
    if completion.label.startswith("%") or completion.detail == "magic":
        return "%" in before
    return completion.detail != "path" or '"' in before or "'" in before


def _characters(code: str, at: Position) -> int:
    """From the start of `code`."""
    lines = code.split("\n")
    inside = lines[at.line].encode("utf-16-le")[: 2 * at.character].decode("utf-16-le", errors="ignore")
    return sum(len(line) + 1 for line in lines[: at.line]) + len(inside)
