"""Values of a paused program in the editor: the name under the pointer, the function's lines and
the notes after them, and the answers of the adapter that fill them."""

import io
import keyword
import re
import threading
import tokenize
from collections.abc import Callable
from concurrent.futures import Future

from candide.core.debugger import Debugger, EvalResult

_VALUE_CHARS = 40
_NOTE_CHARS = 120
_HOVER_CHARS = 200
_LINES_UP = 50
_LINES_ABOVE_WITHOUT_DEFINITION = 20
_LOCAL_SCOPES = ("local", "arg")
_STATEMENT_WORDS = (
    "return else throw new co_return co_await co_yield await yield assert not if elif while for with "
    "in is and or del raise switch case delete lambda"
).replace(" ", "|")
_NOT_A_TYPE = rf"(?!(?:{_STATEMENT_WORDS})\b)"
_NO_NOTE = frozenset({"self", "cls", "this"})
_CHAIN = re.compile(r"(?<!\w)(?:[^\W\d]\w*\.)*[^\W\d]\w*")
_IDENTIFIER = re.compile(r"[^\W\d]\w*")
_MEMBER_FREE_IDENTIFIER = re.compile(r"(?<![\w.])(?<!->)[^\W\d]\w*")


def name_at(line: str, byte: int) -> str | None:
    """The identifier at a UTF-8 offset of a line, with the dotted names before it: hovering
    `inner` in `point.inner.y` gives "point.inner"."""
    at = len(line.encode()[:byte].decode(errors="ignore"))
    for chain in _CHAIN.finditer(line):
        if chain.start() <= at < chain.end():
            after_a_call_or_index = chain.start() > 0 and line[chain.start() - 1] == "."
            return None if after_a_call_or_index else _up_to_the_hovered_part(chain, at)
    return None


def _up_to_the_hovered_part(chain: re.Match, at: int) -> str | None:
    for part in _IDENTIFIER.finditer(chain.group()):
        if chain.start() + part.start() <= at < chain.start() + part.end():
            name = chain.group()[: part.end()]
            return None if keyword.iskeyword(name) else name
    return None


def function_start(lines: list[str], name: str, paused: int, python: bool = False) -> int:
    """The line where the paused function begins: the nearest declaration of `name` up from the
    paused line, else the lines just above it."""
    declaration = _declaration(name, python)
    paused = min(paused, len(lines) - 1)
    for line in range(paused, max(paused - _LINES_UP, 0) - 1, -1):
        if declaration is not None and declaration.match(lines[line]):
            return line
    return max(paused - _LINES_ABOVE_WITHOUT_DEFINITION, 0)


def _declaration(frame_name: str, python: bool) -> re.Pattern | None:
    plain = frame_name.split("(")[0].split("::")[-1].strip()
    if not plain.isidentifier():
        return None
    if python:
        return re.compile(rf"\s*(?:async\s+)?def\s+{re.escape(plain)}\s*\(")
    qualified = r"(?:[\w:~]+::)*"
    return re.compile(
        rf"(?:\s*(?:async\s+)?def\s+"
        rf"|\s*(?:{_NOT_A_TYPE}[\w:<>,*&~]+\s+)+[*&]*{qualified}"
        rf"|{qualified}){re.escape(plain)}\s*\("
    )


def inline_notes(
    lines: list[str], first: int, last: int, values: dict[str, str], python: bool
) -> list[tuple[int, str]]:
    names = _names_by_line(lines, first, last, python)
    notes = [(line, _note(names.get(line, ()), values)) for line in range(first, last + 1)]
    return [(line, text) for line, text in notes if text]


def with_exception(notes: list[tuple[int, str]], line: int, text: str) -> list[tuple[int, str]]:
    """The notes with the exception shown on `line`: after the values there, or alone."""
    if not text:
        return notes
    if any(each == line for each, _note in notes):
        return [(each, f"{note}  {text}" if each == line else note) for each, note in notes]
    return sorted([*notes, (line, text)])


