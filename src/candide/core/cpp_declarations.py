"""What a C or C++ header declares for those who include it, read from its text alone: no compiler, no include path, so a header of an old
release is read as well as today's. What is private is left out, and namespaces named detail, impl, internal or private.

simplify: a reader of declarations, not of the language. Macros that make declarations are not expanded; of two branches of an #if that do not
each close what they open, the first is read. A compiler that reads both versions would know more, and need the old version's dependencies."""

from __future__ import annotations

import bisect
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from candide.core.interface import Declared, Parameter

HEADERS = (".h", ".hh", ".hpp", ".hxx", ".h++", ".ipp", ".inl", ".tpp")
_TOKEN = re.compile(
    r"""(?P<skip>\s+|//[^\n]*|/\*.*?(?:\*/|\Z))|(?P<text>(?:u8|[uUL])?R"(?P<mark>[^\s()\\]{0,16})\(.*?(?:\)(?P=mark)"|\Z)|(?:u8|[uUL])?"(?:\\.|[^"\\\n])*+"?|'(?:\\.|[^'\\\n])*+'?)"""
    r"""|(?P<word>[A-Za-z_]\w*)|(?P<number>\.?\d(?:[eEpP][-+]|'?[\w.])*)|(?P<sign>::|->\*?|\.\.\.|\[\[|\]\]|&&|\|\||[=!<]=|[-+*/%^&|]=|\+\+|--|.)""",
    re.DOTALL | re.VERBOSE,
)
_QUOTED_OR_COMMENT = re.compile(
    r"""R"(?P<mark>[^\s()\\]{0,16})\(.*?(?:\)(?P=mark)"|\Z)|"(?:\\.|[^"\\\n])*+"?|'(?:\\.|[^'\\\n])'|//[^\n]*|/\*.*?(?:\*/|\Z)""", re.DOTALL
)
_BLANKED = re.compile(r"[^\n]")
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*(\w+)")
_HIDDEN = re.compile(r"(\w+_)?(detail|details|impl|internal|private)(_\w+)?", re.IGNORECASE)
_MACRO = re.compile(r"[A-Z][A-Z0-9_]+")
_HOW_IT_IS_CALLED = re.compile(r"\w*(API|APIENTRY|CALLBACK|CALLTYPE|CALL|CDECL|STDCALL|EXPORTS?|DECL|DLL|PUBLIC|INLINE|NODISCARD|DEPRECATED)")
_ACCESS = {"public", "protected", "private", "signals", "slots", "Q_SIGNALS", "Q_SLOTS"}
_CLASSES = {"class", "struct", "union"}
_NOT_A_NAME = {"noexcept", "alignas", "decltype", "__attribute__", "__declspec", "explicit", "requires", "throw", "typeof", "__typeof__"}
_TYPE_WORDS = {
    "const", "volatile", "unsigned", "signed", "struct", "class", "enum", "union", "typename", "int", "char", "short", "long", "bool", "float",
    "double", "void", "auto", "wchar_t", "char8_t", "char16_t", "char32_t", "register",
}
_ONLY_QUALIFIES = {"const", "volatile", "struct", "class", "enum", "union", "typename", "register"}
_NOT_THE_CALLERS = {"inline", "constexpr", "consteval", "extern", "virtual", "override", "friend", "mutable"}  # what may change and break no call
_KEYWORDS = {"Q_DECL_OVERRIDE": "override", "Q_DECL_FINAL": "final"}  # as Qt wrote them for old compilers
_PAIRS = {"(": ")", "[": "]", "{": "}", "[[": "]]"}
_OPENS = {closing: opening for opening, closing in _PAIRS.items()}


@dataclass(slots=True)
class _Token:
    text: str
    line: int
    word: bool
    at: int  # its number in the file
    partner: int | None = None  # the number of the other one, for a bracket


def cpp_declarations(text: str, path: str = "") -> list[Declared]:
    """None of a file whose braces are some hundred deep: nobody writes one."""
    try:
        return list(_scope(_tokens(_without_directives(text)), "", "", path))
    except RecursionError:
        return []


