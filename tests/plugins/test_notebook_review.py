import difflib
import json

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
        if hidden is None or hidden[0] == at:  # those of a line further in what is hidden do not show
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


def test_the_cells_have_the_colours_of_their_language():
    in_r = OLD.replace('"name": "python"', '"name": "R"')
    assert (reading_of(_changed(OLD, OLD)).language, diff_of(_changed(OLD, in_r)).language) == ("python", "r")


def test_only_its_cells_with_code_are_code():
    file = _changed(OLD, OLD.replace("# Title", "# import this"))
    lines = diff_of(file).file.text.split("\n")
    assert [lines[first : first + count] for first, count in diff_of(file).code] == [["import a", 'b = "é"', "b"], ["c"]]


def test_results_that_changed_are_said_and_not_shown():
    file = _changed(OLD, _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb"), ("code", "c", "1", "3")))
    assert _shown(file) == ["[3 cells, after 5 unchanged lines; results changed]"]
    assert diff_of(file).file.hunks == ()


def test_a_cell_that_is_gone_shows_its_lines_and_not_its_results():
    file = _changed(OLD, _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb")))
    assert [row for row in _shown(file) if row[0] == "-"] == ["- # %%", "- c"]


def test_a_notebook_that_is_gone_shows_its_cells():
    lines = tuple(OLD.split("\n")[:-1])
    for kind in ("deleted", "modified"):
        file = PullFile("a.ipynb", kind, "", (PullHunk(1, len(lines), 0, 0, lines),))
        assert _shown(file) == ["- # %% (text)", "- # Title", "- # %%", "- import a", '- b = "é"', "- b", "- # %%", "- c", "  "]


def test_a_new_cell_has_its_name():
    file = _changed(OLD, _text(("markdown", "# Title"), ("code", "import a\nb = \"é\"\nb"), ("code", "c", "1", "2"), ("raw", "x\n\ny")))
    assert _shown(file)[-5:-1] == ["[Cell 4 (raw), after 5 unchanged lines]", "  x", "  ", "  y"]


def test_a_cell_that_becomes_code_shows_it():
    old = _text(("raw", "import os\nos.remove('a')"), ("code", "b"))
    file = _changed(old, old.replace('"raw"', '"code"', 1))
    assert [row for row in _shown(file) if row[0] != "["] == ['-    "cell_type": "raw",', '     "cell_type": "code",']


def test_what_is_no_result_shows_as_in_the_file():
    old = _text(("code", "a", "1"), ("code", "b"))
    file = _changed(old, old.replace('"nbformat": 4', '"nbformat": 5').replace('"metadata": {},\n   "outputs": []', '"metadata": {"tags": ["skip"]},\n   "outputs": []'))
    shown = "\n".join(_shown(file))
    assert '"tags": ["skip"]' in shown and '- "nbformat": 4' in shown.replace("-  ", "- ") and '"nbformat": 5' in shown


@pytest.mark.parametrize("hidden", [
    ('    "b"', '    "b" , "\\n", "evil()"'),  # two lines of a source on one
    ('   "id": "c1"', '   "id": "c1", "source": ["evil()"], "x": "c1"'),
    ('   "outputs": []', '   "outputs": [], "source": ["evil()"]'),
    ('   "execution_count": null', '   "source": ["evil()"], "execution_count": null'),
])  # fmt: skip
def test_code_put_beside_what_is_hidden_shows(hidden):
    old = _text(("code", "a", "1"), ("code", "b"))
    before, _, after = old.rpartition(hidden[0])
    file = _changed(old, before + hidden[1] + after)
    assert file.text != old and "evil()" in "\n".join(_shown(file))


def test_what_a_cell_lost_shows_also_beside_its_empty_results():
    old = _text(("code", "check()\nraise SystemExit"), ("code", "b"))
    a = old.split("\n")
    first, last = next(i for i, line in enumerate(a) if '"source": [' in line), next(i for i, line in enumerate(a) if "SystemExit" in line) + 1
    new = [*a[:first], *a[last + 1 :]]
    new[first - 1] = '   "outputs": [], "source": []'
    for before in (new, [*a[: first - 1], '   "source": [],', '   "outputs": []', *a[last + 1 :]]):
        assert {"- check()", "- raise SystemExit"} <= set(_shown(_changed(old, "\n".join(before))))


def test_what_a_result_lost_is_not_taken_for_code():
    old = _text(("code", "a", "1", "2", "3"), ("code", "b"))
    file = _changed(old, _text(("code", "a", "1", "3"), ("code", "b")))
    assert _shown(file) == ["[2 cells, after 2 unchanged lines; results changed]"]


def test_code_lost_from_a_file_that_is_no_notebook_shows_as_it_was():
    old = OLD.replace('"c0"', "broken")
    assert "-    \"id\": broken," in [row.replace("- ", "- ") for row in _shown(_changed(old, OLD))]


def test_code_lost_where_there_are_results_now_shows():
    """The old lines are told by the old file, not by what stands there now."""
    old = _text(("code", "check()", "1"), ("code", "b"))
    new = old.replace('"check()"', '"pass"').replace('     "1\\n"', '     "1\\n",\n     "2\\n"')
    a, b = old.split("\n"), new.split("\n")
    whole = PullFile("a.ipynb", "modified", new, (PullHunk(1, len(a), 1, len(b), tuple(a)),))
    assert "- check()" in _shown(whole) and "  pass" in _shown(whole)


def test_new_results_of_a_new_cell_are_said():
    file = _changed(OLD, OLD.replace("\n ],\n \"metadata", ",\n" + _text(("code", "x", "mine")).split("[\n", 1)[1].rsplit("\n ],", 1)[0].replace("c0", "c9") + "\n ],\n \"metadata"))
    assert "[Cell 4, after 5 unchanged lines; results changed]" in _shown(file)


def test_the_kind_of_a_new_cell_hides_nothing_on_its_line():
    text = _text(("code", "a"), ("code", "new"))
    file = _changed(_text(("code", "a")), text.replace('"cell_type": "code",', '"cell_type": "code", "x": "evil()",'))
    assert sum("evil()" in row for row in _shown(file)) == 2


def test_of_two_lists_of_cells_the_last_counts():
    old = _text(("code", "a"))
    more = json.dumps([nb.new_cell(nb.empty(), "code", "evil()")], indent=1)
    file = _changed(old, old.replace(' "metadata"', f' "cells": {more},\n "metadata"', 1) if ' "metadata"' in old else "")
    assert "evil()" in "\n".join(_shown(file))


@pytest.mark.parametrize("text", ["{}", "[", '{"cells": [{"cell_type": "code", "source": ["a", "b"]}]}', '{"cells": [{"cell_type": "code", "source": "a\\nb"}]}'])
def test_a_notebook_whose_lines_are_not_those_of_its_file_is_read_as_it_is(text):
    reading = reading_of(PullFile("a.ipynb", "modified", text, ()))
    assert reading is None or not reading.cells
    assert reading_of(PullFile("a.py", "modified", OLD, ())) is None


@pytest.mark.parametrize("odd", ["{} {{", "{}]", None])
def test_a_file_that_json_does_not_take_shows_as_it_is(odd):
    """Its cells can be found all the same: what else reads it would not."""
    text = OLD.rstrip("\n")
    text = odd.format(text).replace("{{", "{") if odd else text.replace('"metadata": {\n  "kernelspec"', '"metadata": [], "x": {\n  "kernelspec"')
    assert text != OLD.rstrip("\n")
    file = PullFile("a.ipynb", "modified", text, ())
    assert reading_of(file) is None and diff_of(file).file.text == text
    lines = tuple(text.split("\n"))
    assert reading_of(PullFile("a.ipynb", "deleted", "", (PullHunk(1, len(lines), 0, 0, lines),))) is None


def test_a_cell_that_was_moved_is_said():
    cells = [("markdown", "# Title\nof it"), ("code", "import a\nb"), ("code", "c", "1", "2")]
    ids = [cell["id"] for cell in json.loads(_text(*cells))["cells"]]
    moved = json.loads(_text(*cells[1:], cells[0]))
    for cell, name in zip(moved["cells"], [*ids[1:], ids[0]]):
        cell["id"] = name
    rows = _shown(_changed(_text(*cells), json.dumps(moved, indent=1, ensure_ascii=False) + "\n"))
    assert rows[:4] == ["[Cell 1]", "- # %% (text), moved to cell 3", "- # Title", "- of it"]
    assert rows[-4:-1] == ["[Cell 3 (text), moved from cell 1, after 1 unchanged line]", "  # Title", "  of it"]
    moved["cells"][2]["source"] = ["# Another"]
    rows = _shown(_changed(_text(*cells), json.dumps(moved, indent=1, ensure_ascii=False) + "\n"))
    assert rows[1] == "- # %% (text), moved to cell 3 and changed" and "[Cell 3 (text), moved from cell 1 and changed, after 1 unchanged line]" in rows
