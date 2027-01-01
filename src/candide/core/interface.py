"""What two versions of a library offer, compared: what breaks the code of those who use it first."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass


EXPORT = "export"  # a name a Python package takes from one of its modules
READ_ONLY = "read only"  # a Python property without a setter
GONE = "it is gone"
_MOST_OVERLOADS = 200  # compared with each other
_INSIDE = re.compile(r"<.*>")
_ARGUMENTS = re.compile(r"[<\[]")
_ACCESS = re.compile(r"^(?:(?:public|protected|private|virtual) )+")


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    type: str = ""
    optional: bool = False
    by_name: bool = False  # Python: its name is part of the interface
    only_by_name: bool = False


@dataclass(frozen=True, slots=True)
class Declared:
    kind: str  # "class", "function", "variable", "alias", "concept", "enum" or "value"
    name: str  # whole: ns::Class::method, package.module.Class.method
    said: str  # as it is written, on one line
    path: str
    line: int  # from 1
    result: str = ""  # of a function; the whole of what has no parameters
    parameters: tuple[Parameter, ...] = ()
    qualifiers: tuple[str, ...] = ()
    template: str = ""
    bases: tuple[str, ...] = ()
    final: bool = False
    virtual: bool = False
    pure: bool = False
    protected: bool = False
    overrides: bool = False
    constructor: bool = False


@dataclass(frozen=True, slots=True)
class Change:
    kind: str  # "removed", "changed" or "added"
    breaks: str  # why it breaks the code of others; "" when it does not
    old: Declared | None
    new: Declared | None

    @property
    def name(self) -> str:
        return (self.new or self.old).name


@dataclass(frozen=True, slots=True)
class _Library:
    named: dict[str, list[Declared]]
    classes: dict[str, list[Declared]]  # by short name


def compare(old: Iterable[Declared], new: Iterable[Declared]) -> list[Change]:
    """By name, those that break first. What is in a class that came or went is not said again."""
    before, after = _library(old), _library(new)
    changes = [change for name in {**before.named, **after.named} for change in _of_one_name(name, before, after)]
    gone = {change.name for change in changes if change.kind != "changed" and (change.new or change.old).kind in ("class", "enum")}
    return sorted((change for change in changes if not _is_in(change.name, gone)), key=lambda change: (not change.breaks, change.name))


def _library(declared: Iterable[Declared]) -> _Library:
    """What is declared twice, as in two branches of an #if, once."""
    named: dict[str, dict] = defaultdict(dict)
    for each in declared:
        named[each.name].setdefault(_shape(each), each)
    found = {name: list(some.values()) for name, some in named.items()}
    classes = defaultdict(list)
    for each in (each for some in found.values() for each in some if each.kind == "class"):
        classes[_short(each.name)].append(each)
    return _Library(found, classes)


def _outer(name: str) -> str:
    return max(name.rpartition("::")[0], name.rpartition(".")[0] if "::" not in name else "", key=len)


def _is_in(name: str, gone: set[str]) -> bool:
    while name := _outer(name):
        if name in gone:
            return True
    return False


def _shape(each: Declared):
    """What says whether two declarations are the same for those who use them."""
    parameters = tuple((one.type, one.optional, one.name if one.by_name else "", one.only_by_name) for one in each.parameters)
    return (each.kind, each.result, parameters, each.qualifiers, each.template, each.bases, each.final, each.pure, each.protected, each.virtual)


def _of_one_name(name: str, before: _Library, after: _Library) -> Iterable[Change]:
    old, new = before.named.get(name, []), after.named.get(name, [])
    kept, still = {_shape(each) for each in new}, {_shape(each) for each in old}
    gone = [each for each in old if _shape(each) not in kept]
    come = [each for each in new if _shape(each) not in still]
    for one in gone:
        other = min(come[:_MOST_OVERLOADS], key=lambda each: (bool(_why(one, each, after)), _distance(one, each)), default=None)
        if other is not None:
            come.remove(other)
            yield Change("changed", _why(one, other, after), one, other)
        elif any(not _why(one, each, after) for each in new[:_MOST_OVERLOADS]):  # another one of the name takes the same calls
            yield Change("removed", "", one, None)
        elif one.overrides and not one.pure:
            yield Change("removed", "", one, None)  # the base's is called
        elif any(not _why(one, each, after) for each in _inherited(one.name, after)):
            yield Change("removed", "", one, None)
        else:
            yield Change("removed", GONE if not new else "these arguments are no longer taken", one, None)
    for one in come:
        in_a_known_class = _outer(one.name) in before.named
        why = "a class derived from it must now define it" if one.pure and in_a_known_class and not one.overrides else ""
        yield Change("added", why, None, one)


