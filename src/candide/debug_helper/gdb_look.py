"""Run by gdb as it starts: how its own server of the Debug Adapter Protocol says values. It tells the type of what holds others, and lists the keys
and the values of a map one after the other. Here a struct, an array or a container says what is in it, on one line; each entry of a map has its key for
name; a reference shows what it refers to; and each value says the expression that gives it."""

import contextlib
import re

import gdb

_LISTED = 6  # elements said on the line of what holds them
_LONGEST = 200
_LONGEST_KEY = 60
_REFERENCES = (gdb.TYPE_CODE_REF, gdb.TYPE_CODE_RVALUE_REF)
_POINTERS = (gdb.TYPE_CODE_PTR, gdb.TYPE_CODE_MEMBERPTR)
_HOLDER = re.compile(r"\A(?:std::[\w:]+(?:<.*>)? (?:of length|with) (\d+)(?:, capacity \d+| elements?)?|\w+\(size=(\d+)\))(?: = )?")
_BASES = re.compile(r"(?<=\{)(?:<[^{}=]*> = \{\.\.\.\}, |_vptr\.\w+ = 0x[0-9a-f]+(?: <[^,{}]*>)?, )+")
_EMPTY_BASES = re.compile(r"<[^{}=]*> = \{<No data fields>\}(?:, )?")
_NUMBERS = re.compile(r"(?<=[{ ])\[\d+\] = ")
_TEXTS = re.compile(r'("(?:\\.|[^"\\])*")')
_NAME = re.compile(r"[A-Za-z_]\w*\Z")
_PLAIN = re.compile(r"[\w:]+(?:(?:\.|->)\w+|\[\w+\])*\Z")  # nothing in it is weaker than a member or an index of the whole
_DEFAULTS = re.compile(r", ?(?:std::(?:allocator|less|hash|equal_to|default_delete|char_traits)|alloc::alloc::Global)\b")
_INDEXED = re.compile(r"std::(?:__cxx\d+::|__debug::)?(?:vector|deque)<")  # gdb knows their [] itself


def summary(value, numbered=True):
    """What it holds, on one line. `numbered`: the numbers are keys, and not only the places."""
    given = {"max_elements": _LISTED, "max_depth": 2, "repeat_threshold": 0, "static_members": False, "symbols": False}
    if is_bytes(value):
        given["format"] = "u"
    with gdb.with_parameter("print pretty", False), gdb.with_parameter("print null-stop", True):
        try:
            text = value.format_string(max_characters=_LONGEST_KEY, **given)
        except TypeError:  # an older gdb
            text = value.format_string(**given)
    parts = _TEXTS.split(" ".join(text.split()))
    text = "".join(part if at % 2 else _cleaned(part, numbered) for at, part in enumerate(parts))  # every other part is a text of the program
    if held := _HOLDER.match(text):
        count, inside = int(held[1] or held[2]), text[held.end() :]
        text = (inside or "{}") if count <= _LISTED else f"{count} elements {inside}"
    return cut(text, _LONGEST)


def _cleaned(text, numbered):
    text = _EMPTY_BASES.sub("", _BASES.sub("", text)).replace("[contained value] = ", "")
    return text if numbered else _NUMBERS.sub("", text)


def is_bytes(value):
    """An array of uint8_t: numbers more often than letters."""
    kind = value.type.strip_typedefs()
    if kind.code != gdb.TYPE_CODE_ARRAY:
        return False
    one = kind.target().strip_typedefs()
    return one.sizeof == 1 and one.code in (gdb.TYPE_CODE_INT, gdb.TYPE_CODE_CHAR) and not one.is_signed


def cut(text, longest):
    return text if len(text) <= longest else text[: longest - 1] + "\u2026"


def short_type(name):
    """Without the arguments that nobody wrote."""
    while found := _DEFAULTS.search(name):
        end = _end_of_arguments(name, found.end())
        name = name[: found.start()] + name[end:]
    name = re.sub(r"\b__cxx11::|, 18446744073709551615(?=>)", "", name)
    name = re.sub(r"\bstd::basic_string(_view)?<char ?>", lambda found: f"std::string{found[1] or ''}", name)
    return re.sub(r" +>", ">", name)


def _end_of_arguments(name, start):
    if not name.startswith("<", start):
        return start
    depth = 0
    for at in range(start, len(name)):
        depth += {"<": 1, ">": -1}.get(name[at], 0)
        if depth == 0:
            return at + 1
    return len(name)


def path_of(parent, name, value, index, plain):
    """The expression that gives a value of `parent`, whose own is `parent`; `plain`: gdb shows the parent as it is, no printer made its rows."""
    kind, language = value.type.strip_typedefs(), gdb.selected_frame().language()
    if parent and language == "fortran":
        return {"array": fortran_element(parent, name, kind), "struct": f"{parent}%{name}"}.get(plain, "")
    if parent and plain == "pointer":
        return f"*{_whole(parent)}"
    if parent and plain == "array":
        return f"{_whole(parent)}[{index}]"
    if parent and plain == "struct" and _NAME.match(name):
        if language == "rust" and str(kind.unqualified()).endswith(f"::{name}"):
            return parent  # what a Rust enum is: its members are read from the whole
        return f"{parent[1:]}->{name}" if parent.startswith("*") and _NAME.match(parent[1:]) else f"{_whole(parent)}.{name}"
    if value.address is None or kind.code in _REFERENCES or language == "fortran":
        return ""
    address, name = f"{int(value.address):#x}", value.type.unqualified()
    return f"*({address} as *mut {name})" if language == "rust" else f"*({name} *){address}"


