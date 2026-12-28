"""The paths a meson.build or a CMakeLists.txt puts together from its own simple variables and lists: `src_dir / 'a.cpp'`,
`${SRC_DIR}/a.cpp`, or the items of a list that `foreach` gives a folder. What to write once one of these files has another name."""

from __future__ import annotations

import itertools
import posixpath
import re
from collections.abc import Callable, Iterable, Iterator
from typing import NamedTuple

_MOST_PATHS = 20_000  # of one file, each item of a list counted
_MOST_ITEMS = 2000  # of a list
_LONGEST, _MOST_PIECES = 1000, 20  # letters and pieces of a path: a short file can name a long text many times

Span = tuple[int, int]
Move = Callable[[str], str | None]  # a path's new name, None when it stays


class _Value(NamedTuple):
    """A variable's, or one item of a list's; `span` is where its text is written, without quotes."""

    text: str
    span: Span | None = None  # None: put together, or known without the file


class _Piece(NamedTuple):
    text: str
    span: Span  # with its quotes, if any
    inside: Span  # without
    value: _Value | None = None  # of the variable it names
    of_list: bool = False


Path = tuple[_Piece, ...]
Names = dict[str, list[_Value] | None]  # None: given more than once, or not simple


def meson_edits(text: str, move: Move) -> tuple[dict[Span, str], bool]:
    """The edits, by place, and whether a path was found that no edit could put right."""
    return _edits(_meson_paths(text), move, "/", "'{}'".format)


def cmake_edits(text: str, move: Move, at_top: bool) -> tuple[dict[Span, str], bool]:
    """`at_top`: whether it is the project's own CMakeLists.txt."""
    return _edits(_cmake_paths(text, at_top), move, "", str)


def _edits(paths: Iterable[Path], move: Move, glue: str, quoted: Callable[[str], str]) -> tuple[dict[Span, str], bool]:
    edits: dict[Span, str] = {}
    all_done = True
    for path in filter(_is_short, itertools.islice(paths, _MOST_PATHS)):
        before = glue.join(piece.text for piece in path)
        after = move(posixpath.normpath(before))
        if after is None:
            continue
        found = _edits_of(path, f"./{after}" if before.startswith("./") else after, move, glue, quoted)
        all_done = all_done and found is not None
        edits |= found or {}
    return edits, all_done


def _edits_of(path: Path, wanted: str, move: Move, glue: str, quoted: Callable[[str], str]) -> dict[Span, str] | None:
    """What makes `path` say `wanted`: the variables of a folder that moved follow it, and the end is written again."""
    edits, texts = {}, []
    for piece in path:
        now = _moved_value(piece, move)
        if now is not None and piece.value.span is not None:
            edits[piece.value.span] = now
        texts.append(piece.text if now is None else now)
    if posixpath.normpath(glue.join(texts)) == posixpath.normpath(wanted):
        return edits
    for kept in reversed(range(len(path))):
        start = "".join(text + glue for text in texts[:kept])
        if not wanted.startswith(start):
            continue
        rest, first, last = wanted[len(start) :], path[kept], path[-1]
        if first.text.startswith("/") and not rest.startswith("/"):
            continue
        if first is last and first.value is not None and first.value.span is not None:
            return {**edits, first.value.span: rest}
        if any(piece.of_list for piece in path):
            return None  # the other items of the list go through the same lines
        return {**edits, first.inside: rest} if first is last and first.value is None else {**edits, (first.span[0], last.span[1]): quoted(rest)}
    return None


def _moved_value(piece: _Piece, move: Move) -> str | None:
    """What a variable gives once its own lines are changed: those that put a path together are a path of their own."""
    if piece.value is None:
        return None
    after = move(posixpath.normpath(piece.text))
    return f"./{after}" if after and piece.text.startswith("./") else after


def _is_short(path: Path) -> bool:
    return sum(len(piece.text) for piece in path) <= _LONGEST


def _put_together(paths: Iterator[Path], glue: str) -> _Value | None:
    """The value of a variable that is one path, not a list of them."""
    first = list(itertools.islice(paths, 2))
    if len(first) != 1 or not _is_short(first[0]):
        return None
    return _Value(glue.join(piece.text for piece in first[0]))


