"""Find in files: what is searched for, where, and the lines found. No window here."""

import fnmatch
import itertools
import pathlib
import stat
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field

import regex  # unlike re, it has a time limit, and searches without stopping the other threads

from candide.core.files import save_text

PREFIX = "%"
LIMIT = 200
MAX_BYTES = 2_000_000
FILE_SECONDS = 2.0  # what a pattern may take in one file
_DOLLAR_GROUP = regex.compile(r"\$(\d+)")
_WIDTH = 100
_BEFORE = 30  # characters kept before a match far into a long line


class BadPattern(ValueError):
    """The regular expression does not read, or takes too long; the message is for the user."""


@dataclass(frozen=True)
class Wanted:
    needle: str
    case: bool = False
    words: bool = False
    regex: bool = False


@dataclass(frozen=True)
class Hit:
    path: str
    line: int  # 0-based, as PRISM's blocks
    byte: int  # UTF-8 offset of the line's first match
    text: str
    count: int = 1  # matches starting in the line
    said: str = ""  # about it, before the line


def text_query(query: str) -> str | None:
    """The text searched for in `query`, or None when it searches something else."""
    return query[len(PREFIX) :] if query.startswith(PREFIX) else None


def pattern_of(wanted: Wanted) -> regex.Pattern | None:
    """None when nothing is searched for. Raises BadPattern."""
    if not wanted.needle:
        return None
    body = wanted.needle if wanted.regex else regex.escape(wanted.needle, literal_spaces=True)
    if wanted.words:
        body = rf"(?<!\w)(?:{body})(?!\w)"
    try:
        return regex.compile(body, regex.MULTILINE | (0 if wanted.case else regex.IGNORECASE))
    except regex.error as error:
        raise BadPattern(f"Not a regular expression: {error.msg}") from error


def matches(text: str, pattern: regex.Pattern) -> Iterator[regex.Match]:
    """The matches that hold something. Raises BadPattern when they take too long to find."""
    try:
        for match in pattern.finditer(text, timeout=FILE_SECONDS, concurrent=True):
            if match.end() > match.start():
                yield match
    except TimeoutError as error:
        raise BadPattern("This regular expression takes too long") from error


def find(texts: Iterable[tuple[str, str]], pattern: regex.Pattern | None, limit: int = LIMIT) -> list[Hit]:
    """The first `limit` lines with a match, in the order given: one hit per line."""
    return [] if pattern is None else list(itertools.islice(hits_in(texts, pattern), limit))


def hits_in(texts: Iterable[tuple[str, str]], pattern: regex.Pattern) -> Iterator[Hit]:
    """The lines with a match, as they are found."""
    for path, text in texts:
        yield from _hits(path, text, pattern)


def _hits(path: str, text: str, pattern: regex.Pattern) -> Iterator[Hit]:
    line, line_start, line_end = 0, 0, -1  # of the line `starts` are in
    starts: list[int] = []

    def hit() -> Hit:
        written = text[line_start:line_end]
        return Hit(path, line, len(written[: starts[0] - line_start].encode()), written, len(starts))

    for match in matches(text, pattern):
        if match.start() > line_end:
            if starts:
                yield hit()
            # Counted from the last line, not from the top: a file with many matches is read once.
            line += text.count("\n", line_start, match.start())
            line_start = text.rfind("\n", 0, match.start()) + 1
            line_end = text.find("\n", match.start())
            line_end = len(text) if line_end < 0 else line_end
            starts = []
        starts.append(match.start())
    if starts:
        yield hit()


def replacer_of(wanted: Wanted, new: str) -> Callable[[regex.Match], str]:
    """What takes a match's place: `new`, where a regular expression's groups are $1 or \\1. Raises BadPattern."""
    if not wanted.regex:
        return lambda _match: new
    template = _DOLLAR_GROUP.sub(r"\\g<\1>", new)
    try:
        regex.compile(f"{wanted.needle}|").match("").expand(template)  # read now, before any file changes
    except (regex.error, IndexError) as error:
        raise BadPattern(f"Cannot replace with this: {error}") from error
    return lambda match: match.expand(template)


def replaced(text: str, pattern: regex.Pattern, lines: Collection[int], new: Callable[[regex.Match], str]) -> tuple[str, int]:
    """`text` with the matches that start in `lines` replaced, and how many. Raises BadPattern."""
    kept, end, line, at, count = [], 0, 0, 0, 0
    for match in matches(text, pattern):
        line += text.count("\n", at, match.start())
        at = match.start()
        if line in lines:
            kept += [text[end : match.start()], new(match)]
            end = match.end()
            count += 1
    return "".join([*kept, text[end:]]), count


