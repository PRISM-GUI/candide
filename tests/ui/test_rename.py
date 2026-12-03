from types import SimpleNamespace

from candide.core.location import Position, Range
from candide.ui.rename import by_file, rename_summary, uniform_ranges, word_at


def _edit(path, line, start, end, new_text="go"):
    return SimpleNamespace(
        path=path, range=Range(Position(line, start), Position(line, end)), new_text=new_text
    )


def test_the_word_at_the_caret_is_the_identifier_around_it():
    assert word_at("x = run_all(y)", 6) == "run_all"
    assert word_at("x = run_all(y)", 4) == "run_all"   # at its start
    assert word_at("x = run_all(y)", 11) == "run_all"  # right after it
    assert word_at("é = 1", 0) == "é"
    assert word_at("a = (", 4) == ""


def test_edits_are_grouped_by_file_in_their_order():
    edits = [_edit("a.py", 0, 0, 1), _edit("b.py", 2, 0, 1), _edit("a.py", 3, 0, 1)]
    assert {path: [e.range.start.line for e in group] for path, group in by_file(edits).items()} == {
        "a.py": [0, 3],
        "b.py": [2],
    }


def test_one_new_text_on_single_lines_gives_byte_ranges_for_the_document():
    text = "é = run()\nrun()\n"
    edits = [_edit("a.py", 0, 4, 7), _edit("a.py", 1, 0, 3)]
    assert uniform_ranges(text, edits) == ("go", [((0, 5), (0, 8)), ((1, 0), (1, 3))])


def test_mixed_new_texts_or_an_edit_across_lines_are_not_uniform():
    text = "run\nrun\n"
    assert uniform_ranges(text, [_edit("a.py", 0, 0, 3, "go"), _edit("a.py", 1, 0, 3, "do")]) is None
    across = SimpleNamespace(path="a.py", range=Range(Position(0, 0), Position(1, 1)), new_text="go")
    assert uniform_ranges(text, [across]) is None


def test_the_summary_counts_places_and_files():
    edits = [_edit("a.py", 0, 0, 1), _edit("b.py", 2, 0, 1), _edit("a.py", 3, 0, 1)]
    assert rename_summary(edits) == "Renamed 3 places in 2 files"
    assert rename_summary(edits[:1]) == "Renamed 1 place in 1 file"


def test_a_new_text_holding_a_line_break_is_not_uniform():
    # what a formatter sends: the one-line replace would put the break inside a line
    text = "def f(): pass\nf()\n"
    assert uniform_ranges(text, [_edit("a.py", 0, 8, 9, "\n    ")]) is None