def _each(pieces: Iterable[list[_Piece]]) -> Iterator[Path]:
    """The path for each item of the lists in it; none when a piece is not known, or there are too many."""
    known = list(itertools.islice(pieces, _MOST_PIECES + 1))
    return itertools.product(*known) if len(known) <= _MOST_PIECES and all(known) else iter(())


def _short(values: list[_Value]) -> list[_Value] | None:
    """The values of a variable, None when it is no simple one."""
    return values if 0 < len(values) <= _MOST_ITEMS and all(len(value.text) <= _LONGEST for value in values) else None


# Meson

_TERM = r"(?:'[^'\\\n]*+'|[A-Za-z_]\w*+)"
_MESON_STRING = re.compile(r"'([^'\\\n]*+)'")
_MESON_PATH = re.compile(rf"(?<![\w.'/]){_TERM}(?:\s*+/\s*+{_TERM})++")
_GOES_ON = re.compile(r"\s*+[(\[.']")  # a call, an item: not the last term's own value
_JOIN_PATHS = re.compile(rf"\bjoin_paths\(\s*+(?P<terms>(?:{_TERM}\s*+,\s*+)++{_TERM})\s*+,?\s*+\)")
_MESON_TERM = re.compile(_TERM)
_MESON_GIVEN = re.compile(r"^[ \t]*+([A-Za-z_]\w*+)[ \t]*+(\+?=)(?!=)[ \t]*+(\[[^\[\]]*+\]|[^\n]*+)", re.MULTILINE)
_FOREACH = re.compile(r"^[ \t]*+foreach[ \t]++(\w++)[ \t]*+:[ \t]*+(\[[^\[\]]*+\]|\w++)", re.MULTILINE)
_MESON_COMMENT = re.compile(r"'(?:[^'\\\n]|\\.)*+'|(#[^\n]*+)")


def _blanked(pattern: re.Pattern, text: str) -> str:
    """The text with its comments, the first group of `pattern`, as blanks: each place is still the same."""
    return pattern.sub(lambda m: " " * len(m[0]) if m[1] else m[0], text)


def _meson_paths(text: str) -> Iterator[Path]:
    code = _blanked(_MESON_COMMENT, text)
    names = _meson_names(code)
    for match in _MESON_PATH.finditer(code):
        if not _GOES_ON.match(code, match.end()):
            yield from _meson_path(names, match[0], match.start())
    for match in _JOIN_PATHS.finditer(code):
        yield from _meson_path(names, match["terms"], match.start("terms"))


def _meson_path(names: Names, terms: str, start: int) -> Iterator[Path]:
    return _each(_meson_piece(names, term[0], start + term.start()) for term in _MESON_TERM.finditer(terms))


def _meson_piece(names: Names, term: str, start: int) -> list[_Piece]:
    """[] for a name that is not known."""
    span = start, start + len(term)
    if term.startswith("'"):
        return [_Piece(term[1:-1], span, (span[0] + 1, span[1] - 1))]
    values = names.get(term) or []
    return [_Piece(value.text, span, span, value, len(values) > 1) for value in values]


def _meson_names(code: str) -> Names:
    names: Names = {}
    for match in _MESON_GIVEN.finditer(code):
        names[match[1]] = _meson_values(names, match[3].strip(), match.start(3)) if match[1] not in names and match[2] == "=" else None
    for match in _FOREACH.finditer(code):
        names[match[1]] = _meson_values(names, match[2], match.start(2)) if match[1] not in names else None
    return names


def _meson_values(names: Names, said: str, start: int) -> list[_Value] | None:
    if said.startswith("["):
        items = [_Value(item[1], (start + item.start(1), start + item.end(1))) for item in _MESON_STRING.finditer(said)]
        return _short(items) if not _MESON_STRING.sub("", said[1:-1]).replace(",", "").strip() else None
    if match := _MESON_STRING.fullmatch(said):
        return _short([_Value(match[1], (start + 1, start + len(said) - 1))])
    if re.fullmatch(r"\w+", said):
        return names.get(said)
    whole = _put_together(_meson_path(names, said, start), "/") if _MESON_PATH.fullmatch(said) else None
    return [whole] if whole else None


# CMake