def fortran_element(parent, index, kind):
    """`m(:,2)` of a matrix, then `m(1,2)` of this column: gdb opens the last dimension first."""
    if parent.endswith(")") and ":" in parent[(at := parent.rindex("(")) :]:
        return parent[:at] + f"{index}".join(parent[at:].rsplit(":", 1))
    rank = 0
    while kind.code == gdb.TYPE_CODE_ARRAY:
        rank, kind = rank + 1, kind.target().strip_typedefs()
    return f"{parent}({':,' * rank}{index})"


def _whole(expression):
    return expression if _PLAIN.match(expression) else f"({expression})"


def _look():
    from gdb import printing
    from gdb.dap import evaluate, scopes, varref

    base, reference = varref.BaseReference, varref.VariableReference
    find = base.find_child_by_name
    children, holds, count, one, update, said = (
        base.fetch_children,
        reference.has_children,
        reference.child_count,
        reference.fetch_one_child,
        reference._update_value,
        reference.to_object,
    )
    plain_ones = {
        getattr(printing, name): what
        for name, what in (("NoOpPointerReferencePrinter", "pointer"), ("NoOpArrayPrinter", "array"), ("NoOpStructPrinter", "struct"))
        if hasattr(printing, name)
    }

    def has_children(self):
        nowhere = (
            plain_ones.get(type(self._printer)) == "pointer" and self._value.type.strip_typedefs().code == gdb.TYPE_CODE_PTR and int(self._value) == 0
        )
        return not nowhere and holds(self)

    def is_map(self):
        return self.has_children() and hasattr(self._printer, "display_hint") and self._printer.display_hint() == "map"

    def child_count(self):
        number = count(self)
        return number // 2 if number and is_map(self) else number

    def fetch_one_child(self, index):
        if not is_map(self):
            return one(self, index)
        (_name, key), (_other, value) = one(self, 2 * index), one(self, 2 * index + 1)
        try:
            return f"[{cut(summary(key), _LONGEST_KEY)}]", value
        except (gdb.error, UnicodeError, RuntimeError):
            return f"[entry {index}]", value  # its key cannot be read

    def update_value(self):
        self._type_said = short_type(str(self._value.type))
        if self._value.type.strip_typedefs().code in _REFERENCES:
            with contextlib.suppress(gdb.error):  # the compiler kept no trace of it
                self._value = self._value.referenced_value()
        update(self)

    def fetch_children(self, start, number):
        for index, child in enumerate(children(self, start, number), start):
            if not hasattr(child, "_path"):
                child._path = _said_path(self, child, index)
            yield child

    def _said_path(self, child, index):
        if not isinstance(self, reference):  # a list of variables
            return child._name if _NAME.match(child._name) else ""
        what = plain_ones.get(type(self._printer), "")
        if not what and _INDEXED.match(str(self._value.type.strip_typedefs().unqualified())):
            what = "array"
        if what == "struct" and any(each.is_base_class and each.name == child._name for each in self._value.type.strip_typedefs().fields()):
            what = ""  # a base class is no member, whatever its name
        try:
            return path_of(getattr(self, "_path", ""), child._name, child._value, index, what)
        except gdb.error:
            return ""

    def to_object(self):
        result = said(self)
        if "type" in result:
            result["type"] = self._type_said
        if path := getattr(self, "_path", ""):
            result["evaluateName"] = path
        if (self.has_children() or is_bytes(self._value)) and self._value.type.strip_typedefs().code not in _POINTERS:
            try:
                result[self._result_name] = summary(self._value, numbered=is_map(self))
            except (gdb.error, UnicodeError, RuntimeError):
                pass  # it is not made yet, or its bytes are not there: its type then
        return result

    def find_child_by_name(self, name):
        """The elements of an array are kept by their numbers, and asked for by their names."""
        return next((child for key, child in self._by_name.items() if str(key) == name), None) or find(self, name)

    def forget(_event):
        """A value was changed: a pointer or a reference elsewhere may lead to it."""
        scopes.frame_to_scope.clear()

    begin, value_of, asked = evaluate.EvaluateResult.__init__, evaluate._evaluate, []

    def evaluated(expression, *given, **named):
        asked[:] = [expression]
        return value_of(expression, *given, **named)

    def of_expression(self, value):
        begin(self, value)
        self._path = asked[0] if asked else ""

    evaluate.EvaluateResult.__init__, evaluate._evaluate = of_expression, evaluated
    base.fetch_children, base.find_child_by_name = fetch_children, find_child_by_name
    gdb.events.memory_changed.connect(forget)
    gdb.events.register_changed.connect(forget)
    reference.has_children, reference.child_count, reference.fetch_one_child = has_children, child_count, fetch_one_child
    reference._update_value, reference.to_object = update_value, to_object


try:
    _look()
except (ImportError, AttributeError):
    pass  # another version of gdb, made otherwise: it says them as it does
