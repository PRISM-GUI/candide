from concurrent.futures import TimeoutError as FutureTimeout

import pytest

from candide.core.code_model import HierarchyItem, Symbol, Unavailable
from candide.core.diagram_check import WHOLE_FILE, ArrowCheck, Resolution, check, resolve
from candide.core.location import Location, Position, Range
from candide.core.mermaid import Arrow, Box

DEFAULTS = {
    "has_server": True,
    "exists": True,
    "indexing": False,
    "symbols": [],
    "workspace_symbols": [],
    "references": [],
    "supertypes": [],
    "definition": [],
    "imports": set(),
    "text": "",
}


class FakeLsp:
    """Each value is the answer for every argument, or a dict keyed by the argument; an exception is raised."""

    def __init__(self, **answers):
        self.answers = answers

    def _ask(self, method, key):
        answer = self.answers.get(method, DEFAULTS[method])
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, dict) and method not in ("imports",):
            return answer.get(key, DEFAULTS[method])
        if isinstance(answer, dict):
            return answer.get(key, set())
        return answer

    def has_server(self, path):
        return self._ask("has_server", path)

    def indexing(self, path):
        return self._ask("indexing", path)

    def exists(self, path):
        return self._ask("exists", path)

    def symbols(self, path):
        return self._ask("symbols", path)

    def workspace_symbols(self, name):
        return self._ask("workspace_symbols", name)

    def references(self, at):
        return self._ask("references", at)

    def supertypes(self, at):
        return self._ask("supertypes", at)

    def definition(self, at):
        return self._ask("definition", at)

    def imports(self, path):
        return self._ask("imports", path)

    def text(self, path):
        return self._ask("text", path)


def rng(l0, c0, l1, c1):
    return Range(Position(l0, c0), Position(l1, c1))


def loc(path, line, c0=0, c1=3):
    return Location(path, rng(line, c0, line, c1))


def sym(name, kind="class", line=0, container="", path="a.py", extent=(0, 9)):
    return Symbol(name, kind, loc(path, line, 6), container, rng(extent[0], 0, extent[1], 0))


def box(anchor, id="X", label="X", **kw):
    return Box(id, label, 1, anchor, **kw)


def ok(location, ranges, kind="class", name=""):
    return Resolution("ok", location, ranges, kind, name=name)


def test_path_and_symbol_resolves_to_the_symbol():
    field = sym("Field")
    r = resolve(box("a.py#Field"), FakeLsp(symbols={"a.py": [field, sym("Other", line=20, extent=(20, 25))]}))
    assert r.status == "ok"
    assert r.location == field.location
    assert r.ranges == (Location("a.py", field.extent),)
    assert r.kind == "class"
    assert r.name == "Field"


def test_dotted_and_qualified_names_match_the_container():
    observe = sym("observe", "method", 3, container="Field", extent=(3, 5))
    stray = sym("observe", "method", 12, container="Other", extent=(12, 14))
    r = resolve(box("a.py#Field.observe"), FakeLsp(symbols={"a.py": [stray, observe]}))
    assert (r.status, r.location) == ("ok", observe.location)
    field = sym("Field", path="a.hpp", container="core")
    wrong = sym("Field", path="a.hpp", line=30, container="other", extent=(30, 40))
    r = resolve(box("a.hpp#prism::core::Field"), FakeLsp(symbols={"a.hpp": [wrong, field]}))
    assert (r.status, r.location) == ("ok", field.location)


def test_no_match_is_broken():
    r = resolve(box("a.py#Nope"), FakeLsp(symbols={"a.py": [sym("Field")]}))
    assert r.status == "broken"
    assert "Nope" in r.reason and "a.py" in r.reason


def test_missing_file_is_broken():
    assert resolve(box("a.py#Field"), FakeLsp(exists=False)).status == "broken"


def test_several_matches_are_ambiguous_and_use_the_first():
    first, second = sym("run", "function", 1, extent=(1, 2)), sym("run", "function", 5, extent=(5, 6))
    r = resolve(box("a.py#run"), FakeLsp(symbols={"a.py": [first, second]}))
    assert r.status == "ambiguous"
    assert r.location == first.location
    assert r.others == (second.location,)