def _inherited(name: str, library: _Library) -> list[Declared]:
    """What the bases of the class of `name` have under the same name."""
    owner = _outer(name)
    classes = [each for each in library.named.get(owner, []) if each.kind == "class"]
    return [each for one in _classes_of(classes, library) for each in library.named.get(one.name + name[len(owner) :], [])]


def _classes_of(derived: Iterable[Declared], library: _Library) -> list[Declared]:
    """The classes these derive from, and those they derive from themselves."""
    found: dict[str, Declared] = {}
    waiting = list(derived)
    seen = {(_outer(each.name), base) for each in waiting for base in each.bases}
    asked = list(seen)
    while asked:
        for each in _named_from(*asked.pop(), library):
            if each.name not in found:
                found[each.name] = each
                more = {(_outer(each.name), base) for base in each.bases} - seen
                seen |= more
                asked += more
    return list(found.values())


def _named_from(scope: str, base: str, library: _Library) -> list[Declared]:
    """The class that `base` is for who writes it in `scope`; when none is there by its whole name, as after a `using`, all those whose name ends so."""
    written = _bare(base)
    while True:
        names = (f"{scope}::{written}", f"{scope}.{written}") if scope else (written,)
        whole = [each for name in names for each in library.named.get(name, ()) if each.kind == "class"]
        if whole or not scope:
            return whole or [each for each in library.classes.get(_short(written), []) if "::" not in written or each.name.endswith(f"::{written}")]
        scope = _outer(scope)


def _distance(one: Declared, other: Declared) -> tuple:
    types, others = [each.type for each in one.parameters], [each.type for each in other.parameters]
    alike = sum(a == b for a, b in zip(types, others))
    return (one.kind != other.kind, one.qualifiers != other.qualifiers, -alike, abs(len(types) - len(others)))


def _why(one: Declared, other: Declared, library: _Library) -> str:
    """What breaks when `one` became `other`; "" when what used the first still works."""
    if EXPORT in (one.kind, other.kind):
        return ""
    if one.kind != other.kind:
        return f"it was a {one.kind}, it is a {other.kind}"
    if other.protected and not one.protected:
        return "only derived classes may use it now"
    if other.final and not one.final:
        return "nothing can derive from it any more"
    if why := _why_not_derived(one, other, library):
        return why
    if other.pure and not one.pure:
        return "a class derived from it must now define it"
    if one.virtual and not other.virtual:
        return "it can no longer be overridden"
    if one.virtual and not one.overrides and _overridden_as(one) != _overridden_as(other):
        return "those that override it no longer do"
    if READ_ONLY in other.qualifiers and READ_ONLY not in one.qualifiers:
        return "it can no longer be set"
    if one.kind != "function":
        return "" if one.result == other.result or one.kind in ("class", "enum", "value") else "its type or value is another"
    return _why_not_called(one, other)


def _why_not_derived(one: Declared, other: Declared, library: _Library) -> str:
    were, now = ([_without_access(base) for base in each.bases] for each in (one, other))
    if not (missing := [base for base in were if base not in now]):
        return ""
    above = _classes_of([other], library)
    lost = [base for base in missing if not _still_derived(base, one, other, above, library)]
    elsewhere = sorted({
        written for each in (other, *above) for base in each.bases
        if (written := _without_access(base)) not in were and not _named_from(_outer(each.name), base, library)
    })  # fmt: skip
    if lost and elsewhere:  # as Qt's QRhiWidget, which is a QWidget: the library's own files do not say it
        return f"it derives from {', '.join(elsewhere)} now, not from {', '.join(lost)}: it breaks nothing only if the first is one"
    return f"it no longer derives from {', '.join(lost)}" if lost else ""


def _still_derived(base: str, one: Declared, other: Declared, above: list[Declared], library: _Library) -> bool:
    """`base` is among what `other` derives from, itself or by the classes `above` it."""
    meant = {each.name for each in _named_from(_outer(one.name), base, library)}
    same = [now for now in map(_without_access, other.bases) if _is_same_base(now, base, meant, _outer(other.name), library)]
    if same and not one.said.startswith("template"):  # else its arguments may be the class's own, which may have other names now
        return any(_arguments(now) == _arguments(base) for now in same)
    return bool(same) or any(each.name in meant or _has_base(each, base, meant, library) for each in above)


def _has_base(derived: Declared, base: str, meant: set[str], library: _Library) -> bool:
    return any(_is_same_base(_without_access(now), base, meant, _outer(derived.name), library) for now in derived.bases)


def _is_same_base(now: str, base: str, meant: set[str], scope: str, library: _Library) -> bool:
    means = {each.name for each in _named_from(scope, now, library)}
    if meant or means:
        return bool(meant & means)
    one, other = _bare(now), _bare(base)
    return one == other or any(longer.endswith(f"{sign}{shorter}") for sign in ("::", ".") for longer, shorter in ((one, other), (other, one)))


def _without_access(base: str) -> str:
    return _ACCESS.sub("", base)


