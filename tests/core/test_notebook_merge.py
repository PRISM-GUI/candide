import copy

from candide.core import notebook as nb
from candide.core.notebook_merge import Kept, merged, side_taken, take_side

KERNEL = {"kernelspec": {"name": "python3"}}


def _cell(source, kind="code", id=None, out=None, **metadata):
    cell = {"cell_type": kind, "metadata": metadata, "source": nb.lines_of(source)}
    if id is not None:
        cell["id"] = id
    if kind == "code":
        cell |= {"execution_count": 1 if out else None, "outputs": [{"output_type": "stream", "name": "stdout", "text": [out]}] if out else []}
    return cell


def _book(*cells, minor=5, **metadata):
    return nb.Notebook({"cells": list(cells), "metadata": {**KERNEL, **metadata}, "nbformat": 4, "nbformat_minor": minor})


def _text_merge(base, first, second):
    """What git merge-file does, by hand: both changed it."""
    return f"<<<<<<< a\n{first}=======\n{second}>>>>>>> b\n", True


def _merge(base, first, second, text_merge=_text_merge):
    before = copy.deepcopy((base and base.data, first.data, second.data))
    done = merged(base, first, second, text_merge)
    assert before == (base and base.data, first.data, second.data)  # none of them is touched
    ids = [cell["id"] for cell in done.book.cells if "id" in cell]
    assert len(set(ids)) == len(ids)
    return done


def _sources(done):
    return [nb.source_of(cell) for cell in done.book.cells]


def test_each_side_changed_another_cell():
    base = _book(_cell("a", id="1"), _cell("b", id="2"), _cell("c", id="3"))
    first = _book(_cell("a2", id="1", out="new a"), _cell("b", id="2"), _cell("c", id="3"))
    second = _book(_cell("a", id="1"), _cell("b", id="2"), _cell("c2", id="3", out="new c"), _cell("d", id="4"))
    done = _merge(base, first, second)
    assert (_sources(done), done.conflicts) == (["a2", "b", "c2", "d"], 0)
    assert [bool(nb.outputs_of(cell)) for cell in done.book.cells] == [True, False, True, False]


def test_ran_again_on_both_sides_is_no_conflict():
    base = _book(_cell("a", id="1", out="1"))
    done = _merge(base, _book(_cell("a", id="1", out="2")), _book(_cell("a", id="1", out="3")))
    assert done.conflicts == 0 and nb.text_of(nb.outputs_of(done.book.cells[0])[0]["text"]) == "2"
    done = _merge(base, base, _book(_cell("a", id="1", out="3")))
    assert nb.text_of(nb.outputs_of(done.book.cells[0])[0]["text"]) == "3"


def test_a_cell_both_changed_has_the_conflict_in_it_and_no_results():
    base = _book(_cell("x = 1\n", id="1", out="1"), _cell("b", id="2"))
    done = _merge(base, _book(_cell("x = 2", id="1", out="2"), _cell("b", id="2")), _book(_cell("x = 3", id="1", out="3"), _cell("b2", id="2")))
    assert _sources(done) == ["<<<<<<< a\nx = 2\n=======\nx = 3\n>>>>>>> b", "b2"] and done.conflicts == 1
    assert nb.outputs_of(done.book.cells[0]) == [] and done.book.cells[0]["execution_count"] is None
    solved = _merge(base, _book(_cell("x = 2", id="1")), _book(_cell("x = 3", id="1")), lambda *_: ("x = 5\n", False))
    assert _sources(solved) == ["x = 5"] and solved.conflicts == 0


def test_deleted_here_and_changed_there_is_a_conflict_else_it_goes():
    base = _book(_cell("a", id="1"), _cell("b", id="2"), _cell("c", id="3"))
    done = _merge(base, _book(_cell("c", id="3")), _book(_cell("a", id="1", out="ran"), _cell("b2", id="2"), _cell("c", id="3")))
    assert _sources(done) == ["<<<<<<< a\n=======\nb2\n>>>>>>> b", "c"] and done.conflicts == 1