@dataclass
class Written:
    """What a replacement did to the files on disk: enough to take it back."""

    count: int = 0
    files: dict[str, tuple[bytes, bytes]] = field(default_factory=dict)  # by path: what was there, what is
    failed: list[str] = field(default_factory=list)


def replace_on_disk(root: pathlib.Path, lines: dict[str, set[int]], pattern: regex.Pattern, new) -> Written:
    """Replaces in the files of `lines`, by path. `failed` ones are left as they were: they cannot be
    read or written, are not UTF-8, or are reached through a link."""
    done, root = Written(), root.resolve()
    for path, wanted in lines.items():
        if (root / path).resolve() != root / path:  # a cloned project's link could lead to any file
            done.failed.append(path)
            continue
        try:
            before = (root / path).read_bytes()
            old = _plain_ends(before.decode("utf-8"))
            text, count = replaced(old, pattern, wanted, new)
            if text != old:
                save_text(root / path, text)
                done.files[path] = before, (root / path).read_bytes()
            done.count += count
        except (OSError, UnicodeDecodeError, BadPattern):
            done.failed.append(path)
    return done


def put_back(root: pathlib.Path, files: dict[str, tuple[bytes, bytes]]) -> list[str]:
    """The files of a `Written` as they were before it; those that changed since are left, and told."""
    kept, root = [], root.resolve()
    for path, (before, after) in files.items():
        file = root / path
        try:
            if file.resolve() != file or file.read_bytes() != after:
                kept.append(path)
            else:
                file.write_bytes(before)
        except OSError:
            kept.append(path)
    return kept


def files_in(files: Iterable[str], where: str, ignored: Iterable[str] = ()) -> list[str]:
    """The `files` that `where` asks for: folders, names or patterns with commas between
    ("src, *.py, !tests"). "!" leaves out; nothing asked for is every file. The `ignored` (a folder
    ends in "/") are left out too, unless a path ("./build") asks for a place."""
    asked = [part.strip() for part in where.split(",") if part.strip(" !")]
    taken = [part for part in asked if not part.startswith("!")]
    left_out = [part[1:].strip() for part in asked if part.startswith("!")]
    if not any(_is_path(part) for part in taken):
        files = _without(files, ignored)
    return [
        path
        for path in files
        if (not taken or any(_is_in(path, part) for part in taken)) and not any(_is_in(path, part) for part in left_out)
    ]


def _is_path(part: str) -> bool:
    return "/" in part.rstrip("/")


def _without(files: Iterable[str], ignored: Iterable[str]) -> Iterator[str]:
    ignored = set(ignored)
    folders = {path for path in ignored if path.endswith("/")}
    for path in files:
        above = (path[: at + 1] for at, letter in enumerate(path) if letter == "/")
        if path not in ignored and not any(folder in folders for folder in above):
            yield path


def _is_in(path: str, part: str) -> bool:
    """`part` is a path from the project's folder ("./src", "src/ui"), or a name anywhere ("src")."""
    if _is_path(part):
        part = part.removeprefix("./").strip("/")
        return path == part or path.startswith(f"{part}/") or fnmatch.fnmatchcase(path, part)
    return any(fnmatch.fnmatchcase(name, part.strip("/")) for name in path.split("/"))


def workspace_texts(
    root: pathlib.Path, files: Iterable[str], open_text: Callable[[str], str | None]
) -> Iterator[tuple[str, str]]:
    """Each file's text: the open buffer's (unsaved edits too), else the file's; binary files,
    files over MAX_BYTES, unreadable ones and links (their file has its own name) are skipped."""
    for path in files:
        text = open_text(path)
        if text is None:
            text = _read(root / path)
        if text is not None:
            yield path, text


def _read(path: pathlib.Path) -> str | None:
    try:
        found = path.lstat()
        if stat.S_ISLNK(found.st_mode) or found.st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    return _plain_ends(data.decode("utf-8", errors="replace"))


def _plain_ends(text: str) -> str:
    """As the editor opens a file: its places count lines the same way."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def snippet(hit: Hit) -> str:
    """The line, short enough for a row, with its first match in it."""
    at = len(hit.text.encode()[: hit.byte].decode())
    text = hit.text.strip()
    at -= len(hit.text) - len(hit.text.lstrip())
    if at > _WIDTH - _BEFORE:
        text = "…" + text[at - _BEFORE :]
    return hit.said + (text if len(text) <= _WIDTH else text[: _WIDTH - 1] + "…")


def use_label(hit: Hit) -> str:
    """The code before the folder, which may be long: a popup cuts the end."""
    folder, _, name = hit.path.rpartition("/")
    return f"{name}:{hit.line + 1}  {snippet(hit)}" + (f"  ({folder})" if folder else "")


def hit_label(hit: Hit) -> str:
    return f"{hit.path}:{hit.line + 1}  {snippet(hit)}"
