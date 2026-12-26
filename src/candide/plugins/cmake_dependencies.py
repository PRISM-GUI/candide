"""What a CMake project downloads with FetchContent or CPM, as its files declare it. Pure.

simplify: read from the text, not by CMake: a name or an address made of variables shows as written."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from candide.plugins.build_model import ReadText

_CALL = re.compile(r"^[ \t]*(FetchContent_Declare|CPMAddPackage)[ \t]*\(", re.IGNORECASE | re.MULTILINE)
_WORD = re.compile(r'"((?:[^"\\]|\\.)*)"|#\[\[.*?\]\]|#[^\n]*|(\))|([^\s()"#]+)', re.DOTALL)
_WHERE = ("GIT_REPOSITORY", "URL", "GITHUB_REPOSITORY", "GITLAB_REPOSITORY", "SVN_REPOSITORY", "HG_REPOSITORY", "SOURCE_DIR")
_WHICH = ("GIT_TAG", "VERSION", "HG_TAG", "SVN_REVISION")
_SHORT = {"gh": "https://github.com/", "gl": "https://gitlab.com/", "bb": "https://bitbucket.org/"}
_MOST_WORDS = 200


@dataclass(frozen=True)
class Dependency:
    name: str
    source: str  # an address, else ""
    version: str  # a tag, a commit, a version, else ""
    path: str  # where it is declared, relative to the project
    line: int  # 0-based
    downloaded: bool  # in the active build folder


def read_dependencies(
    root: pathlib.Path, files: Iterable[str], folder: pathlib.Path | None, read_text: ReadText
) -> list[Dependency]:
    found = []
    for path in files:
        if pathlib.PurePath(path).name == "CMakeLists.txt" or path.endswith(".cmake"):
            text = read_text(root / path) or ""
            found += [_dependency(call, text, path, folder) for call in _CALL.finditer(text)]
    return sorted((each for each in found if each is not None), key=lambda each: each.name.lower())


def _dependency(call: re.Match, text: str, path: str, folder: pathlib.Path | None) -> Dependency | None:
    words = words_of(text, call.end())
    if not words:
        return None
    said = {word.upper(): after for word, after in zip(words, words[1:], strict=False) if word.isupper()}
    name, source, version = words[0], _first(said, _WHERE), _first(said, _WHICH)
    if call.group(1).lower() == "cpmaddpackage":
        name = said.get("NAME", "")
        if not name:  # CPMAddPackage("gh:fmtlib/fmt#10.1.0")
            name, source, version = _short(words[0])
    if "GITHUB_REPOSITORY" in said and source == said["GITHUB_REPOSITORY"]:
        source = _SHORT["gh"] + source
    # Both put it there, in lower case; a name with a "/" or ".." is no folder of theirs.
    there = folder is not None and re.fullmatch(r"[\w.+-]+", name) and (folder / "_deps" / f"{name.lower()}-src").is_dir()
    return Dependency(name, source, version, path, text.count("\n", 0, call.start(1)), bool(there))


def words_of(text: str, at: int) -> list[str]:
    words: list[str] = []
    for found in _WORD.finditer(text, at):
        quoted, end, plain = found.groups()
        if end or len(words) == _MOST_WORDS:
            break
        if quoted is not None or plain is not None:
            words.append(quoted if quoted is not None else plain)
    return words


def _first(said: dict[str, str], keys: tuple[str, ...]) -> str:
    return next((said[key] for key in keys if key in said), "")


def _short(address: str) -> tuple[str, str, str]:
    source, _, version = address.partition("#")
    if not version:
        source, _, version = address.rpartition("@") if "@" in address else (address, "", "")
    host, colon, rest = source.partition(":")
    name = source.rstrip("/").rpartition("/")[2].removesuffix(".git") or source
    return name, _SHORT[host] + rest if colon and host in _SHORT else source, version
