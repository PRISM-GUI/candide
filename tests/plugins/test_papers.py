"""LaTeX papers made from the window's Run File; tectonic is a fake one, which copies a PDF."""

import gzip
import os
import shutil
import sys

import pytest
from conftest import write_program
from pdf_help import small_pdf

from candide.core.trust import Trust
from candide.plugins import papers, run
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake program is a script")

TECTONIC = """import pathlib, shutil, sys
paper = pathlib.Path(sys.argv[-1])
here = pathlib.Path(__file__).parent
if "\\\\nosuch" in "".join(each.read_text() for each in pathlib.Path().rglob("*.tex")):
    print("error: parts/method:2: Undefined control sequence")
    sys.exit(1)
shutil.copy(here / "made.pdf", paper.with_suffix(".pdf"))
shutil.copy(here / "made.synctex.gz", paper.with_suffix(".synctex.gz"))
print(f"note: Writing `{paper.with_suffix('.pdf')}` (1 KiB)")
"""
PAPER = "\\documentclass{article}\n\\begin{document}\nHello waves\n\\input{parts/method}\n\\end{document}\n"
P = 65781  # TeX's units in a point of a PDF, nearly
SYNC = f"""SyncTeX Version:1
Input:1:./paper.tex
Input:2:./parts/method.tex
Output:pdf
Content:
{{1
(1,3:{20 * P},{50 * P}:{100 * P},{15 * P},{4 * P}
x1,3:{30 * P},{50 * P}
)
}}1
{{2
(2,1:{20 * P},{50 * P}:{100 * P},{15 * P},{4 * P}
x2,1:{30 * P},{50 * P}
)
}}2
"""


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "tectonic", TECTONIC)
    (bin / "made.pdf").write_bytes(small_pdf())
    (bin / "made.synctex.gz").write_bytes(gzip.compress(SYNC.encode()))
    monkeypatch.setenv("PATH", f"{bin}{os.pathsep}{os.path.dirname(shutil.which('git'))}")
    return bin


def written(tmp_path, trusted=True):
    root = tmp_path / "project"
    (root / "parts").mkdir(parents=True)
    (root / "paper.tex").write_text(PAPER)
    (root / "parts/method.tex").write_text("A coil.\nMore.\n")
    if trusted:
        Trust().trust(root)
    return root


@pytest.fixture
def core(tmp_path, tools):
    core = new_core(written(tmp_path))
    run.activate(core)
    papers.activate(core)
    yield core
    core.close()


def _problems(core):
    return core.facts.query("select path, start_line, message from facts where kind = 'diagnostic' and source = 'latex'")


def test_a_part_makes_its_paper_and_what_is_wrong_goes_to_the_problems(core):
    made = []
    core.papers.observe(made.append)
    root = core.workspace.root
    assert core.commands.run("run.file", path="parts/method.tex") == "paper.pdf is made"
    assert (root / "paper.pdf").is_file() and made == [papers.Made("parts/method.tex", "paper.tex", "paper.pdf", True)]
    assert core.papers.pdfs_of(["parts/method.tex"]) == {"parts/method.tex": "paper.pdf"}
    (root / "parts/method.tex").write_text("A coil.\n\\nosuch\n")
    assert core.commands.run("run.again") == "paper.tex: 1 error"
    assert [tuple(each.values()) for each in _problems(core)] == [("parts/method.tex", 1, "Undefined control sequence")]
    (root / "parts/method.tex").write_text("A coil.\n")
    core.commands.run("run.again")
    assert _problems(core) == []


def test_what_keeps_a_paper_from_being_made_is_said(core, tools):
    root = core.workspace.root
    (root / "other.tex").write_text("\\documentclass{book}")
    (root / "lost.tex").write_text("x")
    assert "% !TeX root" in core.commands.run("latex.build", path="lost.tex")
    (tools / "tectonic").unlink()
    assert "Set Up Tools" in core.commands.run("latex.build", path="paper.tex")
    (check,) = core.papers._tool_checks()
    assert check.missing and check.fix is not None


def test_a_folder_that_is_not_trusted_makes_nothing(tmp_path, tools):
    core = new_core(written(tmp_path, trusted=False))
    run.activate(core)
    papers.activate(core)
    try:
        assert "trust it first" in core.commands.run("latex.build", path="paper.tex")
        assert not (core.workspace.root / "paper.pdf").exists()
    finally:
        core.close()


def test_an_agent_reads_a_pdf(core):
    pytest.importorskip("pypdfium2")
    core.commands.run("latex.build", path="paper.tex")
    said = core.commands.run("pdf.text", path="paper.pdf", first=2)
    assert said.startswith("Pages 2 to 2 of 2") and "More waves" in said and "Hello" not in said
    with pytest.raises(Exception, match="no file of the project"):
        core.commands.run("pdf.text", path="../bin/made.pdf")


ELSEWHERE = """import pathlib, shutil
out = pathlib.Path("build")
if out.is_dir():
    print("Nothing to do")
else:
    out.mkdir()
    shutil.copy(pathlib.Path(__file__).parent / "made.pdf", out / "paper.pdf")
    print("Output written on build/paper.pdf (2 pages, 1000 bytes).")
"""


def test_a_paper_made_in_another_folder_keeps_its_pdf_when_nothing_is_to_do(core, tools):
    write_program(tools, "latexmk", ELSEWHERE)
    for _ in range(2):
        assert core.commands.run("run.file", path="paper.tex") == "build/paper.pdf is made"
        assert core.papers.pdfs_of(["paper.tex"]) == {"paper.tex": "build/paper.pdf"}


def test_a_paper_whose_pdf_is_nowhere_says_so(core, tools):
    write_program(tools, "latexmk", "print('All done')")
    assert "PDF was not found" in core.commands.run("run.file", path="paper.tex")
