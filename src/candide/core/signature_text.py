"""What a function written in C, C++, JavaScript, TypeScript, Rust or Go takes and gives, read in its text: no language server is
asked, and nothing is compiled. No window here."""

from __future__ import annotations

import re
from typing import NamedTuple

from candide.core.python_source import CannotChange

_MOST_LINES = 60  # a header is read over
_OPENS, _CLOSES = "([{<", ")]}>"
_NOT_NAMES = {"if", "for", "while", "switch", "return", "catch", "sizeof", "decltype", "noexcept", "alignas", "explicit", "requires", "__attribute__", "declspec",
              "__declspec", "function", "do", "else", "new", "delete", "throw", "await", "typeof", "static_assert", "and", "or", "not"}
_KINDS = {"int", "char", "float", "double", "bool", "void", "long", "short", "unsigned", "signed", "auto", "const", "volatile", "size_t", "wchar_t"}
_SPECIFIERS = {"static", "inline", "constexpr", "consteval", "constinit", "virtual", "explicit", "extern", "friend", "export", "typedef", "mutable", "noexcept", "public",
               "private", "protected", "abstract", "async", "override", "default", "readonly", "get", "set", "declare", "register", "const", "__forceinline"}
_SCRIPTS = ("javascript", "typescript")
_OTHER_NAMES = {"rust": re.compile(r"\b(?:fn|struct|enum|trait|mod|type|const|static)\s+(\w+)"), "go": re.compile(r"\b(?:func\s*(?:\([^)]*\)\s*)?|type\s+|var\s+|const\s+)(\w+)")}
_GOES_WITH = re.compile(r"\s*(?:template\s*<.*>|\[\[.*\]\]|#!?\[.*\]|@\w[\w.]*(?:\(.*\))?|(?:static\s+|inline\s+)*(?:unsigned\s+)?[\w:]*\w[\s*&]*)$")
_STARTS = re.compile(r"[ \t]*(?!(?:public|private|protected)\b.*:[ \t]*(?:\n|$))(?:[\w~#*]|\[\[|::)")
_CLASSES = re.compile(r"\b(?:class|struct|enum(?:\s+class)?|union|interface|namespace|concept)\s+(?:\[\[.*?\]\]\s*)?(\w+)")


class Parameter(NamedTuple):
    name: str
    type: str = ""  # said only where the code cannot say it: in JavaScript


class Signature(NamedTuple):
    line: int  # where it begins, `template <...>` and decorators too
    name: str
    parameters: list[Parameter]
    gives: bool
    is_function: bool = True


def signature_at(lines: list[str], line: int, language: str) -> Signature:
    """Of the function whose header has the line `line`. CannotChange when there is none."""
    if (pattern := _OTHER_NAMES.get(language)) is not None:
        if (found := pattern.search(lines[line])) is None:
            raise _nothing()
        begin = _with_what_is_above(lines, line)
        return Signature(begin, found[1], [], False, re.search(r"\b(fn|func)\b", lines[line]) is not None)
    for begin in range(line, max(-1, line - _MOST_LINES), -1):  # the line may be inside its parentheses
        header = _header(lines, begin)
        if begin + header.count("\n") < line:
            break
        if not _STARTS.match(header) or not _holds(lines[begin:line], lines[line]):
            continue
        if (found := _function(header, language, "\n".join(lines[begin : begin + 400]))) is not None:
            return found._replace(line=_with_what_is_above(lines, begin))
    if (found := _CLASSES.search(lines[line])) is not None:
        return Signature(_with_what_is_above(lines, line), found[1], [], False, False)
    raise _nothing()


def _holds(above: list[str], line: str) -> bool:
    """Whether a header that begins `above` the line goes on there: in its parentheses, or with its name, as C is often written."""
    text = "\n".join(above)
    return not above or text.count("(") > text.count(")") or len(above) == 1 and "(" not in text and re.match(r"[\w:~]+\s*\(", line) is not None


def _nothing() -> CannotChange:
    return CannotChange("Put the caret on the first line of a function or of a class")


def _with_what_is_above(lines: list[str], line: int) -> int:
    """`template <class T>`, `[[nodiscard]]`, `#[test]`, `@decorator`, and what C writes on the line before the name: `static int`."""
    while line and _GOES_WITH.match(lines[line - 1]) and not re.match(r"\s*(?:else|do|return)\b", lines[line - 1]):
        line -= 1
    return line


def _header(lines: list[str], begin: int) -> str:
    """Up to its body, or its semicolon."""
    text, depth = "\n".join(lines[begin : begin + _MOST_LINES]), 0
    for at, letter in enumerate(text):
        if letter in "([":
            depth += 1
        elif letter in ")]":
            depth -= 1
        elif depth <= 0 and (letter == ";" or letter == "{" or text.startswith("=>", at)):
            return text[:at]
    return text


