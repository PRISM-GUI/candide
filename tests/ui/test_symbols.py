from types import SimpleNamespace

from candide.core.location import Location, Position, Range
from candide.ui.symbols import definitions_first, file_query, matching, symbol_label, workspace_query


def _symbol(name, kind="function", container="", path="a.py", line=0):
    start = Position(line, 0)
    return SimpleNamespace(
        name=name, kind=kind, container=container, location=Location(path, Range(start, start))
    )


def test_at_searches_the_file_and_hash_the_project():
    assert file_query("@run") == "run"
    assert file_query("run") is None
    assert workspace_query("#Run") == "Run"
    assert workspace_query("@run") is None


def test_a_file_symbol_label_names_its_kind_and_container():
    assert symbol_label(_symbol("run", "method", "A")) == "run  method in A"
    assert symbol_label(_symbol("A", "class")) == "A  class"


def test_a_project_symbol_label_also_names_its_place():
    found = _symbol("run", "method", "A", path="src/a.py", line=11)
    assert symbol_label(found, place=True) == "run  method in A  src/a.py:12"


def test_matching_ranks_by_fuzzy_score_and_ignores_spaces():
    symbols = [_symbol("Alpha"), _symbol("beta"), _symbol("all_items")]
    assert [s.name for s in matching(symbols, "al")] == ["all_items", "Alpha"]
    assert [s.name for s in matching(symbols, " A i ")] == ["all_items"]
    assert matching(symbols, "") == symbols


def test_a_word_start_match_ranks_before_a_scattered_one():
    symbols = [_symbol("xaxbxc"), _symbol("a_b_c")]
    assert [s.name for s in matching(symbols, "abc")] == ["a_b_c", "xaxbxc"]


def test_a_functions_variables_come_after_what_has_a_name_of_its_own():
    symbols = [_symbol("run", "variable"), _symbol("runner", "variable"), _symbol("run_all"), _symbol("run", "method")]
    assert [(s.name, s.kind) for s in definitions_first(symbols, "run")] == [
        ("run", "method"), ("run", "variable"), ("run_all", "function"), ("runner", "variable"),
    ]  # fmt: skip
