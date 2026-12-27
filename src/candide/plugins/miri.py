"""What Miri, Rust's interpreter, finds in a program, as `cargo miri test` prints it: undefined behaviour, a data race, memory that was never
freed; where that was, and where the memory it speaks of was allocated, freed or used before.

https://github.com/rust-lang/miri"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

BEHAVIOUR, LEAKED, _UNSUPPORTED = "Undefined Behavior: ", "memory leaked: ", "unsupported operation: "
_STOPS = (BEHAVIOUR, _UNSUPPORTED, "abnormal termination: ", "resource exhaustion: ", "the evaluated program ")
_INSIDE = re.compile(r"\balloc\d+\+0x(?P<at>[\da-f]+)")
_MEMORY = re.compile(r"\balloc\d+")  # it numbers the memory anew at each run
_BEGINS = re.compile(r"(?:test (?P<test>.+?)(?: - should panic| - compile fail)? \.\.\. )?error: (?P<said>.+)")
_TEST = re.compile(r"test (?P<test>.+?)(?: - should panic| - compile fail)? \.\.\. (?P<rest>.*)")
_RESULT = re.compile(r"(?:ok|FAILED|ignored)\b")
_ENDS = re.compile(r"error: (?:aborting due to|(?:doc)?test failed)")
_ARROW = re.compile(r"--> (?P<file>.+?):(?P<line>\d+):\d+")
_FRAME = re.compile(r"at (?P<file>.+?):(?P<line>\d+):\d+: \d+:\d+")  # under the name of a function, in the calls that led there
_HELP = re.compile(r"(?:= )?(?:help|note): (?P<said>.+?):?")
_IN_WORDS = {"the current function got called indirectly due to this code": "it was called from here"}

Place = tuple[str, int]
PlaceOf = Callable[[str, int], Place | None]


@dataclass(frozen=True)
class Found:
    place: Place
    said: str
    notes: list[str]  # "src/lib.rs:6:1: it was allocated here"


@dataclass(frozen=True)
class Stopped:
    """The test at which the program stopped: those after it did not run."""

    test: str
    said: str
    unsupported: bool  # Miri cannot run it: no fault of the program
    output: str


def errors_of(lines: Iterable[str], place_of: PlaceOf) -> list[Found]:
    """Each thing it found at the project's own line, once. `place_of`: where a file and a line, from 1, are in the project; None elsewhere."""
    return _found_in(lines, place_of, (BEHAVIOUR, LEAKED))


def leaks_of(lines: Iterable[str], place_of: PlaceOf) -> list[Found]:
    return _found_in(lines, place_of, (LEAKED,))


def stopped_at(lines: Iterable[str]) -> Stopped | None:
    lines = [line.strip() for line in lines]
    for block in _blocks(lines):
        match = _BEGINS.fullmatch(block[0])
        if test := match["test"] or (_is_of(block, _STOPS) and _running(lines[: lines.index(block[0])])):
            return Stopped(test, _words(match["said"]), match["said"].startswith(_UNSUPPORTED), "\n".join([f"error: {match['said']}", *block[1:]]).strip())
    return None


def _running(lines: list[str]) -> str:
    """The test that has no result yet: what it wrote itself, past Rust's test harness, may stand between its name and what Miri says."""
    last = next((match for match in map(_TEST.fullmatch, reversed(lines)) if match), None)
    return last["test"] if last is not None and not _RESULT.match(last["rest"]) else ""


def is_from_miri(lines: Iterable[str]) -> bool:
    """Whether the program ran, and Miri said something of it."""
    return any(_BEGINS.fullmatch(block[0])["test"] or _is_of(block, (BEHAVIOUR, LEAKED, _UNSUPPORTED)) for block in _blocks(lines))


def _found_in(lines: Iterable[str], place_of: PlaceOf, kinds: tuple[str, ...]) -> list[Found]:
    found: dict[tuple[Place, str], Found] = {}
    for block in _blocks(lines):
        if _is_of(block, kinds) and (place := _place(block, place_of)) is not None:
            said = _words(_BEGINS.fullmatch(block[0])["said"])
            found.setdefault((place, said), Found(place, said, _notes(block, place_of)))
    return list(found.values())


def _is_of(block: list[str], kinds: tuple[str, ...]) -> bool:
    return _BEGINS.fullmatch(block[0])["said"].startswith(kinds)


def _blocks(lines: Iterable[str]) -> Iterator[list[str]]:
    """The line that says what it found, then all that belongs to it."""
    block: list[str] = []
    for line in map(str.strip, lines):
        begins, ends = _BEGINS.fullmatch(line), _ENDS.match(line)
        if block and (begins or ends):
            yield block
            block = []
        if begins and not ends:
            block = [line]
        elif block:
            block.append(line)
    if block:
        yield block


def _words(said: str) -> str:
    said = said.removeprefix(BEHAVIOUR).removeprefix(_UNSUPPORTED).removesuffix(", allocated here:")
    said = _INSIDE.sub(lambda match: f"byte {int(match['at'], 16)} of it,", said)
    return _MEMORY.sub("that memory", said.replace(f"{LEAKED}alloc", "memory never freed: alloc")).replace("never freed: that memory ", "never freed ")


def _place(block: list[str], place_of: PlaceOf) -> Place | None:
    """Where it points; else, as that may be in Rust's library, the first of the project among the calls that led there."""
    pointed = next(filter(None, map(_ARROW.fullmatch, block)), None)
    calls = filter(None, map(_FRAME.fullmatch, block))
    return next(filter(None, (place_of(match["file"], int(match["line"])) for match in (*filter(None, [pointed]), *calls))), None)


def _notes(block: list[str], place_of: PlaceOf) -> list[str]:
    notes: list[str] = []
    waiting = ""  # what is said of the next place
    for line in block[1:]:
        if (match := _HELP.fullmatch(line)) is not None:
            waiting = _MEMORY.sub("it", match["said"]).removeprefix("and ")
        elif (arrow := _ARROW.fullmatch(line)) is not None and waiting:
            if (place := place_of(arrow["file"], int(arrow["line"]))) is not None:
                notes.append(f"{place[0]}:{place[1] + 1}:1: {_IN_WORDS.get(waiting, waiting)}")
            waiting = ""
    return notes