def test_cells_added_at_one_place_are_all_kept_and_the_same_one_once():
    base = _book(_cell("a", id="1"))
    done = _merge(base, _book(_cell("a", id="1"), _cell("mine", id="m"), _cell("same", id="s")), _book(_cell("a", id="1"), _cell("theirs", id="m"), _cell("same", id="t")))
    assert _sources(done) == ["a", "mine", "theirs", "same"] and done.conflicts == 0


def test_older_notebooks_have_no_names_for_their_cells():
    base = _book(_cell("import numpy\nx = 1"), _cell("plot(x)"), _cell("# End", "markdown"), minor=4)
    first = _book(_cell("import numpy\nx = 2"), _cell("plot(x)"), _cell("# End", "markdown"), minor=4)
    second = _book(_cell("import numpy\nx = 1"), _cell("new()"), _cell("plot(x)"), _cell("# The end", "markdown"), minor=4)
    done = _merge(base, first, second)
    assert _sources(done) == ["import numpy\nx = 2", "new()", "plot(x)", "# The end"] and done.conflicts == 0
    assert not any("id" in cell for cell in done.book.cells)
    done = _merge(base, first, _book(_cell("import numpy\nx = 1", id="n"), _cell("plot(x)", id="o"), _cell("# End", "markdown", id="p")))
    assert all("id" in cell for cell in done.book.cells) and done.book.data["nbformat_minor"] == 5


def test_what_is_kept_beside_the_cells():
    base = _book(_cell("a", "markdown", id="1", tags=["x"]), old=1, kept=1)
    first = _book(_cell("a", "markdown", id="1", tags=["x"], mine=True), kept=2, mine=1)
    second = _book(_cell("a2", "markdown", id="1", tags=["y"]), old=1, kept=3, theirs=1)
    done = _merge(base, first, second)
    assert done.book.data["metadata"] == {**KERNEL, "kept": 2, "mine": 1, "theirs": 1}
    assert done.book.cells[0]["metadata"] == {"tags": ["y"], "mine": True}


def test_a_notebook_both_sides_made():
    done = _merge(None, _book(_cell("a", id="1")), _book(_cell("a", id="2"), _cell("b", id="3")))
    assert _sources(done) == ["a", "b"] and done.conflicts == 0


def test_what_both_sides_changed_beside_the_text_is_told():
    kernels = [{"kernelspec": {"name": name, "display_name": name}, "language_info": {"version": name}} for name in ("python3", "julia-1.9", "ir")]
    base, first, second = (
        _book(_cell("a", id="1", tags=tags, collapsed=at), _cell("b", id="2", tags=["x"]), **kernel)
        for at, (tags, kernel) in enumerate(zip((["x"], ["mine", "x"], None), kernels))
    )
    first.cells[1]["metadata"]["tags"] = ["same"]
    second.cells[1]["metadata"]["tags"] = ["same"]
    done = _merge(base, first, second)
    assert done.kept == (Kept("kernel", "julia-1.9", "ir"), Kept("tags", "mine, x", "none", "1"))
    assert done.book.kernel_name == "julia-1.9" and done.book.cells[0]["metadata"]["tags"] == ["mine", "x"]
    assert _merge(base, first, base).kept == _merge(base, first, first).kept == ()


def test_the_other_side_is_taken_and_given_back():
    base = _book(_cell("a", id="1", tags=["x"]), language_info={"name": "python"})
    first, second = _book(_cell("a", id="1", tags=["mine"]), mine=1), _book(_cell("a", id="1"))
    first.data["metadata"] |= {"kernelspec": {"name": "own"}, "language_info": {"name": "python"}}
    second.data["metadata"] |= {"kernelspec": {"name": "ir"}, "language_info": {"name": "R"}}
    done = _merge(base, first, second)
    book, before = done.book, copy.deepcopy(done.book.data)
    assert [kept.what for kept in done.kept] == ["kernel", "tags"] and [side_taken(book, kept) for kept in done.kept] == [0, 0]
    for kept in done.kept:
        take_side(book, kept, 1)
    assert (book.kernel_name, book.language) == ("ir", "r") and "tags" not in book.cells[0]["metadata"] and book.data["metadata"]["mine"] == 1
    assert [side_taken(book, kept) for kept in done.kept] == [1, 1]
    for kept in done.kept:
        take_side(book, kept, 0)
    assert book.data == before
    book.data["metadata"]["kernelspec"] = {"name": "chosen since"}
    book.cells.clear()
    assert [side_taken(book, kept) for kept in done.kept] == [None, None]


