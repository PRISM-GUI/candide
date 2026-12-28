"""reStructuredText turned into Markdown, for the preview shown beside the text."""

from __future__ import annotations

import contextlib
import io
import posixpath
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

_LOCK = threading.Lock()  # docutils keeps its directive and role registers in global dicts

MAX_INCLUDE = 5  # how deep `include` may nest, the page itself not counted
MAX_INCLUDED = 100  # how many files a page may include, each time counted
MAX_TAKEN = 2_000_000  # characters of them all
MAX_LINE = 10_000  # characters: docutils shows nothing of a page with a longer line

_SETTINGS = {
    "file_insertion_enabled": False,  # nothing is read but through `read`
    "raw_enabled": False,
    "report_level": 5,
    "halt_level": 5,
    "_disable_config": True,
    "input_encoding": "unicode",
    "doctitle_xform": False,
    "sectsubtitle_xform": False,
    "stylesheet": None,
    "stylesheet_path": None,
    "language_code": "en",
}

_DIRECTIVE = re.compile(r"^[ \t]*\.\.[ \t]+([A-Za-z0-9][\w:+.-]{0,80})::", re.MULTILINE)
_ROLE = re.compile(r":([A-Za-z0-9][\w:+.-]{0,80}):`")
_SCHEME = re.compile(r"[A-Za-z][\w+.-]*:")


@dataclass
class Context:
    """What the directives and the writer share during one call of `markdown_of`."""

    path: str
    read: Callable[[str], str | None]
    know: Callable[[str], None]  # gives the directives and roles a text names, and nothing defines, a way to be shown
    language: str = ""  # the language `highlight` set, while writing
    labels: dict = field(default_factory=dict)  # a target's name -> its node, filled by the writer
    ids: dict = field(default_factory=dict)  # a node's id -> the node
    footnotes: dict = field(default_factory=dict)  # id(footnote node) -> its number
    include_stack: list = field(default_factory=list)  # the files `include` reads, the page first
    included: int = 0  # how many files were put in the page so far
    room: int = MAX_TAKEN  # characters they may still take

    def taken(self, full: str) -> str | None:
        """The text of a file that goes in the page; None once there are too many, or too much."""
        if self.included == MAX_INCLUDED or self.room <= 0:
            return None
        self.included += 1
        text = self.read(full)
        if text is None or _has_too_long_lines(text):
            return None
        self.room -= len(text)
        return text if self.room >= 0 else None


def markdown_of(text: str, path: str = "", read: Callable[[str], str | None] = lambda _path: None) -> str:
    """The Markdown of the reStructuredText `text` of the project file `path` (posix, relative).

    `read` gives the text of another file of the project by such a path, None when it is not there.
    Never raises: a text that cannot be parsed comes back as itself in a fence.
    """
    try:
        return _markdown_of(text, path, read or (lambda _path: None))
    except Exception:
        return _fenced(text)


def _has_too_long_lines(text: str) -> bool:
    return any(len(line) > MAX_LINE for line in text.split("\n"))


def _markdown_of(text: str, path: str, read: Callable[[str], str | None]) -> str:
    if _has_too_long_lines(text):
        return _fenced(text)

    from docutils.core import publish_doctree
    from docutils.parsers.rst import directives, languages, roles

    from candide.core import rst_directives, rst_writer

    def is_known(find: Callable, *asked) -> bool:
        try:
            return find(*asked)[0] is not None
        except Exception:  # docutils says it is unknown to the page's reporter: there is none here
            return False

    def know(words: str) -> None:
        for name in {found[1].lower() for found in _DIRECTIVE.finditer(words)}:
            if not is_known(directives.directive, name, english, None):
                directives.register_directive(name, rst_directives.fallback(name))
        for name in {found[1].lower() for found in _ROLE.finditer(words)}:
            if not is_known(roles.role, name, english, 0, None):
                roles.register_local_role(name, rst_directives.plain)

    ctx = Context(path, read, know, include_stack=[path] if path else [])
    with _LOCK, _kept(directives._directives), _kept(roles._roles):
        english = languages.get_language("en")
        directives._directives.update(rst_directives.directive_classes(ctx))
        roles._roles.update(rst_directives.role_functions(ctx))
        know(text)
        settings = {**_SETTINGS, "warning_stream": io.StringIO()}
        tree = publish_doctree(text, source_path=path or None, reader=rst_directives.reader(), settings_overrides=settings)
    return rst_writer.write(tree, ctx)


@contextlib.contextmanager
def _kept(register: dict):
    """What a page registers in docutils, which has one register for the whole process, is forgotten after it."""
    before = dict(register)
    try:
        yield
    finally:
        register.clear()
        register.update(before)


def resolve(path: str, target: str) -> str | None:
    """The project path of `target`, named from the file `path`; None when it leaves the project."""
    if not target or "\\" in target or "://" in target or _SCHEME.match(target):
        return None
    if target.startswith("/"):
        full = posixpath.normpath(target.lstrip("/"))
    else:
        full = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    if full in ("", ".") or full.startswith("..") or posixpath.isabs(full):
        return None
    return full


def relative(path: str, full: str) -> str:
    """`full` as a link target written from the file `path`, as the Markdown view reads it."""
    return posixpath.relpath(full, posixpath.dirname(path) or ".")


def title_of(text: str | None) -> str | None:
    """The first section title of a reStructuredText `text`, found by its underline."""
    if not text:
        return None
    lines = text.split("\n")
    for at, line in enumerate(lines):
        words = line.strip()
        if not words or at + 1 >= len(lines):
            continue
        under = lines[at + 1].strip()
        if len(under) >= max(2, len(words)) and len(set(under)) == 1 and under[0] in "=-~^\"+*#_'":
            return words
    return None


def slug(words: str) -> str:
    """A heading's name in a link, as GitHub makes it (the same rule as ui.page_links.slug_of)."""
    return re.sub(r"[^\w\- ]", "", words.strip().lower()).replace(" ", "-")


def fence_for(text: str) -> str:
    """A backquote fence long enough that no line of `text` can close it."""
    longest = max((len(found[0]) for found in re.finditer(r"^`+", text, re.MULTILINE)), default=0)
    return "`" * max(3, longest + 1)


def _fenced(text: str) -> str:
    fence = fence_for(text)
    return f"{fence}\n{text}\n{fence}\n"
