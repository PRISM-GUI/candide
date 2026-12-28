import time

from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range
from candide.core.outline import at_line, headings, outline, sections, titles


def _symbol(name, kind, first, last, column=0):
    at = Position(first, column)
    return Symbol(name, kind, Location("a.py", Range(at, at)), extent=Range(at, Position(last, 80)))


def _tree(entries):
    return [(entry.symbol.name, None if entry.parent is None else entries[entry.parent].symbol.name) for entry in entries]


def test_what_holds_what_and_no_variable_of_a_function():
    symbols = [
        _symbol("Shape", "class", 0, 9), _symbol("area", "method", 1, 4, 4), _symbol("side", "variable", 2, 2, 8),
        _symbol("helper", "function", 3, 4, 8), _symbol("name", "field", 5, 5, 4), _symbol("main", "function", 11, 20), _symbol("LIMIT", "constant", 22, 22),
    ]
    entries = outline(reversed(symbols))
    assert _tree(entries) == [("Shape", None), ("area", "Shape"), ("helper", "area"), ("name", "Shape"), ("main", None), ("LIMIT", None)]
    assert [at_line(entries, line) for line in (0, 2, 3, 5, 9, 10, 15, 30)] == [0, 1, 2, 3, 0, None, 4, None]


def test_symbols_without_an_extent_are_a_list():
    symbols = [Symbol(name, "function", Location("a.c", Range(Position(line, 5), Position(line, 9)))) for name, line in (("b", 4), ("a", 1))]
    assert _tree(outline(symbols)) == [("a", None), ("b", None)]


def test_a_heading_line_of_a_hundred_thousand_blanks_takes_no_time():
    begun = time.process_time()
    for blanks in (" " * 100_000, " #" * 50_000, "#" * 100_000):
        assert len(headings("a.md", "# a" + blanks + "x")) == 1
    assert time.process_time() - begun < 1


def test_the_headings_of_a_page():
    text = "# One\ntext\n## Two ## \n```\n# no\n~~~\n```\n### Three\n## Four\n#hash\n# Five#\n#\n## ##\n"
    entries = outline(headings("a.md", text))
    assert _tree(entries) == [("One", None), ("Two", "One"), ("Three", "Two"), ("Four", "One"), ("Five#", None)]
    assert entries[at_line(entries, 7)].symbol.name == "Three" and entries[at_line(entries, 1)].symbol.name == "One"


def test_a_heading_with_a_letter_outside_the_plane_is_as_long_as_the_server_counts_it():
    found = headings("a.md", "# a😀")
    assert (found[0].location.range.end.character, found[0].extent.end.character) == (5, 6)


def test_a_fence_line_with_more_after_its_marks_does_not_close_it():
    text = "```\n```python\n# no\n```\n# yes\n"
    assert [entry.symbol.name for entry in outline(headings("a.md", text))] == ["yes"]


def test_the_sections_of_a_paper():
    text = "\n".join([
        r"\documentclass{article}", r"\section{The \emph{solar} wind} % why", "text", r"  \subsection[Short]{A long title}", r"% \section{no}", r"\begin{verbatim}", r"\section{no}", r"\end{verbatim}",
        r"\section*{A brace \} in it}", r"\subsection{}", r"\sectionmark{no}", r"\chapter{Last",
    ])
    entries = outline(sections("a.tex", text))
    assert _tree(entries) == [
        (r"The \emph{solar} wind", None), ("A long title", r"The \emph{solar} wind"), (r"A brace \} in it", None), ("subsection", r"A brace \} in it"), ("Last", None)
    ]
    assert entries[at_line(entries, 6)].symbol.name == "A long title"


def test_the_titles_of_a_restructuredtext_page():
    text = (
        "====\nTop\n====\n\nOne\n===\n\nwords\nmore\n\nA\n-\n\n::\n\n  Not\n  ---\n\n----\n\nB\n---\n"
        "\n=====  ==\nname   x\n=====  ==\n\nTwo words\n=========\n"
    )
    entries = outline(titles("a.rst", text))
    assert _tree(entries) == [("Top", None), ("One", "Top"), ("A", "One"), ("B", "One"), ("Two words", "Top")]
    assert [entry.symbol.location.range.start.line for entry in entries] == [1, 4, 10, 20, 27]
    assert titles("a.rst", "") == [] == titles("a.rst", "---\n---\n")