def _without_directives(text: str) -> str:
    """The text with its directives and comments blanked, on as many lines."""
    lines = _QUOTED_OR_COMMENT.sub(lambda found: _BLANKED.sub(" ", found[0]) if found[0].startswith(("//", "/*")) else found[0], text).split("\n")
    kept, at = _branches(lines, 0)
    while at < len(lines):  # an #endif too many
        more, at = _branches(lines, at + 1)
        kept += ["", *more]
    return "\n".join(kept)


def _branches(lines: list[str], at: int) -> tuple[list[str], int]:
    """The lines from `at` to the #else, #elif or #endif that is not one of theirs, and its place."""
    kept: list[str] = []
    while at < len(lines):
        match = _DIRECTIVE.match(lines[at])
        if match is None:
            kept.append(lines[at])
            at += 1
        elif match[1] in ("else", "elif", "elifdef", "elifndef", "endif"):
            return kept, at
        elif match[1] in ("if", "ifdef", "ifndef"):
            whole, at = _conditional(lines, at)
            kept += whole
        else:
            while lines[at].endswith("\\") and at + 1 < len(lines):
                kept.append("")
                at += 1
            kept.append("")
            at += 1
    return kept, at


def _conditional(lines: list[str], at: int) -> tuple[list[str], int]:
    branches = []
    while at < len(lines):
        branch, end = _branches(lines, at + 1)
        branches.append(["", *branch])
        at = end
        if at < len(lines) and _DIRECTIVE.match(lines[at])[1] == "endif":
            break
    if not all(_closes_what_it_opens("\n".join(branch)) for branch in branches):
        branches[1:] = [[""] * len(branch) for branch in branches[1:]]
    return [*(line for branch in branches for line in branch), *([""] if at < len(lines) else [])], at + 1


def _closes_what_it_opens(text: str) -> bool:
    bare = _QUOTED_OR_COMMENT.sub("", text)
    return bare.count("{") == bare.count("}")


def _tokens(text: str) -> list[_Token]:
    line, found = 1, []
    for match in _TOKEN.finditer(text):
        if match.lastgroup != "skip":
            found.append(_Token(match[0], line, match["word"] is not None, len(found)))
        line += match[0].count("\n")
    _pair(found)
    return found


def _pair(tokens: list[_Token]) -> None:
    """Gives each bracket its partner, in one pass. A `<` that nothing closes before the end of its statement is a comparison."""
    opened: list[_Token] = []
    waiting = Counter()
    for token in tokens:
        if token.text in _PAIRS or token.text == "<":
            opened.append(token)
            waiting[token.text] += 1
        elif token.text == ">" and opened and opened[-1].text == "<":
            opened.pop().partner = token.at
            waiting["<"] -= 1
        elif token.text == ";":
            while opened and opened[-1].text == "<":
                opened.pop()
                waiting["<"] -= 1
        elif token.text in _OPENS:
            wanted = _OPENS[token.text] if token.text != "]]" or waiting["[["] else "["
            for _ in range(2 if token.text == "]]" and wanted == "[" else 1):  # a[b[0]]
                _close(tokens, opened, waiting, wanted, token.at)


def _close(tokens: list[_Token], opened: list[_Token], waiting: Counter, wanted: str, at: int) -> None:
    """What was opened since, and is not closed, has no partner."""
    while waiting[wanted]:
        last = opened.pop()
        waiting[last.text] -= 1
        if last.text == wanted:
            last.partner, tokens[at].partner = at, last.at
            return


def _closing(tokens: list[_Token], at: int) -> int:
    """The place of what closes the bracket at `at`; the end when nothing does."""
    partner = tokens[at].partner
    return len(tokens) if partner is None else bisect.bisect_left(tokens, partner, lo=at, key=_number)


def _angle_closing(tokens: list[_Token], at: int) -> int | None:
    """The same for a `<`; None when it is a comparison."""
    end = _closing(tokens, at)
    return end if end < len(tokens) else None


def _number(token: _Token) -> int:
    return token.at


