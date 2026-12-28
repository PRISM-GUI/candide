"""How a file is shown: the colours of its language, and whether it has a page beside its text."""

from __future__ import annotations

import pathlib

import prism

from candide.core.core import Core
from candide.ui.git_view import DIFF_LANGUAGE

_EXTENSIONS = {
    ".c": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".toml": "toml",
    ".ini": "toml",
    ".md": "markdown",
    ".markdown": "markdown",
}
_WRITTEN_AS = {".overlay": ".dts", ".conf": ".ini"}  # where no definition of colours names the first
_DIFF_ENDINGS = (".diff", ".patch")


def highlight_of(core: Core, path: str) -> str:
    language = core.languages.for_path(path)
    if language is not None and language.highlight:
        return language.highlight
    if path.lower().endswith(_DIFF_ENDINGS):
        return DIFF_LANGUAGE
    file = pathlib.PurePath(path)
    if prism.has_syntax and (name := prism.syntax_for(file.name) or prism.syntax_for(f"x{_WRITTEN_AS.get(file.suffix, '')}")):
        return name
    return _EXTENSIONS.get(file.suffix.lower(), "")


def is_markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))
