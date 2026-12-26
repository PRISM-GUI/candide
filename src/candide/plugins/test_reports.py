"""What a test told a file and not the terminal: the `xml` and `junit` reports of Catch2 and doctest, asked for as
`test_x -r xml -o x.xml`. Their failures are written here as Catch2 prints them, for what reads a test's output."""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
import pathlib
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator

from candide.core.files import read_regular
from candide.plugins.build_model import FAILED, MAX_OUTPUT_CHARS, BuildModel, Test, TestResult

_MAX_BYTES = 16 * 1024 * 1024
_EARLIER = 1.0  # seconds: some file systems round the time of a file
_NEXT_WORD = ("-o", "--out")
_IN_WORD = re.compile(r"(?:--?(?:dt-)?o(?:ut)?=|.*::out=)(?P<file>.+)")
_THROWN = ("Exception", "Failure", "FatalErrorCondition", "Message")
_AT = re.compile(r"(?:^(?!at )|\bat )(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\n]+):(?P<line>\d+)", re.MULTILINE)


def with_reports(model: BuildModel, root: pathlib.Path) -> BuildModel:
    """`root`: the project; a report elsewhere is left alone."""
    tests = {test.name: test for test in model.tests}
    results = tuple(_with_report(result, tests.get(result.name), model.folder, root) for result in model.results)
    return dataclasses.replace(model, results=results)


def _with_report(result: TestResult, test: Test | None, build: pathlib.Path, root: pathlib.Path) -> TestResult:
    file = _asked_in(test.command) if test is not None and result.result in FAILED else None
    if file is None:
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
    """Nothing of a file that an earlier run wrote."""
    try:
        real = path.resolve()
        if not any(real.is_relative_to(place.resolve()) for place in places) or real.stat().st_mtime < since - _EARLIER:
            return b""
        return read_regular(real, _MAX_BYTES, allow_symlink=False)
    except (OSError, ValueError):
        return b""


def failures_in(report: bytes) -> str:
    return "\n\n".join(_failures(report))


def _failures(report: bytes) -> Iterator[str]:
    case: dict[str, str] = {}
    within = False  # an expression: what it threw is said with it
    for event, element in _elements(report):
        if event == "start":
            case = element.attrib if element.tag in ("TestCase", "testcase") else case
            within = within or element.tag == "Expression"
        elif element.tag == "Expression":
            within = False
            if element.get("success") == "false":
                yield _said({**case, **element.attrib}, _of_expression(element))
        elif element.tag in _THROWN and not within and element.get("type") != "WARNING":
            yield _said({**case, **element.attrib}, " ".join(filter(None, [element.get("name"), _text(element)])))
        elif element.tag in ("failure", "error"):
            yield _of_junit(case, _text(element) or element.get("message", ""))


def _elements(report: bytes) -> Iterator[tuple[str, ElementTree.Element]]:
    """Those of a report that stops short too, as a test that crashes leaves it."""
    parser = ElementTree.XMLPullParser(("start", "end"))
    parser.feed(report)  # what is wrong in it is told by read_events, once it is there
    with contextlib.suppress(ElementTree.ParseError):
        yield from parser.read_events()


def _of_expression(element: ElementTree.Element) -> str:
    original, expanded = (_text(element.find(tag)) for tag in ("Original", "Expanded"))
    thrown = next((_text(child) for child in element if child.tag in _THROWN), "")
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
    return "" if element is None else "\n".join(filter(None, map(str.strip, "".join(element.itertext()).splitlines())))