def test_what_a_notebook_says_of_itself_is_cut_to_a_line():
    base, first, second = (_book(_cell("a", id="1", slide=slide)) for slide in ({}, {"a": 1}, "x\n" * 200))
    [kept] = _merge(base, first, second).kept
    assert (kept.what, kept.first) == ("slide", '{"a": 1}') and len(kept.second) < 70 and "\n" not in kept.second


def test_a_cell_moved_here_and_changed_there_is_both():
    base = _book(_cell("a", id="1"), _cell("b", id="2"), _cell("c", id="3"))
    moved, changed = _book(_cell("b", id="2"), _cell("c", id="3"), _cell("a", id="1")), _book(_cell("a2", id="1", out="new"), _cell("b", id="2"), _cell("c", id="3"))
    for first, second in ((moved, changed), (changed, moved)):
        done = _merge(base, first, second)
        assert (_sources(done), done.conflicts, done.moved) == (["b", "c", "a2"], 0, 1)
        assert nb.outputs_of(done.book.cells[2])


def test_a_cell_both_moved_is_there_once_where_the_first_put_it():
    base = _book(*(_cell(each, id=each) for each in "abcd"))
    first, second = (_book(*(_cell(each, id=each) for each in order)) for order in ("bcad", "bcda"))
    done = _merge(base, first, second)
    assert (_sources(done), done.conflicts, done.moved) == (["b", "c", "a", "d"], 0, 1)


def test_a_cell_moved_and_changed_on_both_sides_has_the_conflict_where_it_was_put():
    base = _book(*(_cell(each, id=each) for each in "abc"))
    done = _merge(base, _book(_cell("b", id="b"), _cell("c", id="c"), _cell("a1", id="a")), _book(_cell("a2", id="a"), _cell("b", id="b"), _cell("c", id="c")))
    assert _sources(done) == ["b", "c", "<<<<<<< a\na1\n=======\na2\n>>>>>>> b"] and (done.conflicts, done.moved) == (1, 1)


def test_a_cell_moved_here_and_deleted_there():
    base = _book(*(_cell(each, id=each) for each in "abc"))
    deleted = _book(_cell("b", id="b"), _cell("c", id="c"))
    done = _merge(base, _book(_cell("b", id="b"), _cell("c", id="c"), _cell("a", id="a")), deleted)
    assert (_sources(done), done.conflicts, done.moved) == (["b", "c"], 0, 0)
    done = _merge(base, _book(_cell("b", id="b"), _cell("c", id="c"), _cell("a1", id="a")), deleted)
    assert _sources(done)[:2] == ["b", "c"] and done.conflicts == 1 and "a1" in _sources(done)[2]


def test_a_cell_of_an_older_notebook_without_a_name_has_its_tags_kept_as_told():
    base = _book(_cell("a", tags=["x"]))
    first = _book(_cell("a", tags=["mine"]))
    second = _book(_cell("a", tags=["theirs"]))
    done = _merge(base, first, second)
    [kept] = done.kept
    assert (kept.what, kept.first, kept.second) == ("tags", "mine", "theirs")
    assert kept.cell == done.book.cells[0]["id"]  # the name that _named gave the cell
    assert _merge(base, first, second).kept == done.kept  # the same name again: the note is found beside the cell
    assert side_taken(done.book, kept) == 0 and done.book.cells[0]["metadata"]["tags"] == ["mine"]
    take_side(done.book, kept, 1)
    assert done.book.cells[0]["metadata"]["tags"] == ["theirs"]


def test_a_cell_without_a_name_is_moved_by_its_text():
    base = _book(_cell("import os"), _cell("b"), _cell("c"), minor=4)
    done = _merge(base, _book(_cell("b"), _cell("c"), _cell("import os"), minor=4), _book(_cell("import os", out="1"), _cell("b"), _cell("c2"), minor=4))
    assert (_sources(done), done.conflicts, done.moved) == (["b", "c2", "import os"], 0, 1)
