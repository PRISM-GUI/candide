"""The machine instructions round a place of the program one debugs. On the session's thread: each question waits for its answer."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from candide.core.debugger import Frame, Instruction
from candide.dap.connection import AdapterEnded

if TYPE_CHECKING:
    from candide.dap.session import DebugSession

_PATIENCE = 30.0
_IN_FUNCTION = re.compile(r" \+ (\d+) in section ")  # "twice(int) + 4 in section .text": gdb says no offset at the start
_MOST_BEFORE = 20_000  # bytes of a function read to find the instructions above


class NoInstructions(ValueError):
    """Why not; the message is for the user."""


def around(session: DebugSession, helper: str, frame: Frame, before: int, after: int, display: Callable[[str], str]) -> list[Instruction]:
    """`before` of them above where `frame` is, `after` below; `display`: a file's path as Candide says it."""
    if not frame.instruction_pointer:
        raise NoInstructions("the debugger does not say where the program is: it cannot show its instructions")
    here = address(frame.instruction_pointer)
    found: list[Instruction] = []
    if helper == "gdb":
        if before and (skipped := _into_its_function(session, here, frame.id)):
            found = _from_the_start(session, here, skipped, after, display)
    else:
        found = _asked(session, here, -before, before + after + 1, display)
    at = next((place for place, each in enumerate(found) if each.here), None)
    if at is None:  # nothing told of those above, or not as the program reads them
        return _asked(session, here, 0, after + 1, display)
    return found[max(0, at - before) :]


def _into_its_function(session: DebugSession, here: int, frame: int) -> int:
    """gdb 18 answers with others when asked for those above a place, and the bytes above say nothing of where one starts: they are read
    from the start of the function. How many bytes ago that is; 0 when not known, or too far."""
    said = _IN_FUNCTION.search(session.evaluate(f"info symbol {here:#x}", frame, "repl").result(_PATIENCE).value)
    return int(said[1]) if said and int(said[1]) <= _MOST_BEFORE else 0


def _from_the_start(session: DebugSession, here: int, skipped: int, after: int, display: Callable[[str], str]) -> list[Instruction]:
    try:
        found = _asked(session, here - skipped, 0, skipped + after + 1, display, here)
    except AdapterEnded:
        raise
    except Exception:  # an instruction takes a byte or more: that many may go past the end of the memory
        return []
    at = next((place for place, each in enumerate(found) if each.here), len(found))
    return found[: at + after + 1]


def _asked(session: DebugSession, start: int, offset: int, count: int, display: Callable[[str], str], here: int | None = None) -> list[Instruction]:
    asked = {"memoryReference": hex(start), "instructionOffset": offset, "instructionCount": count, "resolveSymbols": True}
    return _read(session.ask("disassemble", asked).result(_PATIENCE), start if here is None else here, display)


def _read(body: dict, here: int, display: Callable[[str], str]) -> list[Instruction]:
    """Without the padding put before a function starts. The place of each is said only where it changes."""
    found: list[Instruction] = []
    path, line = "", None
    for entry in body.get("instructions", []):
        if entry.get("presentationHint") == "invalid":
            continue
        if said := (entry.get("location") or {}).get("path", ""):
            path = display(said)
        line = entry.get("line", line)
        at = address(entry.get("address", ""))
        found.append(Instruction(at, entry.get("instruction", ""), entry.get("symbol", ""), path, line, at == here))
    return found


def address(said: str) -> int:
    """As the debugger writes it: "0x401136"."""
    text = str(said).strip()
    return int(text) if text.isdecimal() else int(text, 16)