def test_path_alone_anchors_the_whole_file():
    r = resolve(box("meson.build"), FakeLsp(has_server=False))
    assert r.status == "ok" and r.kind == "file"
    assert r.ranges == (Location("meson.build", WHOLE_FILE),)
    assert r.location.path == "meson.build" and r.location.range.start == Position(0, 0)


def test_hash_alone_uses_workspace_symbols():
    field, other = sym("Field", path="x.py"), sym("FieldView", path="y.py")
    r = resolve(box("#Field"), FakeLsp(workspace_symbols={"Field": [other, field]}))
    assert (r.status, r.location) == ("ok", field.location)


def test_class_without_click_is_looked_up_by_name():
    field = sym("Field")
    parser = sym("Parser", path="p.py")
    lsp = FakeLsp(workspace_symbols={"Field": [field], "Parser": [parser]})
    assert resolve(Box("Field", "Field", 1, is_class=True), lsp).location == field.location
    assert resolve(Box("P", "Parse input", 1), lsp).status == "unanchored"
    assert resolve(Box("Parser", "Parser", 1), lsp).location == parser.location


def test_no_language_server_is_unknown():
    r = resolve(box("README.md#Intro"), FakeLsp(has_server=False))
    assert r.status == "unknown"
    assert "no language server for README.md" in r.reason


def test_server_error_is_unknown_with_its_message():
    r = resolve(box("a.py#Field"), FakeLsp(symbols=Unavailable("down")))
    assert (r.status, r.reason) == ("unknown", "down")


def test_indexing_server_with_no_match_is_unknown_and_partial():
    r = resolve(box("a.py#Field"), FakeLsp(indexing=True))
    assert (r.status, r.partial) == ("unknown", True)


def test_cpp_definition_ranges_count_too():
    header = sym("run", "function", 2, path="a.hpp", extent=(2, 2))
    body = sym("run", "function", 10, path="a.cpp", extent=(10, 20))
    lsp = FakeLsp(
        symbols={"a.hpp": [header], "a.cpp": [body]},
        definition={header.location: [body.location]},
    )
    r = resolve(box("a.hpp#run"), lsp)
    assert r.ranges == (Location("a.hpp", header.extent), Location("a.cpp", body.extent))


def test_failing_definition_lookup_keeps_the_ranges():
    header = sym("run", "function", 2, path="a.hpp", extent=(2, 2))
    r = resolve(box("a.hpp#run"), FakeLsp(symbols={"a.hpp": [header]}, definition=Unavailable("no")))
    assert r.status == "ok"
    assert r.ranges == (Location("a.hpp", header.extent),)
    assert r.partial is True


def test_an_unconfirmed_arrow_with_an_incomplete_end_is_unknown_and_partial():
    incomplete = Resolution("ok", DST.location, DST.ranges, "class", partial=True)
    r = check(arrow(), SRC, incomplete, FakeLsp(references=[]))
    assert (r.status, r.partial) == ("unknown", True)


SRC = ok(loc("s.py", 1), (Location("s.py", rng(0, 0, 9, 0)),), name="Src")
DST = ok(loc("d.py", 4), (Location("d.py", rng(3, 0, 8, 0)),), name="Dst")


def arrow(kind="uses"):
    return Arrow("S", "D", kind, "solid", "arrow", "", 1, 0)


@pytest.mark.parametrize("kind", ["uses", "owns", "has"])
def test_references_inside_the_source_range_confirm(kind):
    inside, outside = loc("s.py", 5), loc("s.py", 50)
    assert check(arrow(kind), SRC, DST, FakeLsp(references=[outside, loc("other.py", 5), inside])).status == "confirmed"
    assert check(arrow(kind), SRC, DST, FakeLsp(references=[outside, loc("other.py", 5)])).status == "unconfirmed"


def test_extends_uses_supertypes():
    base_here = HierarchyItem("Base", "class", DST.location)
    other = HierarchyItem("Other", "class", loc("o.py", 1))
    same_name = HierarchyItem("Dst", "class", loc("d.py", 7))
    a = arrow("extends")
    assert check(a, SRC, DST, FakeLsp(supertypes=[other, base_here])).status == "confirmed"
    assert check(a, SRC, DST, FakeLsp(supertypes=[other])).status == "unconfirmed"
    assert check(a, SRC, DST, FakeLsp(supertypes=[same_name])).status == "confirmed"


