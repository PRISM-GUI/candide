import textwrap

import pytest

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.script_cells import as_sent, piece_at, pieces, same_pieces, without_shown_values

SCRIPT = textwrap.dedent('''\
    """Of the wind."""
    import numpy as np

    # %% Load
    speed = np.arange(3)

    # %% [markdown]
    # Some words

    #%%
    # what it is
    speed.mean()
    ''')


def test_a_script_is_read_in_pieces():
    found = pieces(SCRIPT)

    assert [(piece.first, piece.last, piece.is_code) for piece in found] == [(0, 2, True), (3, 5, True), (6, 8, False), (9, 12, True)]
    assert [piece.name for piece in found] == ["Of the wind.", "Load", "", "speed.mean()"]
    assert "\n".join(piece.text for piece in found) == SCRIPT


def test_a_script_without_a_mark_has_none():
    assert pieces("x = 1\n# 50 %% of it\n    # %% indented\n") == []


@pytest.mark.parametrize("mark, title", [("# %% A plot", "A plot"), ("#%%A plot", "A plot"), ("# In[12]:", ""), ("# In[ ]:", ""), ("# %%%% Within", "Within"), ("# %%", "")])
def test_the_marks_of_other_programs(mark, title):
    (only,) = pieces(f"{mark}\nx")
    assert (only.title, only.is_code) == (title, True)


def test_blank_lines_above_the_first_mark_are_no_piece():
    assert [piece.first for piece in pieces("\n\n# %%\nx")] == [2]


def test_the_piece_of_a_line():
    found = pieces("\n# %%\na\n# %%\nb")
    assert [piece_at(found, line) for line in range(5)] == [None, 0, 0, 1, 1]


def test_a_long_first_line_is_cut():
    assert len(pieces("# %%\n" + "x" * 500)[0].name) == 60


def _edited(before, now):
    return same_pieces(pieces(before), pieces(now))


def test_pieces_are_found_again_after_an_edit():
    before = "# %% a\n1\n# %% b\n2\n# %% c\n3"
    assert _edited(before, before) == {0: 0, 1: 1, 2: 2}
    assert _edited(before, before.replace("2", "22")) == {0: 0, 1: 1, 2: 2}
    assert _edited(before, "# %% new\n0\n" + before) == {1: 0, 2: 1, 3: 2}
    assert _edited(before, "# %% a\n1\n# %% c\n3") == {0: 0, 1: 2}
    assert _edited(before, before.replace("# %% b\n2", "# %% new\n0\n# %% b\n22")) == {0: 0, 2: 1, 3: 2}


def test_the_lines_above_are_sent_as_comments():
    code, above = as_sent("# %%\nx = 1\n", 2)
    assert (code, above) == ("#\n#\n# %%\nx = 1\n", 0)


def test_a_chosen_part_of_a_block_is_sent_as_code_of_its_own():
    assert as_sent("    x = 1\n    y = 2", 1).code == "#\nx = 1\ny = 2"


def test_a_magic_of_a_whole_cell_comes_first():
    assert as_sent("# %% slow\n\n%%time\nwork()", 4) == ("%%time\nwork()", 6)


def test_a_mark_inside_a_string_begins_no_piece():
    text = '# %% One\ntext = """\n# %% not a cell\n"""\n# %% Two\n%matplotlib inline\n'
    assert [piece.title for piece in pieces(text)] == ["One", "Two"]


def test_a_string_one_has_just_begun_hides_no_piece():
    assert [piece.title for piece in pieces('# %% One\ntext = """\n# %% Two\n')] == ["One", "Two"]


def test_the_last_value_of_a_piece_is_not_called_unused():
    """It is what the piece shows; a value above it is still of no use."""
    text = "a = 1\n\n# %%\na\na.b\n# seen\n\n# %%\na + (\n  1)\n"
    problems = [Fact("diagnostic", Location("a.py", Range(Position(*start), Position(*end))), "basedpyright", None, "unused", data={"code": code}) for start, end, code in (
        ((3, 0), (3, 1), "reportUnusedExpression"), ((4, 0), (4, 3), "reportUnusedExpression"), ((4, 0), (4, 3), "other"), ((8, 0), (9, 4), "B018"))]
    assert without_shown_values(problems, text) == [problems[0], problems[2]]
    assert without_shown_values(problems, text.replace("%%", "")) == problems

