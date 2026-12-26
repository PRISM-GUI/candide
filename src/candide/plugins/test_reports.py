"""What a test told a file and not the terminal: the `xml` and `junit` reports of Catch2 and doctest, asked for as
`test_x -r xml -o x.xml`. Their failures are written here as Catch2 prints them, for what reads a test's output."""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
import os
import pathlib
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator

from candide.core.files import read_regular
from candide.core.workspace import is_network_path
from candide.plugins.build_model import FAILED, MAX_OUTPUT_CHARS, BuildModel, Test, TestResult

_MAX_BYTES = 4 * 1024 * 1024
_EARLIER = 1.0  # seconds: some file systems round the time of a file
_NEXT_WORD = ("-o", "--out")
_IN_WORD = re.compile(r"(?:--?(?:dt-)?o(?:ut)?=|.*::out=)(?P<file>.+)")
_OF_JUNIT = ("failure", "error")
_FAILURES = ("Expression", "Exception", "Failure", "FatalErrorCondition", "Message", *_OF_JUNIT)
_AT = re.compile(r"(?:^(?!at )|\bat )(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\n]{1,300}):(?P<line>\d{1,9})", re.MULTILINE)


def with_reports(model: BuildModel, root: pathlib.Path) -> BuildModel:
    """`root`: the project; a report elsewhere is left alone."""
    tests = {test.name: test for test in model.tests}
    results = tuple(_with_report(result, tests.get(result.name), model.folder, root) for result in model.results)
    return dataclasses.replace(model, results=results)


def _with_report(result: TestResult, test: Test | None, build: pathlib.Path, root: pathlib.Path) -> TestResult:
    file = _asked_in(test.command) if test is not None and result.result in FAILED else None
    if file is None or is_network_path(file) or is_network_path(test.folder):
        return result
    path = build / test.folder / file
    told = failures_in(_read(path, result.started, (build, root)))
    if not told:
        return result
    return dataclasses.replace(result, output="\n\n".join(filter(None, [result.output, f"In {path.name}:", told[:MAX_OUTPUT_CHARS]])))


def _asked_in(command: tuple[str, ...]) -> str | None:
    after = (following for word, following in itertools.pairwise(command) if word in _NEXT_WORD)
    within = (match["file"] for word in command if (match := _IN_WORD.fullmatch(word)))
    return next(itertools.chain(after, within), None)


def _read(path: pathlib.Path, since: float, places: tuple[pathlib.Path, ...]) -> bytes:
    """Nothing of a file that an earlier run wrote. The path is the project's word: its text is looked at before the disk is."""
    where = os.path.normpath(path)
    if not any(pathlib.Path(where).is_relative_to(place) for place in places):
        return b""
    try:
        real = pathlib.Path(where).resolve()
        if not any(real.is_relative_to(place.resolve()) for place in places) or real.stat().st_mtime < since - _EARLIER:
            return b""
        return read_regular(real, _MAX_BYTES, allow_symlink=False)
    except (OSError, ValueError):
        return b""


def failures_in(report: bytes) -> str:
    """Up to about MAX_OUTPUT_CHARS of them."""
    told, length = [], 0
    for failure in _failures(report):
        told.append(failure[:MAX_OUTPUT_CHARS])
        length += len(told[-1])
        if length >= MAX_OUTPUT_CHARS:
            break
    return "\n\n".join(told)


def _failures(report: bytes) -> Iterator[str]:
    case: dict[str, str] = {}
    depth = 0  # among failures: one within another is said with it
    for event, element in _elements(report):
        case = element.attrib if event == "start" and element.tag in ("TestCase", "testcase") else case
        if element.tag not in _FAILURES:
            continue
        depth += 1 if event == "start" else -1
        if event == "end" and depth == 0 and (said := _failure(case, element)):
            yield said


def _failure(case: dict[str, str], element: ElementTree.Element) -> str:
    about = {**case, **element.attrib}
    if element.tag == "Expression":
        return _said(about, _of_expression(element)) if element.get("success") == "false" else ""
    if element.tag in _OF_JUNIT:
        return _of_junit(case, _text(element) or element.get("message", "")[:MAX_OUTPUT_CHARS])
    return "" if element.get("type") == "WARNING" else _said(about, " ".join(filter(None, [element.get("name"), _text(element)])))


def _elements(report: bytes) -> Iterator[tuple[str, ElementTree.Element]]:
    """Those of a report that stops short too, as a test that crashes leaves it. None of one with entities of its own or not in
    UTF-8: no framework writes them."""
    if b"<!DOCTYPE" in report or b"\0" in report:
        return
    parser = ElementTree.XMLPullParser(("start", "end"))
    parser.feed(report)  # what is wrong in it is told by read_events, once it is there
    with contextlib.suppress(ElementTree.ParseError):
        yield from parser.read_events()


def _of_expression(element: ElementTree.Element) -> str:
    original, expanded = (_text(element.find(tag)) for tag in ("Original", "Expanded"))
    thrown = next((_text(child) for child in element if child.tag in _FAILURES), "")
    return "\n".join(
        [f"{element.get('type', '')}( {original} )"]
        + (["with expansion:", expanded] if expanded not in ("", original) else [])
        + (["due to unexpected exception with message:", thrown] if thrown else [])
    )


def _of_junit(case: dict[str, str], text: str) -> str:
    places = list(_AT.finditer(text))
    if not places:
        return f"{text}\nin {case.get('name', '')}"
    return _said({**case, **places[-1].groupdict()}, text.removeprefix("FAILED:").strip())


def _said(about: dict[str, str], what: str) -> str:
    place = f"{about.get('file') or about.get('filename', '')}:{about.get('line', '')}: FAILED:"
    return "\n".join(filter(None, [place, what, f'in "{about["name"]}"' if about.get("name") else ""]))


def _text(element: ElementTree.Element | None) -> str:
    """One line for each of the text's, whatever the report's indentation."""
    text, pieces = "", element.itertext() if element is not None else ()
    for piece in pieces:
        text += piece[:MAX_OUTPUT_CHARS]
        if len(text) >= MAX_OUTPUT_CHARS:
            break
    return "\n".join(filter(None, map(str.strip, text.splitlines())))
