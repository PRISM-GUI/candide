import gzip
import pathlib

import pytest

from candide.core import synctex
from candide.core.latex import Wrong, command, paper_of, pdf_of, wrongs
from candide.core.synctex import SyncError

MAIN = "\\documentclass{article}\n\\begin{document}\n\\input{parts/method}\n\\end{document}\n"


def test_the_paper_of_a_part_is_the_file_that_holds_it():
    texts = {
        "paper.tex": MAIN, "parts/method.tex": "\\input{parts/deep}", "parts/deep.tex": "x", "other.tex": "\\documentclass{book} \\bibliography{refs}",
        "lost.tex": "y", "commented.tex": "%\\documentclass{article}\n% \\input{lost}", "told.tex": "% !TeX root = parts/../paper\nz",
    }
    assert paper_of("paper.tex", texts) == "paper.tex"
    assert paper_of("parts/method.tex", texts) == paper_of("parts/deep.tex", texts) == "paper.tex"
    assert paper_of("told.tex", texts) == "paper.tex"
    assert paper_of("refs.bib", texts) == "other.tex"
    assert paper_of("lost.tex", texts) is None  # two papers, of neither
    assert paper_of("lost.tex", {"paper.tex": MAIN, "lost.tex": "y"}) == "paper.tex"


def test_a_root_out_of_the_project_is_no_paper():
    assert paper_of("a.tex", {"a.tex": "% !TeX root = ../../etc/b.tex"}) is None
    assert paper_of("a.tex", {"a.tex": "% !TeX root = ../../etc/b.tex", "etc/b.tex": "\\documentclass{article}"}) is None


@pytest.mark.parametrize(
    "text, beside, how",
    [
        ("", [], ["-pdf"]),
        ("% !TeX program = xelatex\n", [], ["-pdfxe"]),
        ("% !TEX TS-program = lualatex\n", [], ["-pdflua"]),
        ("\\usepackage[no-math]{fontspec}", [], ["-pdflua"]),
        ("%\\usepackage{fontspec}", [], ["-pdf"]),
        ("% !TeX program = xelatex\n", ["latexmkrc"], []),
    ],
)
def test_latexmk_is_told_the_engine_unless_the_project_says(text, beside, how):
    assert command("/usr/bin/latexmk", "a.tex", text, beside) == ["/usr/bin/latexmk", *how, "-synctex=1", "-interaction=nonstopmode", "-file-line-error", "a.tex"]


def test_a_file_named_as_an_option_is_none():
    assert command("tectonic", "-e.tex", "", [])[-1] == "./-e.tex"


def test_errors_are_read_from_both_programs():
    lines = ["(./paper.tex", "./parts/a.tex:6: Undefined control sequence.", "./parts/a.tex:6: Undefined control sequence.", "error: parts/a:9: Missing $ inserted", "warning: paper.tex:3: Overfull", "Package: x 2020:12: no"]
    assert wrongs(lines, {"parts/a.tex", "paper.tex"}) == [
        Wrong("parts/a.tex", 5, "Undefined control sequence."), Wrong("parts/a.tex", 8, "Missing $ inserted"), Wrong("paper.tex", 2, "Overfull", "warning"),
    ]


def test_where_the_pdf_was_written():
    def printed(text):
        """A path the program printed, made as this system writes one: its parts end as it ends them."""
        return str(pathlib.PurePath(text))

    assert pdf_of(["Output written on out/a.pdf (3 pages, 100 bytes)."], "a.tex") == printed("out/a.pdf")
    assert pdf_of(["note: Writing `a.log` (3 KiB)", "note: Writing `a.pdf` (3 KiB)"], "b.tex") == "a.pdf"
    assert pdf_of([], "a.tex") == "a.pdf"
    assert pdf_of(["Output written on build/a.xdv (2 pages, 100 bytes)."], "a.tex") == printed("build/a.pdf")
    assert pdf_of(["Latexmk: All targets (build/a.pdf) are up-to-date"], "a.tex") == printed("build/a.pdf")


# One page: a title of line 1, then a paragraph of lines 3 and 4 in two lines of print; all is in TeX's units, 65536 a point.
P = 65536
SYNC = f"""SyncTeX Version:1
Input:1:./paper.tex
Output:pdf
Magnification:1000
Unit:1
X Offset:0
Y Offset:0
Content:
!100
{{1
[1,9:0,{700 * P}:{500 * P},{700 * P},0
(1,1:{100 * P},{100 * P}:{300 * P},{10 * P},{2 * P}
x1,1:{150 * P},{100 * P}
)
(1,4:{100 * P},{140 * P}:{300 * P},{10 * P},{2 * P}
x1,3:{150 * P},{140 * P}
g1,4:{400 * P},{140 * P}
)
(1,4:{100 * P},{152 * P}:{300 * P},{10 * P},{2 * P}
x1,4:{150 * P},{152 * P}
)
]
}}1
Postamble:
"""


@pytest.fixture
def paper(tmp_path):
    (tmp_path / "paper.synctex.gz").write_bytes(gzip.compress(SYNC.encode()))
    return tmp_path.resolve() / "paper.pdf"


def test_a_line_is_shown_where_it_is_printed(paper):
    sync, source = synctex.read(paper), str(paper.with_suffix(".tex"))
    scale = 72 / 72.27
    (title,) = sync.places(source, 0)
    assert title.page == 0 and title.y == pytest.approx(90 * scale) and title.height == pytest.approx(12 * scale)
    assert [round(each.y / scale) for each in sync.places(source, 2)] == [130]
    assert [round(each.y / scale) for each in sync.places(source, 3)] == [142]  # not the line before, only filled by it
    assert sync.places(source, 1) == sync.places(source, 2)  # an empty line: the next that shows something
    assert sync.places(source, 99) == sync.places(source, 3)
    assert sync.places("/elsewhere.tex", 0) == []


def test_the_foot_of_the_page_before_is_not_the_line(tmp_path):
    foot = f"{{1\n(1,3:0,{700 * P}:{400 * P},{10 * P},0\nx1,3:{200 * P},{700 * P}\n)\n}}1\n"
    line = f"{{2\n(1,3:0,{90 * P}:{400 * P},{10 * P},0\nx1,3:{10 * P},{90 * P}\ng1,3:{20 * P},{90 * P}\nx1,3:{30 * P},{90 * P}\n)\n}}2\n"
    sync = synctex.parsed(f"SyncTeX Version:1\nInput:1:a.tex\nContent:\n{foot}{line}".encode(), tmp_path)
    assert [each.page for each in sync.places(str(tmp_path / "a.tex"), 2)] == [1]


def test_a_place_leads_back_to_its_line(paper):
    sync, source = synctex.read(paper), str(paper.with_suffix(".tex"))
    assert sync.line_at(0, 150, 95) == (source, 0)
    assert sync.line_at(0, 150, 150) == (source, 3)
    assert sync.line_at(0, 5, 300) == (source, 3)  # below all
    assert sync.line_at(3, 5, 5) is None


def test_without_what_tells_the_lines_it_says_so(tmp_path):
    with pytest.raises(SyncError, match="SyncTeX"):
        synctex.read(tmp_path / "a.pdf")
    (tmp_path / "a.synctex.gz").write_bytes(gzip.compress(SYNC.encode())[:60])
    with pytest.raises(SyncError, match="cut"):
        synctex.read(tmp_path / "a.pdf")