def _scope(tokens: list[_Token], scope: str, owner: str, path: str, access: str = "public") -> Iterator[Declared]:
    """What is declared between two braces. `owner`: the class they are of."""
    at = 0
    while (at := _after_macros(tokens, at, owner)) < len(tokens):
        if tokens[at].text in _ACCESS and (colon := _access_colon(tokens, at)):
            if tokens[at].text in ("public", "protected", "private"):
                access = tokens[at].text
            elif tokens[at].text in ("signals", "Q_SIGNALS"):
                access = "public"
            at = colon + 1
            continue
        head, body, at = _statement(tokens, at)
        if head:
            yield from _declared(head, body, scope, owner, access, path)


def _access_colon(tokens: list[_Token], at: int) -> int | None:
    return next((index for index in (at + 1, at + 2) if index < len(tokens) and tokens[index].text == ":"), None)


def _statement(tokens: list[_Token], at: int) -> tuple[list[_Token], list[_Token] | None, int]:
    """The declaration at `at` without what its braces hold, that, and where the next begins."""
    head: list[_Token] = []
    body: list[_Token] | None = None
    initialized = listed = False
    while at < len(tokens):
        text = tokens[at].text
        if text == ";":
            return head, body, at + 1
        if text == "{":
            end = _closing(tokens, at)
            if not initialized and not (listed and (tokens[at - 1].word or tokens[at - 1].text == ">")):
                if _is_function(head) or _opens_a_scope(head):
                    inside = tokens[at + 1 : end]
                    is_class = not _is_function(head) and _opens_a_scope(head) not in ("namespace", "extern")
                    if not is_class:
                        return head, inside, end + 1
                    body = inside
                    while end + 1 < len(tokens) and tokens[end + 1].text != ";":  # the variables declared with it
                        end += 1
                    return head, body, end + 2
            at = end + 1
            continue
        if text in ("(", "[", "[[") or (text == "<" and head and head[-1].text == "template"):
            end = _closing(tokens, at) if text != "<" else _angle_closing(tokens, at) or at
            if not listed:
                head += tokens[at : end + 1]
            at = end + 1
            continue
        if text == "=" and not (head and head[-1].text == "operator"):
            initialized = True
        if text == ":" and not listed and _is_function(head):
            listed = True  # what a constructor starts its members with
        if not listed:
            head.append(tokens[at])
        at += 1
    return head, body, at


def _after_macros(tokens: list[_Token], at: int, owner: str) -> int:
    """After Q_OBJECT, Q_PROPERTY(...) and the like, which no semicolon ends, and attributes. A class may be named as they are."""
    while at < len(tokens):
        following = tokens[at + 1] if at + 1 < len(tokens) else None
        if tokens[at].text == "[[":
            at = _closing(tokens, at) + 1
        elif not _MACRO.fullmatch(tokens[at].text) or tokens[at].text in (owner, *_ACCESS):
            return at
        elif following is not None and following.text == "(":
            at = _closing(tokens, at + 1) + 1
        elif following is None or following.line > tokens[at].line:
            at += 1
        else:
            return at
    return at


def _after_template(head: list[_Token]) -> int:
    at = 0
    while at + 1 < len(head) and head[at].text == "template" and head[at + 1].text == "<":
        end = _angle_closing(head, at + 1)
        if end is None:
            return at
        at = end + 1
    return at


def _opens_a_scope(head: list[_Token]) -> str:
    rest = head[_after_template(head) :]
    for token in rest:
        if token.text in ("inline", "typedef", "static", "constexpr", "export", "const"):
            continue
        if token.text in {*_CLASSES, "enum", "namespace"}:
            return token.text
        return "extern" if token.text == "extern" and len(rest) == 2 and not rest[1].word else ""
    return ""


def _is_function(head: list[_Token]) -> bool:
    return _parameters_at(head) is not None


def _parameters_at(head: list[_Token]) -> int | None:
    """The place of the parenthesis that opens a function's parameters."""
    at = _after_template(head)
    while at < len(head):
        text = head[at].text
        if text == "operator":
            at += 3 if [token.text for token in head[at + 1 : at + 3]] == ["(", ")"] else 1
            while at < len(head) and head[at].text != "(":
                at += 1
            return at if at < len(head) else None
        if text == "=":
            return None
        if text == "(":
            before = head[at - 1] if at else None
            pointer = at + 1 < len(head) and head[at + 1].text in ("*", "&") and not head[at - 1].text == "~"
            if before is not None and before.word and before.text not in _NOT_A_NAME | _TYPE_WORDS and not pointer:
                if _MACRO.fullmatch(before.text) and _another_follows(head, at):
                    at = _closing(head, at) + 1
                    continue
                return at
            at = _closing(head, at)
        elif text == "[[" or text == "[":
            at = _closing(head, at)
        elif text == "<" and at and head[at - 1].word:
            at = _angle_closing(head, at) or at
        at += 1
    return None


