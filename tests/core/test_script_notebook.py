from candide.core import notebook as nb
from candide.core.script_cells import pieces
from candide.core.script_notebook import as_notebook, as_script

SCRIPT = '''\
"""The wind."""
import math

# %% Plot
# %matplotlib inline
plot(1)

# %% [markdown]
# # Results
#
# They are *good*.

# %%
2 + 2
'''


def _cells(book):
    return [(cell["cell_type"], nb.source_of(cell)) for cell in book.cells]


def test_a_script_becomes_a_notebook_with_its_results():
    found = pieces(SCRIPT)
    ran = {3: {"cell_type": "code", "source": "", "execution_count": 7, "outputs": [{"output_type": "stream", "name": "stdout", "text": "4"}]}}
    book = as_notebook(found, ran)
    assert _cells(book) == [
        ("code", '"""The wind."""\nimport math'),
        ("markdown", "## Plot"),
        ("code", "%matplotlib inline\nplot(1)"),
        ("markdown", "# Results\n\nThey are *good*."),
        ("code", "2 + 2"),
    ]
    assert [cell.get("execution_count") for cell in book.cells if cell["cell_type"] == "code"] == [None, None, 7]
    assert nb.outputs_of(book.cells[-1])[0]["text"] == "4"
    assert _cells(nb.read(nb.write(book))) == _cells(book)


def test_a_text_written_as_a_long_string():
    assert _cells(as_notebook(pieces('# %% [markdown]\n"""\n# Title\ntext\n"""\n'), {})) == [("markdown", "# Title\ntext")]


def test_a_notebook_becomes_a_script_that_python_reads_and_comes_back():
    book = nb.empty()
    book.cells[:] = [
        nb.new_cell(book, "markdown", "# Title\n\nText"),
        nb.new_cell(book, "code", "%matplotlib inline\n!ls\nx = 3 % 2"),
        nb.new_cell(book, "code", "%%bash\necho a"),
        nb.new_cell(book, "code", ""),
    ]
    text = as_script(book)
    assert text == "# %% [markdown]\n# # Title\n#\n# Text\n\n# %%\n# %matplotlib inline\n# !ls\nx = 3 % 2\n\n# %%\nget_ipython().run_cell_magic('bash', '', 'echo a')\n\n# %%\n"
    compile(text, "a.py", "exec")
    assert [kind for kind, _ in _cells(as_notebook(pieces(text), {}))] == ["markdown", "code", "code"]
    assert _cells(as_notebook(pieces(text), {}))[0] == ("markdown", "# Title\n\nText")
    assert _cells(as_notebook(pieces(text), {}))[1] == ("code", "%matplotlib inline\n!ls\nx = 3 % 2")


def test_a_text_of_others_never_becomes_code():
    book = nb.empty()
    book.cells[:] = [{"cell_type": "markdown", "metadata": {}, "source": "Text\rboom()\r\nboom()"}, {"cell_type": "x]\nboom()\n#", "metadata": {}, "source": "a"}]
    assert all(line.startswith("#") or not line for line in as_script(book).splitlines())
