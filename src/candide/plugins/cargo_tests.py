"""The tests of a Rust project: where they are written, read from the sources without running anything, and what a run of
`cargo test` says of each. A test's name here is its crate's root file, then its modules: `src/lib.rs::geo::tests::adds`."""

from __future__ import annotations

import pathlib
import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from candide.core.ansi import strip_ansi
from candide.core.memory_reports import shortened
from candide.plugins.build_model import MAX_OUTPUT_CHARS, TestResult
from candide.plugins.cargo_project import Crate

DOC = "doc"
OWN_HARNESS = "its own harness"  # the one row of a file of tests that is a program of its own
_MOST_FILES = 5000  # of one crate
_NOT_CODE = re.compile(
    r"""//[^\n]*|/\*.*?\*/|\bb?r(?P<hashes>#*)".*?"(?P=hashes)|b?"(?:\\.|[^"\\])*"|b?'(?:\\[^\n']+|[^'\\\n])'""", re.DOTALL
)  # simplify: a comment in a comment ends with the first */
_WORDS = re.compile(r"#\s*\[|\bmod\s+(?:r#)?(?P<mod>\w+)\s*(?P<opens>[;{])|\bfn\s+(?P<fn>(?:r#)?\w+)|[{};]")
_TEST = re.compile(r"^(?:\w+\s*::\s*)*(?:test|rstest|test_case|wasm_bindgen_test|quickcheck)\b")  # also tokio::test
_PATH = re.compile(r'^path\s*=\s*"([^"]+)"')
_RESULT = re.compile(r"^test (?P<name>.+?)(?: - should panic| - compile fail| - compile)? \.\.\. (?P<result>ok|FAILED|ignored)\b")
_TOTAL = re.compile(r"^test result: \w+\. (?P<passed>\d+) passed; (?P<failed>\d+) failed;")
_RUNNING = re.compile(r"^\s*Running (?:unittests )?.*? ?\((?P<program>[^()]+)\)$")
_DOC_TESTS = re.compile(r"^\s*Doc-tests ")
_SAID = re.compile(r"^---- (?P<name>.+) stdout ----$")
_OF_DOC = re.compile(r"^(?P<file>.+?) - (?P<item>.*?) ?\(line (?P<line>\d+)\)$")
_FAILED_TARGET = re.compile(r"`(?:-p \S+ )?--(?:test|bench) (?P<name>[^`]+)`")  # to run it again, as cargo says it
_WORDS_FOR = {"ok": "OK", "FAILED": "FAIL", "ignored": "SKIP"}


@dataclass(frozen=True)
class Written:
    """A test as its source declares it."""

    name: str
    path: pathlib.Path
    line: int  # from 0


def tests_of(crate: Crate, inside: pathlib.Path, prefix: str, read: Callable[[pathlib.Path], str | None]) -> list[Written]:
    """Those of its files, none looked for out of `inside`."""
    found: list[Written] = []
    seen: set[pathlib.Path] = set()
    waiting = [(crate.source, prefix, crate.source.parent)]
    while waiting and len(seen) < _MOST_FILES:
        path, name, folder = waiting.pop()
        text = None if path in seen or not path.resolve().is_relative_to(inside) else read(path)
        seen.add(path)
        if text is not None:
            for kind, what, line, places in _declared(text, folder, path.parent):
                if kind == "fn":
                    found.append(Written(f"{name}::{what}", path, line))
                elif (file := next((place for place in places if place.is_file()), None)) is not None:
                    owns_folder = file.name == "mod.rs" or file not in places[-2:]
                    waiting.append((file, f"{name}::{what}", file.parent if owns_folder else file.with_suffix("")))
    return sorted(found, key=lambda test: (test.name.rpartition("::")[0], test.path, test.line))


def _declared(text: str, folder: pathlib.Path, beside: pathlib.Path) -> Iterator[tuple[str, str, int, list[pathlib.Path]]]:
    """Each test of a file ("fn"), and each module kept in another ("mod") with where that may be."""
    code = _NOT_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), text)
    modules: list[str | None] = []  # the braces open here: a module's name, None for the others
    attributes: list[str] = []
    at = 0
    while (word := _WORDS.search(code, at)) is not None:
        at = word.end()
        within = [module for module in modules if module]
        if word[0].startswith("#"):
            at = _end_of_attribute(code, at)
            attributes.append(text[word.end():at - 1].strip())
            continue
        if word["fn"]:
            if any(map(_TEST.match, attributes)):
                yield "fn", "::".join([*within, word["fn"]]), code.count("\n", 0, word.start()), []
        elif word["mod"] and word["opens"] == "{":
            modules.append(word["mod"])
        elif word["mod"]:
            yield "mod", "::".join([*within, word["mod"]]), 0, _files_of(word["mod"], attributes, folder.joinpath(*within), beside)
        elif word[0] == "{":
            modules.append(None)
        elif word[0] == "}" and modules:
            modules.pop()
        attributes = []


