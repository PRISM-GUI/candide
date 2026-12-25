import difflib

import pytest

from candide.core import notebook as nb
from candide.plugins.changed_files import PullFile, PullHunk
from candide.plugins.notebook_review import reading_of
from candide.ui.pull_review_view import diff_of, folds_of


def _text(*cells, **kept):
    """Of (kind, source, results)."""
    book = nb.empty()
    book.cells[:] = [nb.new_cell(book, kind, source) for kind, source, *_ in cells]
    for number, (cell, (_kind, _source, *results)) in enumerate(zip(book.cells, cells)):
        cell["id"] = f"c{number}"
        if results:
            cell["outputs"] = [{"name": "stdout", "output_type": "stream", "text": [f"{line}\n" for line in results]}]
    return nb.write(book).decode()


def _changed(old, new):
    a, b = old.split("\n"), new.split("\n")
    hunks = [
        PullHunk(i1 + (i2 > i1), i2 - i1, j1 + (j2 > j1), j2 - j1, tuple(a[i1:i2]))
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"
    ]  # fmt: skip
    return PullFile("a.ipynb", "modified", new, tuple(hunks))


def _shown(file):
    """What the tab shows: the lines, those removed, and what stands for those hidden."""
    diff, folds = diff_of(file), folds_of(file, [])
    rows = []
    for at, line in enumerate(diff.file.text.split("\n")):
        hidden = next((fold for fold in folds if fold[0] <= at < fold[0] + fold[1]), None)
        rows += [f"- {gone}" for block, _, removed, _ in diff.phantoms if block == at for gone in removed]
        if hidden is None:
            rows.append(f"  {line}")
        elif hidden[0] == at:
            rows.append(f"[{hidden[2]}]")
    return rows


OLD = _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb"), ("code", "c", "1", "2"))


def test_a_changed_line_reads_as_it_was_typed_and_the_file_keeps_its_lines():
    new = _text(("markdown", "# Title"), ("code", "import a\nb = \"è\"\nb"), ("code", "c", "1", "2"))
    file = _changed(OLD, new)
    assert _shown(file) == ["[Cell 2, after 1 unchanged line]", "  import a", '- b = "é"', '  b = "è"', "  b", "[The end, after 1 unchanged line]"]
    assert len(diff_of(file).file.text.split("\n")) == len(new.split("\n"))
    [hunk] = file.hunks
    assert diff_of(file).file.text.split("\n")[hunk.new_start - 1] == 'b = "è"'


def test_results_that_changed_are_said_and_not_shown():
    file = _changed(OLD, _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb"), ("code", "c", "1", "3")))
    assert _shown(file) == ["[3 cells, after 5 unchanged lines; results or details changed]"]
    assert diff_of(file).file.hunks == ()


def test_a_cell_that_is_gone_shows_its_lines_and_not_its_results():
    file = _changed(OLD, _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb")))
    assert [row for row in _shown(file) if row[0] == "-"] == ["- # %%", "- c"]


def test_a_new_cell_has_its_name():
    file = _changed(OLD, _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb"), ("code", "c", "1", "2"), ("raw", "x\n\ny")))
    assert _shown(file)[-5:-1] == ["[Cell 4 (raw)]", "  x", "  ", "  y"]


@pytest.mark.parametrize("text", ["{}", "[", '{"cells": [{"cell_type": "code", "source": ["a", "b"]}]}', '{"cells": [{"cell_type": "code", "source": "a\\nb"}]}'])
def test_a_notebook_whose_lines_are_not_those_of_its_file_is_read_as_it_is(text):
    reading = reading_of(PullFile("a.ipynb", "modified", text, ()))
    assert reading is None or not reading.cells
    assert reading_of(PullFile("a.py", "modified", OLD, ())) is None
