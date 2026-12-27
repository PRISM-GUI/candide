"""What notes and web sites write in Markdown beyond GitHub's, made into it: the settings above a page, and links by the name of
a page, `[[Page#Heading|words]]` and `![[picture.png]]`, as Obsidian and Quartz have them.

https://help.obsidian.md/links"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable
from urllib.parse import quote

_SETTINGS = re.compile(r"\A(?P<mark>---|\+\+\+)[ \t]*\n(?P<said>(?=[^\n]*\w).*?)\n(?P=mark)[ \t]*(?=\n|\Z)", re.DOTALL)
_IN = {"---": "yaml", "+++": "toml"}
_LINK = re.compile(
    r"(?P<code>^[ \t>]*(?P<fence>`{3,}|~{3,}).*?(?:^[ \t>]*(?P=fence)|\Z)|(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`))"
    r"|(?P<shown>!?)\[\[(?P<page>[^\[\]|#\n\\]*)(?:#(?P<heading>[^\[\]|\n\\]+))?(?:\\?\|(?P<words>[^\[\]\n]*))?\]\]",
    re.DOTALL | re.MULTILINE,
)
_WORDS_OF_A_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_SIZE = re.compile(r"\d+(?:x\d+)?")  # `![[a.png|300]]`: its width


def as_github(markdown: str, files: Callable[[], Iterable[str]]) -> str:
    """The lines stay as many. `files`: those of the project; a link that names none of them stays as it is written."""
    if markdown.startswith(tuple(_IN)):
        markdown = _SETTINGS.sub(_in_a_block, markdown, count=1)
    return _with_links(markdown, files) if "[[" in markdown else markdown


def slug_of(words: str) -> str:
    """A heading's name in a link, as GitHub makes it: lower case, dashes for spaces, no punctuation."""
    said = _WORDS_OF_A_LINK.sub(r"\1", words).strip().lower()
    return re.sub(r"[^\w\- ]", "", said).replace(" ", "-")


def _in_a_block(found: re.Match) -> str:
    fence = "~~~~" if "```" in found["said"] else "```"
    return f"{fence}{_IN[found['mark']]}\n{found['said']}\n{fence}"


def _with_links(markdown: str, files: Callable[[], Iterable[str]]) -> str:
    named = {_wanted(found["page"]) for found in _LINK.finditer(markdown) if found["page"]}
    places = _places_of(named, files()) if named else {}

    def said(found: re.Match) -> str:
        path = places.get(_wanted(found["page"] or ""))
        if found["code"] or (path is None and (found["page"] or not found["heading"])):
            return found[0]
        # a heading in a heading is `#one#two`: the last is where it goes
        address = (f"/{quote(path)}" if path else "") + (f"#{quote(slug_of(found['heading'].rpartition('#')[2]))}" if found["heading"] else "")
        words = (found["words"] or "").strip()
        if found["shown"] and not address.partition("#")[0].endswith(".md"):
            return f"![{'' if _SIZE.fullmatch(words) else words}]({address})"
        return f"[{words or (found['page'] or '') + ('#' if path and found['heading'] else '') + (found['heading'] or '')}]({address})"

    return _LINK.sub(said, markdown)


def _wanted(page: str) -> str:
    """Without its ending when it is a page: `Guide` and `Guide.md` are one."""
    return posixpath.normpath(page.strip().lower().removesuffix(".md")).lstrip("/") if page.strip() else ""


def _places_of(named: set[str], files: Iterable[str]) -> dict[str, str]:
    """The nearest to the top of each: one is named by its file, or by the end of its path."""
    last = {}
    for name in named:
        last.setdefault(posixpath.basename(name), []).append(name)
    found: dict[str, str] = {}
    for path in files:
        low = path.lower().removesuffix(".md")
        for name in last.get(posixpath.basename(low), ()):
            nearer = name not in found or (path.count("/"), path) < (found[name].count("/"), found[name])
            if nearer and (low == name or low.endswith(f"/{name}")):
                found[name] = path
    return found