def _end_of_attribute(code: str, at: int) -> int:
    depth = 1
    while depth and at < len(code):
        depth += {"[": 1, "]": -1}.get(code[at], 0)
        at += 1
    return at


def _files_of(module: str, attributes: Iterable[str], folder: pathlib.Path, beside: pathlib.Path) -> list[pathlib.Path]:
    said = [beside / match[1] for match in map(_PATH.match, attributes) if match]
    return [*said, folder / f"{module}.rs", folder / module / "mod.rs"]


def results_of(
    lines: Iterable[str], id_of: Callable[[pathlib.Path], str], shown: Callable[[str], str], own: Mapping[str, str] = MappingProxyType({})
) -> list[TestResult]:
    """`id_of`: a crate's id, from the program of its tests as cargo names it. `shown`: a file of the documentation's
    tests, from the name cargo gives. `own`: the crates with a harness of their own, and what cargo calls them."""
    results: dict[str, str] = {}
    output: dict[str, list[str]] = {}
    crate, told = "", None
    for line in lines:
        if running := _RUNNING.match(line):
            crate, told = id_of(pathlib.Path(running["program"])), None
            if crate in own:
                results[f"{crate}::{OWN_HARNESS}"], told = "OK", output.setdefault(f"{crate}::{OWN_HARNESS}", [])
        elif _DOC_TESTS.match(line):
            crate, told = "", None
        elif crate in own:
            if told is not None:
                told.append(line)
            for name in _FAILED_TARGET.findall(line) if line.startswith(("error:", "    `")) else []:
                results.update({f"{each}::{OWN_HARNESS}": "FAIL" for each, called in own.items() if called == name})
        elif match := _RESULT.match(line):
            results[_named(crate, match["name"], shown)] = _WORDS_FOR[match["result"]]
        elif said := _SAID.match(line):
            told = output.setdefault(_named(crate, said["name"], shown), [])
        elif line in ("failures:", "successes:"):
            told = None
        elif told is not None:
            told.append(line)
    said = {name: "" if result == "OK" else _said(output.get(name, [])) for name, result in results.items()}
    return [TestResult(name, result, 0.0, said[name], written_at=doc_place(name)) for name, result in results.items()]


def _said(lines: list[str]) -> str:
    return shortened("\n".join(lines).strip(), MAX_OUTPUT_CHARS)


def answer_of(name: str, exit_code: int, lines: Iterable[str]) -> bool | None:
    """What a run of `cargo test` for the test `name` alone said: True when it passed, False when it failed, None when it
    tells nothing. Not by the exit code alone: 101 is also a crate that does not compile, and a test that is not there
    leaves cargo running nothing at all. Its last line says it, not the one of the test: what a program that the test runs
    prints lands in the middle of that one."""
    said = [strip_ansi(line) for line in lines]
    if name.endswith(f"::{OWN_HARNESS}"):
        ran = exit_code >= 0 and any(map(_RUNNING.match, said))  # below 0, it was ended before it said anything
        return exit_code == 0 if ran else None
    total = next(filter(None, map(_TOTAL.match, reversed(said))), None)
    counts = None if total is None else (int(total["passed"]), int(total["failed"]))
    return {(1, 0): True, (0, 1): False}.get(counts)


def _named(crate: str, name: str, shown: Callable[[str], str]) -> str:
    """Without a crate, it is a test of the documentation."""
    if crate:
        return f"{crate}::{name}"
    of_doc = _OF_DOC.match(name)
    if of_doc is None:
        return f"{DOC}::{name}"
    return f"{shown(of_doc['file'])}::{DOC}::{' '.join(filter(None, [of_doc['item'], f'(line {of_doc["line"]})']))}"


def doc_place(name: str) -> tuple[str, int] | None:
    """The file and line (from 0) of a documentation's test, from its name here."""
    match = re.match(rf"^(?P<file>.+?)::{DOC}::.*\(line (?P<line>\d+)\)$", name)
    return (match["file"], int(match["line"]) - 1) if match else None


def command_of(id: str) -> str:
    """What a user would type to run it."""
    if doc_place(id):
        return f"cargo test --doc {shlex.quote(doc_filter(id))}"
    _file, _, name = id.partition("::")
    return f"cargo test -- --exact {shlex.quote(name)}" if name else "cargo test"


def doc_filter(name: str) -> str:
    """What rustdoc takes to run it: one word, for it splits them."""
    file, _doc, said = name.partition(f"::{DOC}::")
    item = said.rpartition("(line ")[0].strip()
    return item.split()[0] if item else pathlib.PurePosixPath(file).name
