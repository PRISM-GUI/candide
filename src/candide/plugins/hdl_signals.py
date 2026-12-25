"""Where a signal of the waves is in the code: from the test bench, through the modules by their labels, to the first line that names it."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from candide.plugins.hdl_project import PYTHON, VERILOG, VHDL, language_of, module_at, simulates, without_comments

_LONGEST_NAME = 200


@dataclass(frozen=True)
class Place:
    path: str
    line: int  # from 0


def place_of(signal: str, texts: Mapping[str, str]) -> Place | None:
    """`signal`: its modules and its name, as "counter_tb.dut.count"; `texts`: the sources, by their paths.
    simplify: in Python a module's label is not followed: the first file that makes the signal is taken."""
    code = {path: without_comments(path, text) for path, text in texts.items()}
    *scope, name = signal.split(".")
    module = _module_of(scope, code)
    designs_first = sorted(code, key=lambda path: language_of(path) == PYTHON and simulates(code[path]))
    starts = [*([module] if module else []), *((path, 0) for path in designs_first)]
    return next((place for path, start in starts if (place := _first_named(path, code[path], start, name))), None)


def _module_of(scope: Iterable[str], code: Mapping[str, str]) -> tuple[str, int] | None:
    """The file and the place in it of the innermost module that is known."""
    here = None
    for label in scope:
        module = _made_of(label, code[here[0]], language_of(here[0])) if here else label
        here = _declared(module or label, code) or here
    return here


def _declared(module: str, code: Mapping[str, str]) -> tuple[str, int] | None:
    return next(((path, at) for path, text in code.items() if (at := module_at(path, text, module)) is not None), None)


def _made_of(label: str, text: str, language: str) -> str:
    """The module that has this label where it is used."""
    if language == VHDL:
        found = re.search(rf"\b{re.escape(label)}\s*:\s*(?:entity\s+|component\s+)?(?:\w+\.)*(\w+)", text, re.IGNORECASE)
        return found[1] if found else ""
    if language == VERILOG:
        used = (_word_before(text[: match.start()].rstrip()) for match in re.finditer(rf"\b{re.escape(label)}\s*\(", text))
        return next(filter(None, used), "")
    return ""


def _word_before(text: str) -> str:
    """The module in "counter #(.WIDTH(4))", or in "counter"."""
    if text.endswith(")"):
        text = text[: _opening(text)].rstrip()
        if not text.endswith("#"):
            return ""
        text = text[:-1].rstrip()
    found = re.search(r"\w+\Z", text[-_LONGEST_NAME:])
    return found[0] if found else ""


def _opening(text: str) -> int:
    """Where the parenthesis that ends the text opens."""
    depth = 0
    for at in range(len(text) - 1, -1, -1):
        depth += (text[at] == ")") - (text[at] == "(")
        if depth == 0:
            return at
    return 0


def _first_named(path: str, text: str, start: int, name: str) -> Place | None:
    language = language_of(path)
    named = rf"\b{re.escape(name)}\b"
    if language == PYTHON:  # a name that is set, or the port of an Amaranth component: count: Out(4), "count": Out(4)
        named += r"(?:\s*=(?!=)|[\"']?\s*:)"
    found = re.compile(named, re.IGNORECASE if language == VHDL else 0).search(text, start)
    return Place(path, text.count("\n", 0, found.start())) if found else None