def _another_follows(head: list[_Token], at: int) -> bool:
    end = _closing(head, at)
    return end + 1 < len(head) and head[end + 1].word and any(token.text == "(" for token in head[end + 1 :])


def _declared(head: list[_Token], body: list[_Token] | None, scope: str, owner: str, access: str, path: str) -> Iterator[Declared]:
    opens = _opens_a_scope(head)
    if opens == "extern" and body is not None:
        yield from _scope(body, scope, "", path)
    elif opens == "namespace":
        names = [token.text for token in head if token.word and token.text not in ("inline", "namespace", "export") and not _MACRO.fullmatch(token.text)]
        if body is not None and names and not any(_HIDDEN.fullmatch(name) for name in names):
            yield from _scope(body, _within(scope, "::".join(names)), "", path)
    elif head[0].text in ("friend", "static_assert", "public", "private", "protected") or (head[0].text, head[1:2] and head[1].text) == ("extern", "template"):
        return
    elif opens == "enum" and (body is not None or _is_opaque(head)):
        yield from _enumeration(head, body or [], scope, access, path)
    elif opens in _CLASSES and body is not None and not _is_function(head):
        yield from _class(head, body, scope, access, path)
    elif (at := _parameters_at(head)) is not None:
        yield from _function(head, at, scope, owner, access, path)
    elif access != "private" and not (opens and len(head) < 4 and body is None):
        yield from _other(head, scope, path)


def _within(scope: str, name: str) -> str:
    return f"{scope}::{name}" if scope else name


def _class_name(head: list[_Token]) -> tuple[str, list[_Token]]:
    """And what it derives from."""
    name, at = "", next(index for index, token in enumerate(head) if token.text in {*_CLASSES, "enum"} and index >= _after_template(head)) + 1
    while at < len(head) and head[at].text != ":":
        if head[at].text in ("(", "[["):
            at = _closing(head, at)
        elif head[at].text == "<":
            end = _angle_closing(head, at) or len(head) - 1
            name += _said(head[at : end + 1])  # a specialization
            at = end
        elif head[at].word and head[at].text not in ("final", "class", "struct", "alignas"):
            name = head[at].text
        at += 1
    return name, head[at + 1 :]


def _class(head, body, scope, access, path) -> Iterator[Declared]:
    name, derived = _class_name(head)
    if access == "private" or name.endswith("Private"):  # Qt's word for what is its own
        return
    inner = "public" if _opens_a_scope(head) != "class" else "private"
    if not name:  # its members are those of the scope
        yield from _scope(body, scope, "", path, "public")
        return
    bases = [_said(base) for base in _split(derived) if not {"private", "protected"} & (words := {token.text for token in base}) and (inner == "public" or "public" in words)]
    final = any(token.text == "final" for token in head)
    yield Declared("class", _within(scope, name), _said(head), path, head[0].line, bases=tuple(bases), final=final)
    yield from _scope(body, _within(scope, name), name, path, inner)


def _is_opaque(head: list[_Token]) -> bool:
    """enum E : int; and not a variable of that type."""
    words = [token.text for token in head]
    at = words.index("enum") + 1
    at += words[at : at + 1] in (["class"], ["struct"])
    return words[at + 1 : at + 2] == [":"]


def _enumeration(head, body, scope, access, path) -> Iterator[Declared]:
    name, _type = _class_name(head)
    if access == "private":
        return
    scoped = any(token.text in ("class", "struct") for token in head)
    if name:
        yield Declared("enum", _within(scope, name), _said(head), path, head[0].line)
    for value in _split(body):
        if value and value[0].word:
            # Its place is not said: a value added before it gives it another number, which breaks no source.
            yield Declared("value", _within(_within(scope, name) if scoped or name else scope, value[0].text), _said(value), path, value[0].line)