def _note(names, values: dict[str, str]) -> str:
    shown = [f"{name} = {_shorten(values[name], _VALUE_CHARS)}" for name in dict.fromkeys(names) if name in values and name not in _NO_NOTE]
    return _shorten(", ".join(shown), _NOTE_CHARS)


def _shorten(text: str, limit: int) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1] + "…"


def _names_by_line(lines: list[str], first: int, last: int, python: bool) -> dict[int, list[str]]:
    if python:
        return _python_names("\n".join(lines[: last + 1]))
    return {
        line: _MEMBER_FREE_IDENTIFIER.findall(lines[line]) for line in range(first, min(last, len(lines) - 1) + 1)
    }


def _python_names(source: str) -> dict[int, list[str]]:
    """The names the code uses, by 0-based line: not those in strings and comments, not the
    members after a dot. What is read before a tokenizing error is kept."""
    names: dict[int, list[str]] = {}
    previous = None
    try:
        for token in tokenize.generate_tokens(io.StringIO(source + "\n").readline):
            if token.type == tokenize.NAME and previous != ".":
                names.setdefault(token.start[0] - 1, []).append(token.string)
            previous = token.string if token.type == tokenize.OP else None
    except (tokenize.TokenError, SyntaxError):
        pass
    return names


def hover_value(name: str, result: EvalResult) -> str:
    value = _shorten(result.value, _HOVER_CHARS).replace("`", "'")
    kind = f" ({result.type})" if result.type else ""
    return f"`{name} = {value}`{kind}"


class ValueHover:
    """The hover's values, answered at once from what the adapter has said, and asked of it
    when new. The key is the stop, the frame and the expression: a value read once is not
    asked again while the program stays there.

    `post(fn)` runs fn on the logic thread; an answer arrives on the adapter's thread."""

    def __init__(self, debugger: Debugger, post: Callable[[Callable[[], None]], None]):
        self._debugger = debugger
        self._post = post
        self._answers: dict[tuple, str | None] = {}

    def text(self, stop: int, frame_id: int, expression: str, refresh: Callable[[], None]) -> str | None:
        key = (stop, frame_id, expression)
        if key not in self._answers:
            self._answers[key] = None
            self._debugger.evaluate(expression, frame_id, "hover").add_done_callback(
                lambda done: self._post(lambda: self._answered(key, expression, done, refresh))
            )
        return self._answers[key]

    def clear(self) -> None:
        self._answers.clear()

    def _answered(self, key: tuple, expression: str, done: Future, refresh: Callable[[], None]) -> None:
        if key not in self._answers:
            return
        if done.exception() is None:
            self._answers[key] = hover_value(expression, done.result())
            refresh()
        else:
            del self._answers[key]  # a failure may be a busy adapter: the next hover asks again


def read_locals(debugger: Debugger, frame_id: int) -> Future:
    """A future of {name: value} for the variables of the frame's local scopes. It never blocks
    the adapter's thread, which answers the requests it makes."""
    values: Future = Future()
    debugger.scopes(frame_id).add_done_callback(lambda done: _scopes_read(debugger, done, values))
    return values


def _scopes_read(debugger: Debugger, done: Future, values: Future) -> None:
    try:
        scopes = [scope for scope in done.result() if scope.name.lower().startswith(_LOCAL_SCOPES)]
        reads = [debugger.variables(scope.ref) for scope in scopes]
    except Exception as error:
        values.set_exception(error)
        return
    _when_all_done(reads, lambda: _merge(reads, values))


def _merge(reads: list[Future], values: Future) -> None:
    try:
        values.set_result({variable.name: variable.value for read in reads for variable in read.result()})
    except Exception as error:
        values.set_exception(error)


def _when_all_done(futures: list[Future], then: Callable[[], None]) -> None:
    remaining = [len(futures)]
    lock = threading.Lock()

    def one_done(_done: Future) -> None:
        with lock:
            remaining[0] -= 1
            last = remaining[0] == 0
        if last:
            then()

    if not futures:
        then()
    for future in futures:
        future.add_done_callback(one_done)
