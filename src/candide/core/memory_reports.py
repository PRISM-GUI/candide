"""What AddressSanitizer, LeakSanitizer, ThreadSanitizer, UndefinedBehaviorSanitizer and valgrind say of a program: each error in
plain words, with the calls that led to it and those that freed or asked for the memory.

https://github.com/google/sanitizers/wiki, https://valgrind.org/docs/manual/mc-manual.html"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

LEAKS_REFUSED = "LeakSanitizer has encountered a fatal error"  # in a container where no program may look into another


@dataclass(frozen=True)
class Call:
    function: str
    file: str
    line: int  # from 1


@dataclass
class Stack:
    title: str  # "freed", "allocated"; "" for the error itself
    calls: list[Call] = field(default_factory=list)


@dataclass
class Report:
    said: str
    stacks: list[Stack] = field(default_factory=lambda: [Stack("")])


_WORDS = {
    "heap-use-after-free": "memory used after it was freed",
    "heap-buffer-overflow": "access outside a block of memory",
    "stack-buffer-overflow": "access outside a local variable",
    "stack-buffer-underflow": "access outside a local variable",
    "dynamic-stack-buffer-overflow": "access outside a local variable",
    "global-buffer-overflow": "access outside a global variable",
    "stack-use-after-return": "a local variable used after its function returned",
    "stack-use-after-scope": "a local variable used outside its block",
    "container-overflow": "access outside what a container holds",
    "double-free": "memory freed twice",
    "alloc-dealloc-mismatch": "memory freed in another way than it was asked for",
    "stack-overflow": "the stack is full, by a recursion without end for example",
    "bad-free": "freed memory that was never allocated",
    "null pointer": "a null pointer was followed",
    "SEGV": "a pointer to memory the program does not have was followed",
    "data race": "two threads use the same memory at once, and one writes",
    "lock-order-inversion": "two locks taken in both orders: the threads may wait for each other for ever",
}
_ASAN = re.compile(r"^==\d+==ERROR: AddressSanitizer: (?P<what>.+)")
_TSAN = re.compile(r"^WARNING: ThreadSanitizer: (?P<what>.+?)(?: \(pid=\d+\))?$")
_LEAK = re.compile(r"^(?P<kind>Direct|Indirect) leak of (?P<bytes>\d+) byte\(s\) in (?P<blocks>\d+) object\(s\) allocated from:")
_UBSAN = re.compile(r"^(?P<file>[^\n]+?):(?P<line>\d+):\d+: runtime error: (?P<what>.+)")
_ACCESS = re.compile(r"^(?P<how>READ|WRITE) of size (?P<size>\d+) at ")
_TITLES = (
    (re.compile(r"^freed by thread"), "freed"),
    (re.compile(r"^(?:previously )?allocated by thread"), "allocated"),
    (re.compile(r"^Previous (?:atomic )?write of size .* by (?P<who>.*?):"), "written before by {who}"),
    (re.compile(r"^Previous (?:atomic )?read of size .* by (?P<who>.*?):"), "read before by {who}"),
    (re.compile(r"^Location is heap block"), "allocated"),
    (re.compile(r"^(?P<who>Thread T\d+)\b.* created by"), "{who} started"),
    (re.compile(r"^Mutex M\d+ (?:acquired|previously acquired)"), "lock taken"),
    (re.compile(r"^Address 0x[\da-fA-F]+ is .* free'd$"), "freed"),
    (re.compile(r"^Address 0x[\da-fA-F]+ is .* alloc'd$"), "allocated"),
    (re.compile(r"^Block was alloc'd at"), "allocated"),
    (re.compile(r"^Uninitialised value was created by"), "made"),
)
_FRAME = re.compile(r"^#\d+ (?:0x[\da-fA-F]+ in )?(?P<rest>.+)")
_MODULE = re.compile(r" \([^()]*\+0x[\da-fA-F]+\)$| \(BuildId: \w+\)$")
_CALLED = re.compile(r"^(?P<function>.*?) (?P<file>(?:/|[A-Za-z]:[\\/])[^\n]*?|[^\s()]+):(?P<line>\d+)(?::\d+)?$")
_VALGRIND = re.compile(r"^==\d+== ?")
_VALGRIND_CALL = re.compile(r"^(?:at|by) 0x[\da-fA-F]+: (?P<function>.*?)(?: \((?P<file>[^()\n]+):(?P<line>\d+)\)| \(in [^\n]*\))?$")
_LONGEST = 2000
_MOST_CALLS = 6


def reports(lines: Iterable[str]) -> list[Report]:
    lines = [line.strip()[:_LONGEST] for line in lines]
    found: list[Report] = []
    by_valgrind = False
    for at, line in enumerate(lines):
        if report := _begins(line):
            found.append(report)
            by_valgrind = False
        elif _VALGRIND.match(line):
            by_valgrind = _of_valgrind(lines, at, found, by_valgrind)
        elif found and not by_valgrind:
            _goes_on(found[-1], line)
    leaks = [report for report in found if report.said.startswith(_INDIRECT)]
    return leaks if leaks == found else [report for report in found if report not in leaks]  # what is lost with another


_INDIRECT = "lost with another block: "


_REPORT = re.compile(r"^(?:==\d+==ERROR: \w+Sanitizer|WARNING: ThreadSanitizer|[^\n]+: runtime error: )", re.MULTILINE)
_DUMP = re.compile(r"^Shadow bytes around the buggy address:\n(?:.*\n)*?(?===\d+==ABORTING|\Z)", re.MULTILINE)


def shortened(text: str, most: int) -> str:
    """The end of what a program said, about `most` characters. The cause of a sanitizer's error is at its beginning: from there
    then, without the bytes around."""
    text = _DUMP.sub("", text)
    begins = _REPORT.search(text)
    if begins and len(text) - begins.start() > most:
        return text[begins.start() :][: 2 * most]
    return text[-most:]


def _begins(line: str) -> Report | None:
    if match := _ASAN.match(line):
        return Report(_kind(match["what"]))
    if match := _TSAN.match(line):
        return Report(_kind(match["what"]))
    if match := _LEAK.match(line):
        lost = f"{match['bytes']} bytes never freed" + (f", in {match['blocks']} blocks" if match["blocks"] != "1" else "")
        return Report((_INDIRECT if match["kind"] == "Indirect" else "") + lost)
    if match := _UBSAN.match(line):
        return Report(match["what"], [Stack("", [Call("", match["file"], int(match["line"]))])])
    return None


def _kind(what: str) -> str:
    what = what.removeprefix("attempting ")
    if what.startswith("SEGV"):
        return _WORDS["null pointer" if re.search(r"address 0x0{9,}[\da-f]{0,3} ", what) else "SEGV"] + " (SEGV)"
    name = "bad-free" if what.startswith("free on address which was not") else re.split(r" (?:on|in|\()|:", what)[0]
    return f"{_WORDS[name]} ({name})" if name in _WORDS else name


def _goes_on(report: Report, line: str) -> None:
    if frame := _FRAME.match(line):
        _add(report.stacks[-1], _called(frame["rest"]))
    elif (access := _ACCESS.match(line)) and not report.stacks[0].calls:
        bytes = "1 byte" if access["size"] == "1" else f"{access['size']} bytes"
        report.said = f"{report.said.removesuffix(')')}, {access['how'].lower()} of {bytes})"
    elif title := _title(line):
        report.stacks.append(Stack(title))


def _title(line: str) -> str:
    return next((title.format(**match.groupdict()) for pattern, title in _TITLES if (match := pattern.match(line))), "")


def _add(stack: Stack, call: Call | None) -> None:
    if call is not None and call not in stack.calls:
        stack.calls.append(call)


def _called(rest: str) -> Call | None:
    while shorter := _MODULE.search(rest):
        rest = rest[: shorter.start()]
    match = _CALLED.match(rest)
    return Call(match["function"], match["file"], int(match["line"])) if match else None


def _of_valgrind(lines: list[str], at: int, found: list[Report], going: bool) -> bool:
    """An error is a line followed by calls. Whether what comes next still belongs to it."""
    line = _VALGRIND.sub("", lines[at], count=1).strip()
    if call := _VALGRIND_CALL.match(line):
        if going and call["file"]:
            _add(found[-1].stacks[-1], Call(call["function"], call["file"], int(call["line"])))
        return going
    if going and (title := _title(line)):
        found[-1].stacks.append(Stack(title))
        return True
    after = _VALGRIND.sub("", lines[at + 1], count=1).strip() if at + 1 < len(lines) else ""
    if line and after.startswith("at 0x") and _VALGRIND_CALL.match(after):
        found.append(Report(_lost(line)))
        return True
    return going and bool(line)


def _lost(line: str) -> str:
    match = re.match(r"^(?P<bytes>[\d,]+) (?:\([^)]*\) )?bytes in [\d,]+ blocks are (?P<how>.+?) in loss record", line)
    return f"{match['bytes']} bytes never freed ({match['how']})" if match else line


Place = tuple[str, int]  # a path of the project, a line from 0


def placed(lines: Iterable[str], place_of: Callable[[str, int], Place | None]) -> list[tuple[Place, str, list[str]]]:
    """Each error at the project's own call that is the deepest, once, with where the memory was freed, asked for...
    `place_of`: where a file and a line, from 1, are in the project; None elsewhere."""
    found = {}
    for report in reports(lines):
        first, *others = report.stacks
        own = _own(first, place_of)
        if own:
            notes = [_note(place, "called from here") for place, _call in own[1:_MOST_CALLS]]
            notes += [_note(*_said_of(stack.title, *calls[0])) for stack in others if (calls := _own(stack, place_of))]
            found.setdefault((own[0][0], report.said), notes)
    return [(place, said, notes) for (place, said), notes in found.items()]


def _own(stack: Stack, place_of: Callable[[str, int], Place | None]) -> list[tuple[Place, Call]]:
    calls = ((place_of(call.file, call.line), call) for call in stack.calls)
    return list({place: (place, call) for place, call in calls if place}.values())


def _said_of(title: str, place: Place, call: Call) -> tuple[Place, str]:
    return place, f"{title} here" + (f", in {call.function}" if call.function else "")


def _note(place: Place, said: str) -> str:
    return f"{place[0]}:{place[1] + 1}:1: {said}"
