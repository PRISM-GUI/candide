"""Run by gdb as it starts. Stopped where a C++ exception is thrown or caught, `candide_thrown()` prints which: "std::runtime_error: a mistake".
gdb's own `$_exception` needs what the compiler says of its type, which a program often does not have of the standard library's."""

import re

import gdb

_ARGUMENTS = (("$_probe_arg0", "$_probe_arg1"), ("$rdi", "$rsi"), ("$x0", "$x1"), ("$a0", "$a1"), ("$r0", "$r1"))
_LONGEST = 200
_MOST_BASES = 20


def _number(expression):
    return int(gdb.parse_and_eval(expression).cast(gdb.lookup_type("unsigned long")))


def _pointer(address):
    return int(gdb.Value(address).cast(gdb.lookup_type("unsigned long").pointer()).dereference())


def _object_and_type():
    """The function's first two arguments: the exception and its type, by the probe that the library may have there, else where it begins."""
    for exception, kind in _ARGUMENTS if gdb.newest_frame().name() == "__cxa_throw" else _ARGUMENTS[:1]:  # the others have not the same ones
        try:
            found = _number(exception), _number(kind)
            if "typeinfo for " in gdb.execute(f"info symbol {found[1]}", to_string=True):
                return found
        except gdb.error:
            continue
    return None


def _size():
    return gdb.lookup_type("unsigned long").sizeof


def _name(kind):
    return gdb.Value(_pointer(kind + _size())).cast(gdb.lookup_type("char").pointer()).string().lstrip("*")


def _is_a_standard_one(kind):
    """std::exception is its first base, or the first of that one..., so that both begin at the same place."""
    for _each in range(_MOST_BASES):
        if _name(kind) == "St9exception":
            return True
        if "__si_class_type_info" not in gdb.execute(f"info symbol {_pointer(kind)}", to_string=True):
            return False
        kind = _pointer(kind + 2 * _size())
    return False


def _what(exception):
    """`what()` is the third of the functions of std::exception, after its two destructors."""
    function = _pointer(_pointer(exception) + 2 * _size())
    return gdb.parse_and_eval(f"((const char *(*)(void *)){function})((void *){exception})").string(errors="replace", length=-1)


def _value(exception, name):
    return gdb.parse_and_eval(f"*({name} *){exception}").format_string(max_depth=1, max_elements=_LONGEST, address=False, static_members=False)


def thrown():
    found = _object_and_type()
    if found is None:
        return ""
    exception, kind = found
    name = gdb.execute(f"demangle -- _ZTS{_name(kind)}", to_string=True).strip().removeprefix("typeinfo name for ")
    caught = gdb.newest_frame().name() != "__cxa_throw"
    try:
        said = _what(exception) if _is_a_standard_one(kind) else "" if caught and name.endswith("*") else _value(exception, name)
    except (gdb.error, UnicodeError):
        said = ""  # its type is not described in the program
    name = re.sub(r"std::(?:__cxx11::)?basic_string<char, [^<>]*(?:<[^<>]*>[^<>]*)*>", "std::string", name)
    return f"{name}: {' '.join(said.split())}"[:_LONGEST] if said else name


def candide_thrown():
    try:
        print(thrown())
    except (gdb.error, UnicodeError, AttributeError):
        print()
