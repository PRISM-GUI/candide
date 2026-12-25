from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.code_model import TextEdit
from candide.core.notebook_code import code_of, edits_in_cells, ipython_lines, problems_in_cells


def _cell(source, kind="code"):
    return {"cell_type": kind, "metadata": {}, "source": source}


def test_the_code_cells_follow_each_other_and_say_where_they_begin():
    cells = [_cell("# T", "markdown"), _cell(["import os\n", "a = 1"]), _cell(""), _cell("a")]
    code = code_of(cells)
    assert code.text == "import os\na = 1\n\na\n"
    assert [code.first_lines.get(id(cell)) for cell in cells] == [None, 0, 2, 3]


def test_ipythons_lines_are_no_python_and_every_letter_stays_at_its_place():
    cells = [_cell("%matplotlib inline\nif a:\n    !ls é\nx"), _cell("%%bash\nif then\n"), _cell("b")]
    code = code_of(cells)
    assert code.text == "#matplotlib inline\nif a:\n    #ls é\nx\n\n\n\nb\n"
    assert code.text.split("\n")[code.first_lines[id(cells[2])]] == "b"


def _problem(line, message="wrong", code=""):
    at = Range(Position(line, 1), Position(line, 2))
    return Fact("cell_diagnostic", Location("a.ipynb.cells.py", at), "pyright", 0, message, data={"severity": "error", "code": code})


def test_a_problem_is_counted_in_its_cell_and_what_only_a_file_forbids_is_left_out():
    cells = [_cell("a = 1\nb"), _cell("words", "markdown"), _cell("c"), _cell("d")]
    fine = [_problem(1, code="reportUnusedExpression"), _problem(2, '"display" is not defined'), _problem(2, '"await" allowed only within async function')]
    found = problems_in_cells([_problem(1), _problem(2, "worse"), *fine], code_of(cells).first_lines)
    said = [[(each.location.range.start.line, each.message) for each in found[id(cell)]] for cell in (cells[0], cells[2], cells[3])]
    assert said == [[(1, "wrong")], [(0, "worse")], []]


def test_a_change_of_the_code_is_counted_in_its_cell():
    cells = [_cell("a = 1\nb"), _cell("words", "markdown"), _cell("c"), _cell("a")]
    edits = [TextEdit("a.ipynb.cells.py", Range(Position(line, 0), Position(line, 1)), "z") for line in (0, 3)]
    found = edits_in_cells(edits, code_of(cells).first_lines)
    assert [[(each.range.start.line, each.range.end.character) for each in found.get(id(cell), [])] for cell in cells] == [[(0, 1)], [], [], [(0, 1)]]


def test_lines_python_does_not_read_are_told_by_a_word_of_theirs():
    cells = [_cell("%time rate(2)\nrate = 1\n!echo rates"), _cell("%%timeit\nrate + 1"), _cell("rate", "markdown")]
    assert (ipython_lines(cells, "rate"), ipython_lines(cells, "rates"), ipython_lines(cells, "ra")) == (2, 1, 0)
