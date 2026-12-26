"""A Jupyter notebook file (nbformat 4): read, changed cell by cell and written back as it was written."""

from __future__ import annotations

import base64
import itertools
import json
import re
import uuid
from dataclasses import dataclass
from typing import NamedTuple

from candide.core.pasted_pictures import ENDINGS

MOST_BYTES = 50_000_000
KINDS = ("code", "markdown", "raw")
_ESCAPED = re.compile(r"(?<!\\)(?:\\\\)*\\u(?!00[0-7])")  # below 0080 a control character: always escaped


def is_notebook(path: str) -> bool:
    """By its name."""
    return path.lower().endswith(".ipynb")


class NotANotebook(ValueError):
    """Says why, for the user."""


class Style(NamedTuple):
    """How the file is written."""

    indent: str | None = " "
    tight: bool = False  # without an indent: no space after a colon or a comma
    escaped: bool = False  # letters outside ASCII as \\u
    newline: str = "\n"
    end: str = "\n"


@dataclass
class Notebook:
    """`data` is the file's own JSON. A cell is one of its dicts; what is in a cell is replaced, never changed in place,
    so that `frozen` can be written by another thread."""

    data: dict
    style: Style = Style()

    @property
    def cells(self) -> list[dict]:
        return self.data["cells"]

    @property
    def language(self) -> str:
        metadata = self.data.get("metadata", {})
        for name, key in (("language_info", "name"), ("kernelspec", "language")):
            told = metadata.get(name)
            if isinstance(told, dict) and isinstance(told.get(key), str):
                return told[key].lower()
        return "python"

    @property
    def kernel_name(self) -> str:
        told = self.data.get("metadata", {}).get("kernelspec")
        return told["name"] if isinstance(told, dict) and isinstance(told.get("name"), str) else ""

    def set_kernel(self, name: str, title: str, language: str) -> None:
        spec = {"display_name": title, "language": language, "name": name}
        about = {} if language == self.language else {"language_info": {"name": language}}
        self.data = {**self.data, "metadata": {**self.data.get("metadata", {}), "kernelspec": spec, **about}}

    def index(self, cell: dict) -> int | None:
        """By identity: two cells may hold the same."""
        return next((at for at, each in enumerate(self.cells) if each is cell), None)

    def frozen(self) -> Notebook:
        return Notebook({**self.data, "cells": [dict(cell) for cell in self.cells]}, self.style)


def read(data: bytes) -> Notebook:
    """An empty file is a new notebook."""
    if not data.strip():
        return empty()
    try:
        text = data.decode("utf-8")
        found = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise NotANotebook(f"it is not JSON: {error}") from error
    _check(found)
    return Notebook(found, _style_of(text))


def _check(found: object) -> None:
    if not isinstance(found, dict) or "nbformat" not in found:
        raise NotANotebook("it is not a notebook")
    if found["nbformat"] != 4:
        raise NotANotebook(f"its format is {str(found['nbformat'])[:20]}, not 4: Jupyter can convert it")
    if not isinstance(found.get("metadata", {}), dict):
        raise NotANotebook("its metadata is not an object")
    if not isinstance(found.get("cells"), list) or not all(map(_is_cell, found["cells"])):
        raise NotANotebook("its cells cannot be read")


def _is_cell(cell: object) -> bool:
    if not isinstance(cell, dict) or not isinstance(cell.get("cell_type"), str) or not _is_text(cell.get("source")):
        return False
    outputs = cell.get("outputs", [])
    return isinstance(outputs, list) and all(isinstance(each, dict) for each in outputs)


def _is_text(value: object) -> bool:
    return isinstance(value, str) or (isinstance(value, list) and all(isinstance(line, str) for line in value))


def _style_of(text: str) -> Style:
    indent = re.match(r"\s*\{\r?\n([ \t]+)", text)
    return Style(
        indent.group(1) if indent else None,
        re.match(r'\s*\{"[^"]*":\S', text) is not None,
        _ESCAPED.search(text) is not None,
        "\r\n" if "\r\n" in text else "\n",  # inside a string a line end is written \n
        text[len(text.rstrip()) :].replace("\r\n", "\n"),
    )


