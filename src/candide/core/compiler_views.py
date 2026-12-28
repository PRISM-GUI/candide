"""What a compiler makes of some lines before it writes its assembly: the macros replaced, and what its optimizer did or could not
do, with its reasons. As Listings, like the assembly. Pure.

https://gcc.gnu.org/onlinedocs/gcc/Developer-Options.html (-fopt-info), https://clang.llvm.org/docs/UsersManual.html (-Rpass)"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core.assembly import Listing, Place
from candide.core.files import unescaped

EXPAND = ["-E"]
_GCC = ["-fopt-info-optimized", "-fopt-info-vec-missed"]
_CLANG = ["-Rpass=.*", "-Rpass-missed=loop-vectorize|inline", "-Rpass-analysis=loop-vectorize", "-fno-caret-diagnostics"]
DONE, REFUSED = "\u2713", "\u2717"

_LINE_MARK = re.compile(r'^#(?:line)? (\d+) "((?:[^"\\]|\\.)*)"')
_REMARK = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^:\s][^:]*):(?P<line>\d+):\d+: (?:(?P<gcc>optimized|missed): |remark: )\s*(?P<said>.+?)(?: \[-Rpass(?P<how>-missed|-analysis)?=[\w-]+\])?$")
# Of every other line, or about nothing the user can change.
_NOISE = re.compile(
    r"turned into non-loop|always inline attribute|^sinking |^hoisting "
    r"|^List vectorization was possible|^Vectorized horizontal reduction|will not be inlined into|deleted$|^marked "
)
_WHY = re.compile(r"not vectorized: (?!no stmts)")
_GIMPLE = re.compile(r":? \S*_\d+(?:\([A-Z]\))? = .*$")  # the statement, in the compiler's own language
_NO_REASON = ("couldn't vectorize loop", "loop not vectorized")
_CLUTTER = re.compile(r" \(header execution count \d+\)| with \(cost=.*?\)(?= at |$)| at callsite .*|/\d+(?= into |\.?$)|;$|\.$")
_INLINED = re.compile(r"^(?:Inlin(?:ing|ed) (?P<gcc>.+) into .+|'(?P<clang>.+)' inlined into '.+')$")
_CLONE = re.compile(r"(?:\.(?:isra|part|constprop|cold|llvm)[.\w]*|/\d+)+$")
_AFTER_NAME = re.compile(r"\s*(?:const|volatile|noexcept|&&?|requires .*)$")
_OPENS, _CLOSES = "([{<", ")]}>"
_OF_THE_LIBRARY = ("std::", "__gnu_cxx::", "__builtin", "operator new", "operator delete")


@dataclass(frozen=True)
class Remark:
    place: Place
    is_done: bool
    said: str


def optimizer_flags(is_clang: bool) -> list[str]:
    return _CLANG if is_clang else _GCC


def expanded(text: str, file: str, lines: tuple[int, int], folder: str, resolve: Callable[[str], str] = os.path.normpath) -> Listing:
    """The lines of `file` in what `-E` gives, macros replaced; the empty ones it leaves for comments and directives are left out."""
    first, last = lines
    rows: list[tuple[str, Place]] = []
    names: dict[str, str] = {}
    here, at = "", 0
    for line in text.splitlines():
        if mark := _LINE_MARK.match(line):
            name = unescaped(mark[2])
            here = names.setdefault(name, resolve(os.path.join(folder, name)))
            at = int(mark[1])
            continue
        if here == file and first <= at <= last and line.strip():
            rows.append((line.rstrip(), (file, at)))
        at += 1
    return Listing("\n".join(text for text, _place in rows), tuple(place for _text, place in rows))


def remarks(lines: Iterable[str], folder: str, resolve: Callable[[str], str] = os.path.normpath) -> list[Remark]:
    """GCC says a loop is not vectorized, then why, of a statement in it. The same reasons, elsewhere, are of code without a loop."""
    names: dict[str, str] = {}
    found = []
    loop: Place | None = None
    for line in lines:
        match = _REMARK.match(line)
        if match is None:
            continue
        file = names.setdefault(match["file"], resolve(os.path.join(folder, match["file"])))
        if match["gcc"] == "missed":
            why, before = _WHY.match(match["said"]), loop
            loop = (file, int(match["line"])) if match["said"] == _NO_REASON[0] else None
            if loop or before and why:
                found.append(Remark(loop or before, False, _GIMPLE.sub("", match["said"]).rstrip(".;: ")))
            continue
        if _NOISE.search(match["said"]):
            continue
        is_done = match["how"] is None
        said = _plainly(match["said"])
        if not said.startswith(_OF_THE_LIBRARY):
            found.append(Remark((file, int(match["line"])), is_done, said))
    return list(dict.fromkeys(found))


def _plainly(said: str) -> str:
    said = _CLUTTER.sub("", said).strip()
    inlined = _INLINED.match(said)
    if inlined is None:
        return said[:1].lower() + said[1:]
    return f"{_short(inlined['gcc'] or inlined['clang'])} is inlined"


def _short(function: str) -> str:
    """`std::vector::empty()`, of `constexpr bool std::vector<_Tp, _Alloc>::empty() const [with _Tp = int]`."""
    whole = _CLONE.sub("", function.partition(" [with ")[0]).replace("(anonymous namespace)::", "").replace("{anonymous}::", "")
    if whole.endswith("<lambda") or re.search(r"(?:<lambda\(.*\)>|\{lambda\(.*\)#\d+\}(?:::operator\(\).*)?|'lambda\d*'.*)$", whole):
        return "a lambda"
    while (cut := _AFTER_NAME.sub("", whole)) != whole:
        whole = cut
    name = whole.removesuffix("operator()") if whole.endswith("operator()") else _before_last_group(whole)
    is_call = whole.endswith("operator()") or name.endswith("operator()")
    kept = _without_groups(name.removesuffix("operator()")).rpartition(" ")[2] + ("operator()" if is_call else "")
    return "a call operator" if kept == "operator()" else f"{kept}()" if kept.strip("():") else function


def _before_last_group(text: str) -> str:
    """`a(b)::c`, of `a(b)::c(d, e(f))`."""
    if not text.endswith(")"):
        return text
    depth = 0
    for at in range(len(text) - 1, -1, -1):
        depth += (text[at] == ")") - (text[at] == "(")
        if depth == 0:
            return text[:at]
    return text


def _without_groups(text: str) -> str:
    """Without what a template was made with, nor the arguments of `decltype`. An operator is made of the same signs."""
    text, _operator, sign = text.partition("operator")
    kept, depth = [], 0
    for letter in text:
        if letter in _OPENS:
            depth += 1
        elif letter in _CLOSES:
            depth -= 1
        elif depth == 0:
            kept.append(letter)
    return "".join(kept).strip() + _operator + ("" if sign.startswith(_OPENS) and sign[1:2].isalpha() else sign.replace(" ", ""))


def told(found: Iterable[Remark], source: list[str], file: str, lines: tuple[int, int]) -> Listing:
    """Each line of `source` between `lines` that has remarks, with them below it."""
    by_line: dict[int, list[Remark]] = {}
    for remark in found:
        if remark.place[0] == file and lines[0] <= remark.place[1] <= lines[1]:
            by_line.setdefault(remark.place[1], []).append(remark)
    rows: list[tuple[str, Place]] = []
    for number, ours in sorted(by_line.items()):
        reasons = [one for one in ours if not one.is_done and one.said not in _NO_REASON]
        ours = [one for one in ours if one.is_done or one in reasons or not reasons]
        code = source[number - 1].strip() if number <= len(source) else ""
        said = [f"    {DONE if one.is_done else REFUSED} {one.said}" for one in sorted(ours, key=lambda one: one.is_done)]
        rows += [(row, (file, number)) for row in [*([""] if rows else []), f"{number}: {code}", *said]]
    return Listing("\n".join(text for text, _place in rows), tuple(place for _text, place in rows))
