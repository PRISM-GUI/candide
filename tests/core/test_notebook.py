import json

import pytest

from candide.core import notebook as nb

JUPYTER = """{
 "cells": [
  {
   "cell_type": "markdown",
   "id": "a1",
   "metadata": {},
   "source": [
    "# Été\\n",
    "two lines"
   ]
  },
  {
   "cell_type": "code",
   "execution_count": 2,
   "id": "b2",
   "metadata": {
    "tags": []
   },
   "outputs": [
    {
     "name": "stdout",
     "output_type": "stream",
     "text": [
      "\\u001b[31mred\\u001b[0m\\n"
     ]
    }
   ],
   "source": [
    "x = 1"
   ]
  }
 ],
 "metadata": {
  "kernelspec": {
   "display_name": "Python 3",
   "language": "python",
   "name": "python3"
  },
  "mine": {
   "z": 1.5,
   "a": 1e-05
  }
 },
 "nbformat": 4,
 "nbformat_minor": 5
}
"""


@pytest.mark.parametrize(
    "text",
    [
        JUPYTER,
        JUPYTER.rstrip("\n"),
        JUPYTER.replace("\n", "\r\n"),
        JUPYTER.replace("É", "\\u00c9").replace("é", "\\u00e9"),
        json.dumps(json.loads(JUPYTER), indent=2, ensure_ascii=False) + "\n",
        json.dumps(json.loads(JUPYTER), indent="\t") + "\n",
        json.dumps(json.loads(JUPYTER)),
        json.dumps(json.loads(JUPYTER), separators=(",", ":")),
        '{"cells":[],"nbformat":4,"nbformat_minor":2}',
        JUPYTER.replace("two lines", "C:\\\\\\\\user"),
    ],
)
def test_opened_and_saved_a_file_has_the_same_bytes(text):
    assert nb.write(nb.read(text.encode())).decode() == text


def test_an_edited_cell_changes_its_own_lines_only():
    book = nb.read(JUPYTER.encode())
    nb.set_source(book.cells[1], "x = 1\ny = 2")
    before, after = JUPYTER.splitlines(), nb.write(book).decode().splitlines()
    assert [line for line in after if line not in before] == ['    "x = 1\\n",', '    "y = 2"']
    assert len(after) == len(before) + 1


def test_a_source_kept_as_one_string_stays_so():
    book = nb.read(b'{"nbformat": 4, "cells": [{"cell_type": "raw", "source": "a"}]}')
    nb.set_source(book.cells[0], "a\nb")
    assert book.cells[0]["source"] == "a\nb"


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("<<<<<<< HEAD\n{", "not JSON"),
        ("[]", "not a notebook"),
        ('{"nbformat": 3, "worksheets": []}', "format is 3"),
        ('{"nbformat": 4, "cells": [{"cell_type": "code"}]}', "cells"),
        ('{"nbformat": 4, "cells": [{"cell_type": "code", "source": "", "outputs": [1]}]}', "cells"),
        ('{"nbformat": 4, "cells": 3}', "cells"),
        ('{"nbformat": 4, "cells": [], "metadata": 3}', "metadata"),
        ("[" * 100_000, "not JSON"),
        ("\udcff", "not JSON"),
    ],
)
def test_what_is_no_notebook_says_why(text, why):
    with pytest.raises(nb.NotANotebook, match=why):
        nb.read(text.encode("utf-8", "surrogateescape"))


def test_new_cells_are_as_jupyter_writes_them():
    book = nb.read(JUPYTER.encode())
    cell = nb.new_cell(book, "code", "a\nb")
    assert list(cell) == sorted(cell) and cell["source"] == ["a\n", "b"] and cell["outputs"] == [] and len(cell["id"]) == 8
    assert "outputs" not in nb.new_cell(book, "markdown")
    book.data["nbformat_minor"] = 4
    assert "id" not in nb.new_cell(book)


def test_a_cell_of_another_kind_keeps_its_id_and_loses_its_results():
    book = nb.read(JUPYTER.encode())
    as_text = nb.of_kind(book.cells[1], "markdown")
    assert as_text == {"cell_type": "markdown", "id": "b2", "metadata": {"tags": []}, "source": ["x = 1"]}
    assert nb.of_kind(as_text, "code")["outputs"] == []


def test_the_language_comes_from_the_metadata():
    book = nb.read(JUPYTER.encode())
    assert book.language == "python"
    book.data["metadata"] = {"kernelspec": {"language": "R"}}
    assert book.language == "r"
    book.data["metadata"] = {"language_info": 3}
    assert book.language == "python"


def test_a_frozen_copy_does_not_see_later_changes():
    book = nb.read(JUPYTER.encode())
    copy = book.frozen()
    nb.set_source(book.cells[1], "changed")
    book.cells.pop()
    assert nb.write(copy).decode() == JUPYTER


def test_a_frozen_copy_does_not_see_what_changes_inside_a_cell():
    book = nb.read(JUPYTER.encode())
    copy = book.frozen()
    book.cells[1]["metadata"]["tags"].append("x")
    assert nb.write(copy).decode() == JUPYTER


def test_an_empty_file_is_a_new_notebook():
    book = nb.read(b"\n")
    assert [cell["cell_type"] for cell in book.cells] == ["code"] and nb.read(nb.write(book)) == book


def test_a_line_of_the_file_is_in_a_cell_and_in_its_source():
    book = nb.empty()
    book.cells[:] = [nb.new_cell(book, "markdown", "# T\nwords"), nb.new_cell(book, "code", "x = 1\ny = 2"), nb.new_cell(book, "code", "")]
    book.cells[1]["outputs"] = [{"name": "stdout", "output_type": "stream", "text": ["here\n"]}]
    text = nb.write(book).decode()
    line = lambda words: next(at for at, each in enumerate(text.splitlines()) if words in each)
    assert [nb.place_of(text, line(words)) for words in ("# T", "words", "y = 2", "here")] == [(0, 0), (0, 1), (1, 1), (1, None)]
    assert nb.place_of(text, 0) is None and nb.place_of('{"cells": []}', 0) is None and nb.place_of(text, 10_000)[0] == 2