def write(notebook: Notebook) -> bytes:
    """simplify: a number is written as Python writes it (1e-05 for 0.00001), as Jupyter does; another program's own way
    of writing one changes that line."""
    style = notebook.style
    return (_dumped(notebook.data, style) + style.end).replace("\n", style.newline).encode("utf-8", "surrogatepass")


def written_cell(cell: dict, style: Style) -> str:
    """As it is in the file, from its first character to its last."""
    return _dumped(cell, style).replace("\n", f"\n{(style.indent or '') * 2}").replace("\n", style.newline)


def _dumped(value: dict, style: Style) -> str:
    separators = (",", ":") if style.tight else (",", ": ") if style.indent is not None else (", ", ": ")
    return json.dumps(value, ensure_ascii=style.escaped, indent=style.indent, separators=separators)


def place_of(text: str, line: int) -> tuple[int, int | None] | None:
    """The cell a line of the file is in, and the line of its source; None for the line when it is not in it. It goes by the
    order Jupyter writes a cell in (`cell_type` first, `source` last), each on a line of its own; None for another file."""
    cell, source = -1, None
    for at, words in enumerate(text.splitlines()[: line + 1]):
        key = words.lstrip()
        if key.startswith('"cell_type":'):
            cell, source = cell + 1, None
        elif key.startswith('"source":'):
            source = at if key.rstrip().endswith("[") else None
    return None if cell < 0 else (cell, line - source - 1 if source is not None and line > source else None)


def text_of(value: object) -> str:
    """A source or an output's text: one string, or a list of lines."""
    return value if isinstance(value, str) else "".join(value) if _is_text(value) else ""


def lines_of(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def source_of(cell: dict) -> str:
    return text_of(cell["source"])


def attach(cell: dict, mime: str, data: bytes) -> str:
    """Keeps a picture in a text cell, as Jupyter does; its name there."""
    kept = cell.get("attachments")
    if not isinstance(kept, dict):
        kept = cell["attachments"] = {}
    name = next(name for number in itertools.count(1) if (name := f"picture-{number}{ENDINGS[mime]}") not in kept)
    kept[name] = {mime: base64.b64encode(data).decode()}
    return name


def set_source(cell: dict, text: str) -> None:
    if text != source_of(cell):
        cell["source"] = text if isinstance(cell["source"], str) else lines_of(text)


def outputs_of(cell: dict) -> list[dict]:
    return cell.get("outputs", []) if cell["cell_type"] == "code" else []


def new_cell(notebook: Notebook, kind: str = "code", source: str = "") -> dict:
    """In Jupyter's order. Not in the notebook yet."""
    minor = notebook.data.get("nbformat_minor")
    named = {"id": uuid.uuid4().hex[:8]} if isinstance(minor, int) and minor >= 5 else {}
    if kind != "code":
        return {"cell_type": kind, **named, "metadata": {}, "source": lines_of(source)}
    return {"cell_type": kind, "execution_count": None, **named, "metadata": {}, "outputs": [], "source": lines_of(source)}


def of_kind(cell: dict, kind: str) -> dict:
    """The cell as one of another kind, its results left out: what is not code has none."""
    kept = {key: value for key, value in cell.items() if key not in ("execution_count", "outputs")}
    ran = {"execution_count": None, "outputs": []} if kind == "code" else {}
    return dict(sorted({**kept, **ran, "cell_type": kind}.items()))


def empty() -> Notebook:
    """As Jupyter makes a new one, for the project's Python."""
    kernel = {"display_name": "Python 3 (ipykernel)", "language": "python", "name": "python3"}
    book = Notebook({"cells": [], "metadata": {"kernelspec": kernel, "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5})
    book.cells.append(new_cell(book))
    return book
