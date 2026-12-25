import json

import pytest

from candide.core import notebook as nb
from candide.core.edits import apply_edits
from candide.core.code_model import TextEdit
from candide.core.location import Position, Range
from candide.core.notebook_places import NotebookPlaces, code_cells, in_json, range_in_file

SOURCES = ["import a\nrate = 1", "é = '𝄞\\n\"'; rate\n\n\trate", ""]


def _book():
    book = nb.empty()
    cells = [("markdown", "# rate"), ("code", SOURCES[0]), ("raw", "rate"), ("code", SOURCES[1]), ("code", SOURCES[2])]
    book.cells[:] = [nb.new_cell(book, kind, source) for kind, source in cells]
    return book


def _places(source, word):
    """As a server counts them."""
    for number, line in enumerate(source.split("\n")):
        if (at := line.find(word)) >= 0:
            column = len(line[:at].encode("utf-16-le")) // 2
            yield Range(Position(number, column), Position(number, column + len(word)))


@pytest.mark.parametrize("style", [nb.Style(), nb.Style(None), nb.Style(None, True, True), nb.Style("\t", newline="\r\n"), nb.Style(escaped=True)])
def test_a_place_in_a_cell_is_the_same_word_in_the_file(style):
    book = _book()
    text = nb.write(nb.Notebook(book.data, style)).decode().replace("\r\n", "\n")
    edits = [
        TextEdit("a.ipynb", range_in_file(text, strings, at), in_json('sp"eed'))
        for strings, source in zip(code_cells(text), SOURCES, strict=True) for at in _places(source, "rate")
    ]  # fmt: skip
    assert len(edits) == 3
    changed = nb.read(apply_edits(text, edits).encode())
    assert [nb.source_of(cell) for cell in changed.cells] == ["# rate", *(SOURCES[0].replace("rate", 'sp"eed'), "rate", SOURCES[1].replace("rate", 'sp"eed'), "")]


def test_a_source_in_one_string_and_the_end_of_a_cell():
    text = json.dumps({"metadata": {"source": ["x"]}, "cells": [{"source": "a\nbc", "cell_type": "code"}]})
    [strings] = code_cells(text)
    found = range_in_file(text, strings, Range(Position(1, 0), Position(1, 2)))
    assert text[found.start.character : found.end.character] == "bc"
    assert range_in_file(text, strings, Range(Position(1, 0), Position(1, 3))) is None
    assert range_in_file(text, strings, Range(Position(2, 0), Position(2, 0))) is None


@pytest.mark.parametrize("text", ["", "[]", "{", '{"cells": 3}', '{"cells": [1]}', '{"cells": [{"cell_type": "code", "source": [1]}]}'])
def test_what_is_no_notebook_has_no_places(tmp_path, text):
    (tmp_path / "a.ipynb").write_text(text)
    assert NotebookPlaces().in_file(tmp_path / "a.ipynb", 0, Range(Position(0, 0), Position(0, 0))) is None


def test_a_file_written_again_is_read_again(tmp_path):
    file, places, at = tmp_path / "a.ipynb", NotebookPlaces(), Range(Position(0, 0), Position(0, 1))
    book = _book()
    file.write_bytes(nb.write(book))
    first = places.in_file(file, 0, at)
    book.cells.insert(0, nb.new_cell(book, "code", "new"))
    file.write_bytes(nb.write(book))
    assert places.in_file(file, 1, at).start.line > first.start.line
    file.unlink()
    assert places.in_file(file, 0, at) is None