_CMAKE_COMMENT = re.compile(r'"(?:[^"\\]|\\.)*+"|(#[^\n]*+)', re.DOTALL)
_COMMAND = re.compile(r'(?<![\w$])(\w++)[ \t]*+\(((?:"(?:[^"\\]|\\.)*+"|[^"()]|\([^()]*+\))*+)\)', re.DOTALL)
_ARGUMENT = re.compile(r'"((?:[^"\\]|\\.)*+)"|([^\s"()]++)', re.DOTALL)
_REFERENCE = re.compile(r"\$\{([^${}]*+)\}")
_HERE = ("CMAKE_CURRENT_SOURCE_DIR", "CMAKE_CURRENT_LIST_DIR")
_TOP = ("CMAKE_SOURCE_DIR", "PROJECT_SOURCE_DIR")


class _Argument(NamedTuple):
    text: str
    start: int


def _is_prepend(arguments: list[_Argument]) -> bool:
    """Whether it puts a prefix before each item of a list, which is the one form of `list` that the paths here follow."""
    return [each.text for each in arguments[:1] + arguments[2:3]] == ["TRANSFORM", "PREPEND"] and len(arguments) == 4


def _cmake_paths(text: str, at_top: bool) -> Iterator[Path]:
    commands = [
        (match[1].lower(), [_Argument(m[1] if m[2] is None else m[2], match.start(2) + m.start(1 if m[2] is None else 2)) for m in _ARGUMENT.finditer(match[2])])
        for match in _COMMAND.finditer(_blanked(_CMAKE_COMMENT, text))
    ]
    names = _cmake_names(commands, at_top)
    for command, arguments in commands:
        for argument in arguments:
            if "${" in argument.text:
                yield from _cmake_path(names, argument)
        if command == "list" and _is_prepend(arguments):
            prefix, given = arguments[3], names.get(arguments[1].text)
            if given and "$" not in prefix.text:
                before = _literal(prefix.text, prefix.start)
                yield from ((before, _Piece(value.text, before.span, before.span, value, True)) for value in given)


def _cmake_path(names: Names, argument: _Argument) -> Iterator[Path]:
    return _each(_cmake_pieces(names, argument))


def _cmake_pieces(names: Names, argument: _Argument) -> Iterator[list[_Piece]]:
    at = 0
    for match in _REFERENCE.finditer(argument.text):
        if match.start() > at:
            yield [_literal(argument.text[at : match.start()], argument.start + at)]
        span = argument.start + match.start(), argument.start + match.end()
        values = names.get(match[1]) or []
        yield [_Piece(value.text, span, span, value, len(values) > 1) for value in values]
        at = match.end()
    if at < len(argument.text):
        yield [_literal(argument.text[at:], argument.start + at)]


def _literal(text: str, start: int) -> _Piece:
    span = start, start + len(text)
    return _Piece(text, span, span)


def _cmake_names(commands: list[tuple[str, list[_Argument]]], at_top: bool) -> Names:
    names: Names = {name: [_Value(".")] for name in (*_HERE, *(_TOP if at_top else ()))}
    for command, arguments in commands:
        if command in ("set", "foreach") and arguments:
            name = arguments[0].text
            names[name] = _cmake_values(names, arguments[1:]) if name not in names else None
        elif command == "list" and len(arguments) > 1 and not _is_prepend(arguments):
            names[arguments[1].text] = None
        elif command in ("unset", "option") and arguments:
            names[arguments[0].text] = None
    return names


def _cmake_values(names: Names, arguments: list[_Argument]) -> list[_Value] | None:
    words = [argument.text for argument in arguments]
    if {"CACHE", "PARENT_SCOPE", "RANGE"} & set(words):
        return None
    if words[:2] == ["IN", "LISTS"]:
        return names.get(words[2]) if len(words) == 3 else None
    values = []
    for argument in arguments[2 if words[:2] == ["IN", "ITEMS"] else 0 :]:
        if "$" not in argument.text:
            values.append(_Value(argument.text, (argument.start, argument.start + len(argument.text))))
        elif (name := _REFERENCE.fullmatch(argument.text)) and names.get(name[1]):
            values += names[name[1]]
        elif whole := _put_together(_cmake_path(names, argument), ""):
            values.append(whole)
        else:
            return None
        if len(values) > _MOST_ITEMS:
            return None
    return _short(values)
