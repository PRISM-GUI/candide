"""The user's own snippets: a text under a short name, for one language or for all, with places to fill in as language servers
write them (`for ${1:x} in ${2:xs}:`, and `$0` where the caret ends)."""

from __future__ import annotations

import pathlib
import re
import textwrap
from collections.abc import Iterable
from dataclasses import dataclass

from candide.core.code_model import Completion
from candide.core.kept_by_name import KeptByName

_NAME = re.compile(r"[\w-]+")
_WORD_BEFORE = re.compile(r"\w+$")
_DETAIL = "your snippet"


@dataclass(frozen=True)
class Snippet:
    text: str
    language: str = ""  # its name; "": every language


def kept_snippets(file: pathlib.Path | None) -> KeptByName[Snippet]:
    """By `language:name`: a name may be kept once for each language."""
    return KeptByName(file, _read)


def key_of(name: str, language: str) -> str:
    return f"{language}:{name}"


def name_of(key: str) -> str:
    return key.partition(":")[2]


def is_name(name: str) -> bool:
    """What is typed to have it: a word, that may have a dash."""
    return _NAME.fullmatch(name) is not None


def for_language(kept: dict[str, Snippet], language: str | None) -> dict[str, Snippet]:
    """Those of the language first."""
    own = {key: each for key, each in kept.items() if each.language and each.language == language}
    return own | {key: each for key, each in kept.items() if not each.language}


def completions(kept: dict[str, Snippet], language: str | None, before: str) -> list[Completion]:
    """Those whose name starts as the word that ends `before`, the caret's line up to it; all of them after no word."""
    word = found[0] if (found := _WORD_BEFORE.search(before)) else ""
    return [
        Completion(name_of(key), each.text, _DETAIL, True)
        for key, each in for_language(kept, language).items()
        if name_of(key).lower().startswith(word.lower())
    ]


def from_code(text: str, width: int) -> str:
    """A piece of code as a snippet: without its margin, with a tab for each step of indentation (it becomes the file's own),
    and with what means something in a snippet written as itself."""
    plain = textwrap.dedent(text).strip("\n")
    return "\n".join(_with_tabs(escaped(line), width) for line in plain.split("\n"))


def escaped(text: str) -> str:
    """What means something in a snippet, written as itself."""
    return re.sub(r"([\\$}])", r"\\\1", text)


def _with_tabs(line: str, width: int) -> str:
    rest = line.lstrip(" ")
    steps, left = divmod(len(line) - len(rest), max(width, 1))
    return "\t" * steps + " " * left + rest


def shown(text: str) -> str:
    """In a row of a list: its first line."""
    lines: Iterable[str] = (line.strip() for line in text.splitlines())
    first = next(filter(None, lines), "")
    return f"{first} \u2026" if len(text.strip().splitlines()) > 1 else first


def _read(entry: dict) -> Snippet | None:
    text, language = entry.get("text"), entry.get("language", "")
    return Snippet(text, language) if isinstance(text, str) and text and isinstance(language, str) else None