def _function(head, at, scope, owner, access, path) -> Iterator[Declared]:
    end = _closing(head, at)
    before, after = head[:at], head[end + 1 :]
    words = {_KEYWORDS.get(token.text, token.text) for token in (*before, *after)}
    pure = len(after) >= 2 and [token.text for token in after[-2:]] == ["=", "0"]
    if (access == "private" and not pure) or [token.text for token in after[-2:]] == ["=", "delete"]:
        return
    operator = next((index for index, token in enumerate(before) if token.text == "operator"), None)
    start = operator if operator is not None else len(before) - 1
    if start and before[start - 1].text == "~":
        start -= 1
    if start and before[start - 1].text == "::":  # the body of a member declared elsewhere
        return
    name = _said(before[start:])
    is_constructor = bool(owner) and name in (owner, f"~{owner}")
    template = before[: _after_template(before)]
    result = [token for token in before[len(template) : start] if not _is_not_the_callers(token)]
    result = [] if is_constructor else _type_of(_without_attributes(result))
    result = [token for token in result if token.text not in ("static", "explicit")]
    if trailing := next((index for index, token in enumerate(after) if token.text == "->"), None):
        result = after[trailing + 1 :]
    virtual = "virtual" in words or "override" in words
    yield Declared(
        "function", _within(scope, name), _said(head), path, head[0].line,
        result=_said(_const_first([token for token in result if token.text not in ("=", "0", "default")])),
        parameters=tuple(_parameter(each) for each in _split(head[at + 1 : end]) if [token.text for token in each] != ["void"]),
        qualifiers=tuple(sorted(({token.text for token in after[:trailing]} & {"const", "volatile", "&", "&&"}) | (words & {"static", "explicit"}))),
        template=_said(template), virtual=virtual, pure=pure, protected=access == "protected",
        overrides="override" in words, constructor=is_constructor,
    )


def _parameter(tokens: list[_Token]) -> Parameter:
    equal = next((index for index, token in enumerate(tokens) if token.text == "="), None)
    kind = tokens[:equal] if equal is not None else tokens
    while kind and kind[0].text == "[[":
        kind = kind[_closing(kind, 0) + 1 :]
    name = ""
    if len(kind) > 1 and kind[-1].word and kind[-1].text not in _TYPE_WORDS and kind[-2].text != "::":
        if any(token.text not in _ONLY_QUALIFIES for token in kind[:-1]):
            kind, name = kind[:-1], kind[-1].text
    return Parameter(name, _said(_const_first(kind)), equal is not None)


def _other(head: list[_Token], scope: str, path: str) -> Iterator[Declared]:
    """Variables, members, or another name of a type."""
    start = _after_template(head)
    first, line = head[start].text, head[0].line
    if first == "using" and "=" in (words := [token.text for token in head]):
        equal = words.index("=")
        yield Declared("alias", _within(scope, head[start + 1].text), _said(head), path, line, result=_said(head[equal + 1 :]))
    elif first == "using" and len(head) > start + 1 and head[start + 1].text != "namespace" and head[-1].word:
        yield Declared("alias", _within(scope, head[-1].text), _said(head), path, line, result=_said(head[start + 1 :]))
    elif first == "concept" and len(head) > start + 1:
        yield Declared("concept", _within(scope, head[start + 1].text), _said(head), path, line, result=_said(head))
    elif first == "typedef":
        name, rest = _named(head[start + 1 :])
        if name:
            yield Declared("alias", _within(scope, name), _said(head), path, line, result=_said(rest))
    elif first not in ("using", "namespace"):
        yield from _variables(head, scope, path)


def _variables(head: list[_Token], scope: str, path: str) -> Iterator[Declared]:
    """Those of one declaration: `int a, *b = nullptr;`"""
    parts = [_before_value(part) for part in _split(head)]
    name, kind = _named(parts[0]) if parts else ("", [])
    kind = _type_of([token for token in _without_attributes(kind) if not _is_not_the_callers(token)])
    if not name or not kind:
        return
    said = _said(head)
    yield Declared("variable", _within(scope, name), said, path, head[0].line, result=_said(_const_first(kind)))
    shared = [token for token in kind if token.text not in ("*", "&")]
    for part in parts[1:]:
        name, more = _named(part)
        if name:
            yield Declared("variable", _within(scope, name), said, path, head[0].line, result=_said(_const_first([*shared, *more])))