def test_a_same_named_supertype_in_another_file_does_not_confirm_extends():
    elsewhere = HierarchyItem("Dst", "class", loc("other.py", 7))
    assert check(arrow("extends"), SRC, DST, FakeLsp(supertypes=[elsewhere])).status == "unconfirmed"


def test_indirect_is_unchecked():
    r = check(arrow("indirect"), SRC, DST, FakeLsp())
    assert (r.status, r.reason) == ("unchecked", "dotted arrows are not checked")


@pytest.mark.parametrize("status", ["broken", "unanchored", "unknown"])
def test_an_unresolved_end_is_unchecked(status):
    bad = Resolution(status)
    assert check(arrow(), bad, DST, FakeLsp()) == ArrowCheck("unchecked", f"the source box is {status}")
    assert check(arrow(), SRC, bad, FakeLsp()) == ArrowCheck("unchecked", f"the target box is {status}")


def test_an_ambiguous_end_counts_as_resolved():
    ambiguous = Resolution("ambiguous", SRC.location, SRC.ranges, "class")
    assert check(arrow(), ambiguous, DST, FakeLsp(references=[loc("s.py", 1)])).status == "confirmed"


FILE_SRC = Resolution("ok", loc("s.py", 0), (Location("s.py", WHOLE_FILE),), "file")
FILE_DST = Resolution("ok", loc("d.py", 0), (Location("d.py", WHOLE_FILE),), "file")


def test_a_file_to_file_arrow_uses_imports():
    assert check(arrow(), FILE_SRC, FILE_DST, FakeLsp(imports={"s.py": {"d.py"}})).status == "confirmed"
    assert check(arrow(), FILE_SRC, FILE_DST, FakeLsp(imports={"s.py": {"x.py"}})).status == "unconfirmed"


def test_a_symbol_to_file_arrow_is_not_confirmed_by_its_files_imports():
    r = check(arrow(), SRC, FILE_DST, FakeLsp(imports={"s.py": {"d.py"}}))
    assert (r.status, r.reason) == ("unchecked", "a symbol to a file is not checked")


@pytest.mark.parametrize("error", [TimeoutError(), FutureTimeout(), Unavailable("down")])
def test_reference_failure_is_unknown(error):
    r = check(arrow(), SRC, DST, FakeLsp(references=error))
    assert r.status == "unknown"
    assert r.reason


def test_timeout_reason_mentions_it():
    assert "timed out" in check(arrow(), SRC, DST, FakeLsp(references=TimeoutError())).reason


def test_unconfirmed_while_indexing_is_unknown_and_partial():
    r = check(arrow(), SRC, DST, FakeLsp(indexing=True))
    assert (r.status, r.partial) == ("unknown", True)


@pytest.mark.parametrize("anchor", ["a.py#", "#", "a.py#::"])
def test_empty_symbol_in_anchor_is_broken(anchor):
    r = resolve(box(anchor), FakeLsp(symbols={"a.py": [sym("Field")]}))
    assert (r.status, r.reason) == ("broken", "empty symbol in anchor")


def test_empty_anchor_is_broken():
    r = resolve(box(""), FakeLsp())
    assert r.status == "broken" and "empty" in r.reason


def test_the_targets_own_declaration_is_not_a_use():
    field = sym("Field")
    observe = sym("observe", "method", 3, container="Field", extent=(3, 5))
    source = ok(field.location, (Location("a.py", field.extent),), name="Field")
    target = ok(observe.location, (Location("a.py", observe.extent),), "method", "observe")
    assert check(arrow(), source, target, FakeLsp(references=[observe.location])).status == "unconfirmed"


def at(path, line, character):
    return Location(path, rng(line, character, line, character + 1))


def test_inside_bounds_start_counts_end_does_not():
    source = ok(loc("s.py", 1), (Location("s.py", rng(2, 4, 6, 0)),))
    lsp = lambda ref: FakeLsp(references=[ref])
    assert check(arrow(), source, DST, lsp(at("s.py", 2, 4))).status == "confirmed"
    assert check(arrow(), source, DST, lsp(at("s.py", 6, 0))).status == "unconfirmed"
    assert check(arrow(), source, DST, lsp(at("s.py", 5, 99))).status == "confirmed"
    assert check(arrow(), source, DST, lsp(at("other.py", 3, 0))).status == "unconfirmed"


