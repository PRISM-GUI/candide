"""Loaded by lldb as it starts: what a container of C++ or Rust, an optional or a variant holds, on one line, where lldb says "size=3". Its adapter does it for
the structs and the arrays. And which C++ exception is thrown, where the program stopped for it."""

import re

import lldb

_CATEGORY = "candide"
_TYPE = "_ZTI"  # how the names of the types begin
_MOST_BASES = 20
_ALLOCATOR = re.compile(r", std::allocator<[^<>]*(?:<[^<>]*>[^<>]*)*>")
_INNER = re.compile(r"\bstd::__\w+::")
_TEXT = re.compile(r"std::(?:__\w+::)?basic_string<char, [^<>]*(?:<[^<>]*>[^<>]*)*>")
_LISTED = 6
_LONGEST_ITEM = 60
_LONGEST = 200
_STD = "^std::(__[A-Za-z0-9]+::)*"
_CONTAINERS = _STD + "(vector|list|forward_list|deque|array|span|(unordered_)?(multi)?(set|map))<.+>$"
_OF_RUST = r"^(&(mut )?\[.+\]|(alloc|std)::([a-z_]+::)+(Vec|VecDeque|HashMap|HashSet|BTreeMap|BTreeSet)<.+>)$"
_MAY_HOLD = _STD + "(optional|variant)<.+>$"
_ONLY_MEMBERS = ("_M_elems", "__elems_")  # of std::array


def container(value, _names):
    held = value.GetSyntheticValue()
    if not held.IsValid():
        held = value
    if held.GetNumChildren() == 1 and held.GetChildAtIndex(0).GetName() in _ONLY_MEMBERS:
        held = held.GetChildAtIndex(0)
    count = held.GetNumChildren()
    said = [_entry(held.GetChildAtIndex(at)) for at in range(min(count, _LISTED))]
    inside = "{" + ", ".join(said) + ("..." if count > _LISTED else "") + "}"
    return _cut(f"{count} elements {inside}" if count > _LISTED else inside, _LONGEST)


def may_hold(value, _names):
    """Its synthetic child is what it holds."""
    held = value.GetSyntheticValue()
    first = held.GetChildAtIndex(0) if held.GetNumChildren() else None
    return _cut(_said(first), _LONGEST) if first is not None and first.GetName() == "Value" else "no value"


def _entry(value):
    """One of a map is a pair."""
    if value.GetNumChildren() == 2 and value.GetChildAtIndex(0).GetName() in ("first", "__cc"):
        return f"[{_said(value.GetChildAtIndex(0))}] = {_said(value.GetChildAtIndex(1))}"
    return _said(value)


def _said(value):
    return _cut(value.GetSummary() or value.GetValue() or "{...}", _LONGEST_ITEM)


def _cut(text, longest):
    text = " ".join(text.split())
    return text if len(text) <= longest else text[: longest - 1] + "\u2026"


def candide_thrown():
    """Prints it: "std::runtime_error: a mistake", or nothing."""
    try:
        print(_thrown(lldb.debugger.GetSelectedTarget().GetProcess().GetSelectedThread().GetFrameAtIndex(0)))
    except (OverflowError, UnicodeError):  # those were no addresses, or no text
        print()


def _thrown(frame):
    """The first two arguments of __cxa_throw are the exception and its type."""
    exception, kind = (frame.FindRegister(name).GetValueAsUnsigned() for name in ("arg1", "arg2"))
    target = frame.GetThread().GetProcess().GetTarget()
    symbol = _symbol(target, kind)
    if frame.GetFunctionName() != "__cxa_throw" or not symbol.startswith(_TYPE):
        return ""
    name = _INNER.sub("std::", _TEXT.sub("std::string", _demangled(symbol).removeprefix("typeinfo for ")))
    name = _ALLOCATOR.sub("", name)
    said = _what(frame, exception) if _is_a_standard_one(target, kind) else _value(frame, exception, name)
    return f"{name}: {said}" if said else name


def _symbol(target, address):
    """Without the version of the library that some have: "_ZTISt13runtime_error@GLIBCXX_3.4"."""
    symbol = target.ResolveLoadAddress(address).GetSymbol()
    name = (symbol.GetMangledName() or symbol.GetName() or "").partition("@")[0]
    return f"_{name.lstrip('_')}"  # a Mac writes one more before each


def _demangled(symbol):
    answer = lldb.SBCommandReturnObject()
    lldb.debugger.GetCommandInterpreter().HandleCommand(f"language cplusplus demangle {symbol}", answer)
    return (answer.GetOutput() or symbol).partition("---> ")[2].strip()


def _pointer(target, address):
    return target.GetProcess().ReadPointerFromMemory(address, lldb.SBError())


def _is_a_standard_one(target, kind):
    """std::exception is its first base, or the first of that one..., so that both begin at the same place."""
    size = target.GetAddressByteSize()
    for _each in range(_MOST_BASES):
        if _symbol(target, kind) == _TYPE + "St9exception":
            return True
        if "__si_class_type_info" not in _symbol(target, _pointer(target, kind)):
            return False
        kind = _pointer(target, kind + 2 * size)
    return False


def _what(frame, exception):
    """`what()` is the third of the functions of std::exception, after its two destructors."""
    target = frame.GetThread().GetProcess().GetTarget()
    function = _pointer(target, _pointer(target, exception) + 2 * target.GetAddressByteSize())
    text = frame.EvaluateExpression(f"((const char *(*)(void *)){function})((void *){exception})").GetValueAsUnsigned()
    return target.GetProcess().ReadCStringFromMemory(text, _LONGEST, lldb.SBError()) if text else ""


def _value(frame, exception, name):
    names = (name, name.replace("std::", "std::__1::"))  # with LLVM's library, only the whole name is known for sure
    values = (frame.EvaluateExpression(f"*({each} *){exception}") for each in names)
    value = next((each for each in values if each.GetError().Success()), None)
    if value is None:
        return ""
    members = (value.GetChildAtIndex(at) for at in range(min(value.GetNumChildren(), _LISTED)))
    return _cut(value.GetSummary() or value.GetValue() or "{" + ", ".join(f"{each.GetName()}:{_said(each)}" for each in members) + "}", _LONGEST)


def __lldb_init_module(debugger, _names):
    category = debugger.GetCategory(_CATEGORY)
    if not category.IsValid():
        category = debugger.CreateCategory(_CATEGORY)
    for pattern, function in ((_CONTAINERS, container), (_OF_RUST, container), (_MAY_HOLD, may_hold)):
        summary = lldb.SBTypeSummary.CreateWithFunctionName(f"{__name__}.{function.__name__}", lldb.eTypeOptionCascade)
        category.AddTypeSummary(lldb.SBTypeNameSpecifier(pattern, True), summary)
    category.SetEnabled(True)