def _function(header: str, language: str, body: str) -> Signature | None:
    if (found := _list_of(header, language)) is None:
        return None
    name, open_at, close_at = found
    parts = [part for part in _split(header[open_at + 1 : close_at]) if part]
    before, after = header[: open_at], header[close_at + 1 :]
    if language in _SCRIPTS:
        parameters = [_script_parameter(part, language, at) for at, part in enumerate(parts)]
        return Signature(0, name, parameters, _script_gives(after, body[len(header) :], language))
    if re.search(r"\b(?:return|else|new|throw|co_return|co_await|co_yield|if|case|while|for|using)\b|(?:\.|->)\s*\w+$|(?<!operator)(?<!operator=)=", re.sub(r"<.*>", "", before)):
        return None
    parameters = [Parameter(found) for part in parts if (found := _c_name(part))]
    kind = re.sub(r"(?:[\w:~]|<[^<>]*>)+\s*$", "", before) if not re.search(r"\boperator\b", before) else before[: before.index("operator")]
    words = [word for word in re.findall(r"[\w:]+|[*&]", re.sub(r"\[\[.*?\]\]|\btemplate\s*<.*?>", " ", kind)) if word not in _SPECIFIERS]
    if after.lstrip().startswith("->"):
        words = re.findall(r"[\w:]+|[*&]", after)
    if not words and not re.search(r"(\w+)::~?\1\s*$|^\s*(?:explicit\s+|inline\s+|constexpr\s+)*~?[A-Z]\w*\s*$", before):
        return None  # a call, not a header
    return Signature(0, name, parameters, bool(words) and words != ["void"])


def _list_of(header: str, language: str) -> tuple[str, int, int] | None:
    """The name, and where its parentheses open and close."""
    depth = 0
    for at, letter in enumerate(header):
        if letter == "<" and not header.startswith(("<<", "<="), at) and header[:at].rstrip()[-8:] != "operator":
            depth += 1
        elif letter == ">" and header[at - 1 : at] not in ("-", "=") and depth:
            depth -= 1
        elif letter == "(" and not depth:
            before = header[:at].rstrip()
            name = re.search(r"(?:operator\s*\S+|~?[\w$]+)(?:<[^<>]*>)?$", before)
            close = _closing(header, at)
            if close is None:
                return None
            if language in _SCRIPTS and (made := re.search(r"([\w$]+)\s*(?::[^=]*)?=\s*(?:async\s*)?(?:function\s*)?$", before)):
                return made[1], at, close  # const area = (side) => ...
            if name is not None and name[0] not in _NOT_NAMES:
                return re.sub(r"<.*", "", name[0]), at, close
            if name is None or name[0] in ("if", "for", "while", "switch", "return", "catch"):
                return None
    return None


def _closing(text: str, at: int) -> int | None:
    depth = 0
    for here in range(at, len(text)):
        depth += (text[here] in "([{") - (text[here] in ")]}")
        if not depth:
            return here
    return None


def _split(text: str) -> list[str]:
    parts, depth = [""], 0
    for at, letter in enumerate(text):
        if letter in _OPENS:
            depth += 1
        elif letter in _CLOSES and not (letter == ">" and text[at - 1 : at] in ("-", "=")):
            depth -= 1
        if letter == "," and depth <= 0:
            parts.append("")
        else:
            parts[-1] += letter
    return [" ".join(part.split()) for part in parts]


def _c_name(part: str) -> str:
    """"" for one that has none."""
    part = part.partition("=")[0].strip()
    if (pointer := re.search(r"\(\s*[\w:]*[*&]+\s*(\w+)", part)) is not None:
        return pointer[1]
    found = re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*$", part)
    if found is None or found[1] in _KINDS or not re.sub(r"\b(?:const|volatile|struct|enum)\b", "", part[: found.start()]).strip():
        return ""
    return "" if part[: found.start()].endswith("::") else found[1]


def _script_parameter(part: str, language: str, at: int) -> Parameter:
    found = re.match(r"(?:(?:public|private|protected|readonly)\s+)*(?:\.\.\.)?([\w$]+)", part)
    return Parameter(found[1] if found else "options" if at == 0 else f"options{at + 1}", "*" if language == "javascript" else "")


def _script_gives(after: str, body: str, language: str) -> bool:
    if (kind := re.match(r"\s*:\s*(.+?)\s*$", after, re.S)) is not None:
        return re.fullmatch(r"void|never|undefined|Promise<(?:void|undefined)>", kind[1]) is None
    if re.match(r"\s*=>\s*[^\s{]", body):
        return True
    opened = body.find("{")
    end = _closing(body, opened) if opened >= 0 else None
    return end is not None and re.search(r"\breturn\b[ \t]*[^\s;}]", body[opened:end]) is not None