def _bare(base: str) -> str:
    """`B` of `public B<int>`, or of `B[int]`."""
    return _ARGUMENTS.split(_without_access(base), maxsplit=1)[0].removeprefix("::")


def _arguments(base: str) -> str:
    return base[len(base) - len(_ARGUMENTS.split(base, maxsplit=1)[-1]) :] if _ARGUMENTS.search(base) else ""


def _short(name: str) -> str:
    return name.rpartition("::")[2].rpartition(".")[2]


def _why_not_called(one: Declared, other: Declared) -> str:
    if not (_gives(other.result, one.result) if not one.virtual else _returned(other.result) == _returned(one.result)):
        return f"it gives {other.result or 'nothing'}, it gave {one.result or 'nothing'}"
    if "static" in one.qualifiers and "static" not in other.qualifiers:
        return "it needs an object now"
    if "const" in one.qualifiers and "const" not in other.qualifiers and "static" not in other.qualifiers:
        return "a const object can no longer call it"
    if "explicit" in other.qualifiers and "explicit" not in one.qualifiers:
        return "its type must be named now"
    if one.template != other.template:
        return "its template parameters are others"
    return _why_arguments(one.parameters, other.parameters)


def _returned(type_name: str) -> str:
    """`const T` is a T for who calls."""
    return type_name if "*" in _INSIDE.sub("", type_name) or type_name.endswith("&") else type_name.removeprefix("const ")


def _gives(now: str, was: str) -> bool:
    """Whether what is done with a `was` can be done with a `now`: a `T&` is also a `const T&`, and nothing is done with a void."""
    return was == "void" or _returned(now) == _returned(was) or (now.endswith(("*", "&")) and was == f"const {now}" and now.count("*") + now.endswith("&") <= 1)


def _given(type_name: str) -> str:
    """What a caller gives: `const T&`, `const T` and `T` take the same, `const T*` and `T*` do not."""
    bare = type_name.removesuffix(" const")
    if not bare.startswith("const ") or bare.endswith("&&") or "*" in _INSIDE.sub("", bare):
        return bare
    return bare.removeprefix("const ").removesuffix("&")


def _takes(now: str, was: str) -> bool:
    """Whether what was given for `was` can be given for `now`."""
    return _given(now) == _given(was) or (now == f"const {was}" and was.count("*") + was.endswith("&") <= 1)


def _overridden_as(each: Declared) -> tuple:
    """What a method of a derived class must have to override it."""
    types = tuple(one.type if "*" in one.type or "&" in one.type else one.type.removeprefix("const ") for one in each.parameters)
    return types, tuple(one for one in each.qualifiers if one in ("const", "volatile", "&", "&&"))


def _why_arguments(old: tuple[Parameter, ...], new: tuple[Parameter, ...]) -> str:
    placed, placed_now = [each for each in old if not each.only_by_name], [each for each in new if not each.only_by_name]
    rest = next((each for each in placed_now if _is_rest(each)), None)
    any_name = any(each.name.startswith("**") for each in new)
    for at, one in enumerate(placed):
        other = placed_now[at] if at < len(placed_now) else rest
        if other is None or (_is_rest(one) and not _is_rest(other)):
            return f"it takes fewer arguments: no {one.name or one.type} any more"
        if why := _why_argument(one, other, any_name):
            return why
    if must := next((each for each in placed_now[len(placed) :] if not each.optional and not _was_named(each, old)), None):
        return f"{must.name or must.type} must be given too"
    return _why_named({each.name: each for each in old if each.only_by_name}, new, any_name)


def _why_argument(one: Parameter, other: Parameter, any_name: bool) -> str:
    if not _takes(other.type, one.type):
        return f"{one.name or 'an argument'} is {other.type}, it was {one.type}"
    if one.by_name and not other.by_name and not any_name:
        return f"{one.name} can no longer be given by its name"
    if one.by_name and other.by_name and one.name != other.name:
        return f"{one.name} is named {other.name}"
    return f"{other.name or 'an argument'} must be given now" if one.optional and not other.optional else ""


def _why_named(named: dict[str, Parameter], new: tuple[Parameter, ...], any_name: bool) -> str:
    takes = {each.name for each in new if each.by_name or each.name.startswith("**")}
    if lost := next((name for name in named if name not in takes and not any_name), None):
        return f"{lost} is no longer taken"
    must = next((each.name for each in new if each.only_by_name and not each.optional and (each.name not in named or named[each.name].optional)), None)
    return f"{must} must be given too" if must else ""


def _is_rest(each: Parameter) -> bool:
    """Python's `*args`."""
    return each.name.startswith("*") and not each.name.startswith("**")


def _was_named(now: Parameter, old: tuple[Parameter, ...]) -> bool:
    return now.by_name and any(each.only_by_name and each.name == now.name and not each.optional for each in old)
