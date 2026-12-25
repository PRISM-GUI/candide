"""What `go list` says of a project: its packages, those that are programs, their tests' files."""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

FIELDS = "-json=Dir,ImportPath,Name,GoFiles,TestGoFiles,XTestGoFiles"
_MAIN = re.compile(r"^func main\(\)", re.MULTILINE)
_MAJOR = re.compile(r"^v\d+$")  # the end of a module's path from its second version on: not the program's name


@dataclass(frozen=True)
class Package:
    name: str  # as it is imported
    folder: pathlib.Path
    test_files: tuple[str, ...] = ()
    program: str = ""  # what go calls the program it makes; "" for a library
    main_file: str = ""  # the one that has main()


def packages_of(text: str, read: Callable[[pathlib.Path], str | None]) -> list[Package]:
    return [_package(said, read) for said in _objects(text) if said.get("Dir")]


def _objects(text: str) -> Iterable[dict]:
    """One JSON object behind the other."""
    decoder, at = json.JSONDecoder(), text.find("{")
    while at >= 0:
        said, end = decoder.raw_decode(text, at)
        yield said
        at = text.find("{", end)


def _package(said: dict, read: Callable[[pathlib.Path], str | None]) -> Package:
    folder, tests = pathlib.Path(said["Dir"]), (*said.get("TestGoFiles", ()), *said.get("XTestGoFiles", ()))
    if said.get("Name") != "main":
        return Package(said["ImportPath"], folder, tests)
    main = next((file for file in said.get("GoFiles", ()) if _MAIN.search(read(folder / file) or "")), "")
    return Package(said["ImportPath"], folder, tests, _program(said["ImportPath"], folder), main)


def _program(imported: str, folder: pathlib.Path) -> str:
    parts = [part for part in imported.split("/") if not _MAJOR.match(part)]
    return parts[-1] if parts and imported != "command-line-arguments" else folder.name


def used_modules(text: str) -> list[str]:
    """The folders that a go.work puts together, from `go work edit -json`."""
    return [each["DiskPath"] for each in json.loads(text).get("Use") or [] if each.get("DiskPath")]
