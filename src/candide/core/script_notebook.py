"""A Python script with `# %%` lines as a notebook, and a notebook as such a script. Jupytext calls this the percent format, Spyder
and VS Code read it too: https://jupytext.readthedocs.io/en/latest/formats-scripts.html. No window here."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from candide.core import notebook as nb
from candide.core.script_cells import Piece, own_text

_QUOTES = ('"""', "'''")
_MAGIC = re.compile(r"^(?=[%!])", re.MULTILINE)
_MAGIC_ASIDE = re.compile(r"^# (?=%[a-z])", re.MULTILINE)


def as_notebook(pieces: Sequence[Piece], ran: Mapping[int, dict]) -> nb.Notebook:
    """`ran` holds the cells that ran, by the place of their piece: their results are taken. A title becomes a heading."""
    book = nb.empty()
    book.cells.clear()
    for at, piece in enumerate(pieces):
        if piece.title:
            book.cells.append(nb.new_cell(book, "markdown", f"## {piece.title}"))
        text = own_text(piece)
        if not text:
            continue
        cell = nb.new_cell(book, "code" if piece.is_code else "markdown", _MAGIC_ASIDE.sub("", text) if piece.is_code else _uncommented(text))
        if piece.is_code and at in ran:
            cell |= {"execution_count": ran[at].get("execution_count"), "outputs": nb.outputs_of(ran[at])}
        book.cells.append(cell)
    return book


def page_of(piece: Piece) -> str:
    """What a text piece says, under its title."""
    return "\n\n".join(filter(None, [f"## {piece.title}" if piece.title else "", _uncommented(own_text(piece))]))


def _uncommented(text: str) -> str:
    """Written as comments, or as one long string."""
    for quotes in _QUOTES:
        if text.startswith(quotes) and text.endswith(quotes) and len(text) >= 2 * len(quotes):
            return text[len(quotes) : -len(quotes)].strip("\n")
    return "\n".join(line[2:] if line.startswith("# ") else line.removeprefix("#") for line in text.split("\n"))


def as_script(book: nb.Notebook) -> str:
    """Without the results. What only IPython reads is put in comments, for Python to read the rest. A notebook of others cannot
    have a comment end sooner than it shows: every end of a line that Python knows is made one."""
    texts = ((cell["cell_type"], nb.source_of(cell).replace("\r\n", "\n").replace("\r", "\n").strip("\n")) for cell in book.cells)
    return "\n\n".join(_written(kind if kind in ("code", "markdown") else "raw", text) for kind, text in texts) + "\n"


def _written(kind: str, text: str) -> str:
    if kind == "code":
        return f"# %%\n{_called(text) if text.startswith('%%') else _MAGIC.sub('# ', text)}".rstrip()
    return f"# %% [{kind}]\n{_commented(text)}"


def _called(text: str) -> str:
    """A magic for a whole cell, as the call IPython makes of it: in a comment its line would begin a cell."""
    head, _, body = text.removeprefix("%%").partition("\n")
    name, _, options = head.partition(" ")
    return f"get_ipython().run_cell_magic({name!r}, {options.strip()!r}, {body!r})"


def _commented(text: str) -> str:
    return "\n".join(f"# {line}".rstrip() for line in text.split("\n"))