CALLER = ok(loc("s.hpp", 0), (Location("s.hpp", rng(0, 0, 3, 0)),), "function", "_get_impl")
CALLED = ok(loc("d.hpp", 5), (Location("d.hpp", rng(5, 0, 9, 0)),), "method", "load")


def test_a_use_the_server_cannot_tie_to_its_target_is_unknown_when_the_code_names_it():
    through_a_template = FakeLsp(text={"s.hpp": "auto _get_impl() {\n  return storage->load(path);\n}\nvoid other();"})
    r = check(arrow(), CALLER, CALLED, through_a_template)
    assert (r.status, r.named, r.partial) == ("unknown", True, False)
    assert "load" in r.reason


@pytest.mark.parametrize("code", ["preload(path); loader();", "", "x();\n\n\n\nload();"])
def test_a_longer_word_or_one_outside_the_source_is_not_the_targets_name(code):
    assert check(arrow(), CALLER, CALLED, FakeLsp(text={"s.hpp": code})).status == "unconfirmed"


def test_a_class_that_only_declares_the_target_does_not_name_a_use_of_it():
    declared = ok(loc("s.hpp", 1), (Location("s.hpp", rng(1, 0, 1, 20)),), "method", "load")
    assert check(arrow(), CALLER, declared, FakeLsp(text={"s.hpp": "class Store {\n  void load();\n};"})).status == "unconfirmed"


def test_a_plain_word_names_code_only_when_a_symbol_has_that_name():
    word = Box("M", "miss", 1)
    assert resolve(word, FakeLsp()).status == "unanchored"
    assert resolve(word, FakeLsp(workspace_symbols=[sym("miss", "function")])).status == "ok"
    assert resolve(word, FakeLsp(indexing=True)).status == "unknown"


def test_a_question_mark_ends_a_question_and_is_no_part_of_the_name():
    thirsty = sym("is_thirsty", "function", path="water.hpp")
    lsp = FakeLsp(workspace_symbols={"is_thirsty": [thirsty]})
    assert resolve(Box("Q", "is_thirsty?", 1), lsp).location == thirsty.location
    assert resolve(Box("Q", "is_thirsty ?", 1), lsp).location == thirsty.location
    assert resolve(Box("Q", "is it thirsty?", 1), lsp).status == "unanchored"


@pytest.mark.parametrize("path, code, named", [
    ("a.cpp", "void run() {\n  target(1);\n}", True),
    ("a.cpp", "void run() {\n  // as target does\n}", False),
    ("a.cpp", "void run() {\n  /* like\n target */ other(1'000);\n}", False),
    ("a.cpp", 'void run() {\n  log("target failed");\n}', False),
    ("a.cpp", "void run() {\n  a('\"'); target(); b('\"');\n}", True),
    ("a.rs", "fn run<'a>(x: &'a str) {\n  target(x)\n}", True),
    ("a.py", "def run():\n    '''Calls\n    target.'''\n    # target\n", False),
    ("a.py", 'def run():\n    """Not here."""\n    return f"{target()} # 1"\n', True),
    ("a.py", 'def run(x):\n    return getattr(x, "target")  # by name\n', True),
])
def test_only_code_names_a_target_not_a_comment_nor_a_string(path, code, named):
    source, target = loc(path, 0), loc("b.cpp", 7)
    ranges = (Location(path, rng(0, 0, code.count("\n"), 0)),)
    r = check(
        Arrow("A", "B", "uses", "solid", "arrow", "", 1, 0),
        ok(source, ranges, "function", "run"), ok(target, (target,), "function", "target"), FakeLsp(text={path: code}),
    )
    assert (r.status, r.named) == (("unknown", True) if named else ("unconfirmed", False))


@pytest.mark.parametrize("asked", ["water.hpp#litres", "litres"])
def test_a_reading_of_the_project_that_ends_while_the_name_is_asked_leaves_the_answer_open(asked):
    class Ending(FakeLsp):
        reading = True

        def indexing(self, path):
            return self.reading

        def symbols(self, path):
            self.reading = False
            return []

        def workspace_symbols(self, name):
            self.reading = False
            return []

    asked_for = Box("L", "litres", 1) if asked == "litres" else box(asked)
    found = resolve(asked_for, Ending())
    assert found.status == "unknown" and found.partial
