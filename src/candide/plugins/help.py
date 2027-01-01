"""The manual, for an agent that looks for how Candide does something: the pages the user reads, in the installed package too."""

from __future__ import annotations

import functools
import pathlib
import re

from candide.core.core import Core

_PACKAGE = pathlib.Path(__file__).parent.parent
_MOST = 8  # sections
_HEADING = re.compile(r"^#{1,4} +(.+)$")
_PICTURE = re.compile(r"^!\[.*\]\(.*\)\n?", re.MULTILINE)


def folder() -> pathlib.Path:
    """In a wheel beside the code; in a checkout where it is written."""
    shipped = _PACKAGE / "manual"
    return shipped if shipped.is_dir() else _PACKAGE.parent.parent / "docs" / "manual"


@functools.cache
def pages() -> dict[str, str]:
    return {file.stem: _PICTURE.sub("", file.read_text(encoding="utf-8")) for file in sorted(folder().glob("*.md"))}


def page(name: str) -> str:
    """A page of Candide's manual, by the name help.search gives."""
    found = pages().get(name.removesuffix(".md"))
    if found is None:
        raise ValueError(f"no page is called {name!r}: {', '.join(pages())}")
    return found


def search(words: str) -> str:
    """Finds the parts of Candide's manual about these words: how something is done in Candide, and with which command, menu or file."""
    wanted = [word.casefold() for word in re.findall(r"[\w.]+", words)]
    if not wanted:
        raise ValueError(f"say what to look for; the pages are {', '.join(pages())}")
    ranked = sorted(
        ((score, name, heading, text) for name, whole in pages().items() for heading, text in _sections(whole) if (score := _score(wanted, heading, text))),
        key=lambda each: -each[0],
    )
    if not ranked:
        return f"Nothing in the manual about {words}. Its pages: {', '.join(pages())}"
    return "\n\n".join(f"[{name}] {heading}\n{text.strip()}" for _score_, name, heading, text in ranked[:_MOST])


def _score(wanted: list[str], heading: str, text: str) -> float:
    """How many of the words are there, and first those that a heading has."""
    heading, text = heading.casefold(), text.casefold()
    there = sum(word in text or word in heading for word in wanted)
    return there + sum(word in heading for word in wanted) / 2 if 2 * there > len(wanted) else 0


def _sections(whole: str) -> list[tuple[str, str]]:
    found, heading, lines, in_code = [], "", [], False
    for line in whole.splitlines():
        in_code ^= line.startswith("```")
        if not in_code and (match := _HEADING.match(line)):
            found.append((heading, "\n".join(lines)))
            heading, lines = match[1], []
        else:
            lines.append(line)
    return [each for each in [*found, (heading, "\n".join(lines))] if each[1].strip()]


def activate(core: Core):
    core.commands.command("help.search")(search)
    core.commands.command("help.page")(page)
