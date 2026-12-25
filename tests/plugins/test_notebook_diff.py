from candide.core import notebook as nb
from candide.plugins.notebook_diff import notebook_diff


def _book(*cells, result=None):
    book = nb.empty()
    book.cells[:] = [nb.new_cell(book, kind, source) for kind, source in cells]
    if result:
        book.cells[-1]["outputs"] = [{"name": "stdout", "output_type": "stream", "text": [result]}]
    return nb.write(book).decode()


def test_a_change_is_said_by_cells():
    old, new = _book(("markdown", "# T"), ("code", "a = 1")), _book(("markdown", "# T"), ("code", "a = 2\nb"))
    said = notebook_diff("n.ipynb", old, new)
    assert said.startswith("--- a/n.ipynb\n+++ b/n.ipynb\n@@") and "\n-a = 1\n+a = 2\n+b\n" in said and "\n # T\n" in said
    assert "cell_type" not in said and notebook_diff("n.ipynb", None, new).startswith("--- /dev/null\n")


def test_results_alone_are_said_and_no_change_is_none():
    old = _book(("code", "a"))
    assert "only the results" in notebook_diff("n.ipynb", old, _book(("code", "a"), result="1\n"))
    assert notebook_diff("n.ipynb", old, old) == ""


def test_results_that_changed_with_the_code_are_said_too():
    old = _book(("code", "a"), result="1\n")
    said = notebook_diff("n.ipynb", old, _book(("code", "b"), result="<script>\n"))
    assert said.startswith("n.ipynb: results, or") and "\n-a\n+b\n" in said
    assert "results" not in notebook_diff("n.ipynb", old, _book(("code", "b"), result="1\n"))
    assert notebook_diff("n.ipynb", None, old).startswith("n.ipynb: results, or")


def test_what_is_no_notebook_is_left_to_git():
    assert notebook_diff("n.ipynb", "{", _book()) is None and notebook_diff("n.ipynb", _book(), None) is None


def test_a_cell_that_was_moved_is_said():
    old, new = _book(("markdown", "# T"), ("code", "a = 1"), ("code", "b")), _book(("code", "a = 1"), ("code", "b"), ("markdown", "# T"))
    said = notebook_diff("n.ipynb", old, new)
    assert "\n-# %% [markdown], moved to cell 3\n-# T\n" in said and "\n+# %% [markdown], moved from cell 1\n+# T\n" in said