def _before_value(tokens: list[_Token]) -> list[_Token]:
    return tokens[: next((index for index, token in enumerate(tokens) if token.text in ("=", ":")), None)]


def _named(tokens: list[_Token]) -> tuple[str, list[_Token]]:
    """The name that is declared, and its type: what is left."""
    pointer = next((at + 2 for at, two in enumerate(zip(tokens, tokens[1:], tokens[2:])) if (two[0].text, two[1].text) == ("(", "*") and two[2].word), None)
    at = pointer if pointer is not None else len(tokens) - 1
    while pointer is None and at >= 0 and tokens[at].text in ("]", "]]") and tokens[at].partner is not None:
        at = bisect.bisect_left(tokens, tokens[at].partner, hi=at, key=_number) - 1
    if at < 0 or not tokens[at].word or tokens[at].text in _TYPE_WORDS:
        return "", tokens
    return tokens[at].text, [*tokens[:at], *tokens[at + 1 :]]


def _without_attributes(tokens: list[_Token]) -> list[_Token]:
    at, kept = 0, []
    while at < len(tokens):
        if tokens[at].text == "[[":
            at = _closing(tokens, at)
        else:
            kept.append(tokens[at])
        at += 1
    return kept


def _type_of(tokens: list[_Token]) -> list[_Token]:
    """Without the macros that export it or say how it is called, which are not known from types as HRESULT: they come with another word."""
    depth, macros, others = 0, [], False
    for before, token in zip([None, *tokens], tokens):
        depth += (token.text == "<") - (token.text == ">")
        if depth or not token.word or (before is not None and before.text == "::") or not _MACRO.fullmatch(token.text):
            others = others or (token.word and token.text not in _ONLY_QUALIFIES)
        else:
            macros.append(token)
    known = [token for token in macros if _HOW_IT_IS_CALLED.fullmatch(token.text)]
    dropped = {token.at for token in (macros if others else known if len(known) < len(macros) else [])}
    return [token for token in tokens if token.at not in dropped]


def _is_not_the_callers(token: _Token) -> bool:
    return token.text in _NOT_THE_CALLERS or token.text.startswith('"')  # as of extern "C"


def _const_first(tokens: list[_Token]) -> list[_Token]:
    """`T const&` as `const T&`, which is the same type."""
    depth = 0
    for at, token in enumerate(tokens):
        depth += (token.text == "<") - (token.text == ">")
        if depth == 0 and token.text in ("*", "&", "&&", "("):
            return tokens
        if depth == 0 and token.text == "const":
            return [token, *tokens[:at], *tokens[at + 1 :]]
    return tokens


def _split(tokens: list[_Token]) -> list[list[_Token]]:
    """At the commas that are in no bracket."""
    parts: list[list[_Token]] = [[]]
    at = 0
    while at < len(tokens):
        text = tokens[at].text
        end = at
        if text in _PAIRS:
            end = _closing(tokens, at)
        elif text == "<" and at and tokens[at - 1].word:
            end = _angle_closing(tokens, at) or at
        if text == ",":
            parts.append([])
        else:
            parts[-1] += tokens[at : end + 1]
        at = end + 1
    return [part for part in parts if part]


_TIGHT_AFTER = {"(", "::", "~", "<", "[", "!", "[["}
_TIGHT_BEFORE = {")", "::", ",", "<", ">", "(", "[", "]", "*", "&", "&&", "...", ";", "]]"}


def _said(tokens: list[_Token]) -> str:
    """The tokens as one line, spaced the same whatever the file's own spaces."""
    text, last = "", ""
    for token in tokens:
        tight = not text or token.text in _TIGHT_BEFORE or last in _TIGHT_AFTER or (last == "operator" and not token.word)
        text += token.text if tight and not (token.text == "::" and last == ",") else f" {token.text}"
        last = token.text
    return text
