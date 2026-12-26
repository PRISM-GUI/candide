import time

import pytest

from candide.core.latex_names import Name, offered

TEXTS = {
    "paper.tex": "\\section{A}\\label{sec:a}\n\\begin{equation}\\label{eq:v} % \\label{no}\n\\begin{lstlisting}[label={lst:x}, caption=b]\n",
    "parts/method.tex": "",
    "refs.bib": '@article{sun2020,\n  author = {B},\n  title = {{The Sun} and us},\n}\n@comment{x, }\n@string(a = "b")\n@Book( wind , year=1999)\n',
    "fig/a.pdf": "", "a.py": "",
}


def _said(before, path="paper.tex"):
    return offered(path, before, TEXTS, TEXTS.get)


def test_labels_after_a_reference():
    assert _said(r"see \ref{") == ([Name("sec:a", "line 1"), Name("eq:v", "line 2"), Name("lst:x", "line 3")], 0)
    assert _said(r"\cref{sec:a, eq")[1] == 2 and _said(r"\eqref{é")[1] == 2


def test_keys_of_the_bibliography_with_their_titles():
    assert _said(r"\citep[see][p. 3]{su") == ([Name("sun2020", "The Sun and us"), Name("wind", "Book")], 2)


def test_files_as_the_command_wants_them():
    assert _said(r"\input{") == ([Name("parts/method")], 0) and _said(r"\bibliography{r")[0] == [Name("refs")]
    assert _said(r"\includegraphics[width=1cm]{", "parts/method.tex")[0] == [Name("../fig/a.pdf")]


@pytest.mark.parametrize("before", ["", "word", r"\section{", r"\ref{a} b", r"% \ref{", r"\ref", r"\preference{"])
def test_nothing_elsewhere(before):
    assert _said(before) == ([], 0)


def test_a_long_line_or_a_strange_bibliography_takes_no_time():
    begun = time.process_time()
    for text in ("\\label{" * 50_000, "@a{b," * 50_000, "@article{" + " " * 100_000, "title={" * 50_000):
        offered("a.tex", r"\ref{", ["b.tex"], lambda _path: text)
        offered("a.tex", r"\cite{", ["b.bib"], lambda _path: text)
    offered("a.tex", "\\ref{" * 20_000 + "[" * 50_000, [], lambda _path: None)
    assert time.process_time() - begun < 2
