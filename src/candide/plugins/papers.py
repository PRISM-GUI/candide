"""LaTeX papers made into PDF files, and what PDF files say, for agents."""

from __future__ import annotations

import os
import pathlib
from collections.abc import Callable, Iterable
from typing import NamedTuple

from candide.core import latex, pdf_file, programs, setup
from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.files import is_own_file
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.plugins.run import Program, exit_line

SOURCE = "latex"
_WHY = "Makes the PDF of a paper"
_NONE = "Neither latexmk nor tectonic is installed: File > Set Up Tools says how to get one"
_NO_PAPER = "Which paper is {} a part of? Write % !TeX root = main.tex at its top"
_MOST_PAGES = 20  # told to an agent at once


class Made(NamedTuple):
    asked: str  # the file it was made from
    paper: str
    pdf: str
    ok: bool


class PapersPlugin:
    def __init__(self, core: Core):
        self._core, self._root = core, core.workspace.root
        self._made: dict[str, str] = {}  # the PDF of each paper, as its last run said
        self._observers: list[Callable[[Made], None]] = []
        core.commands.command("latex.build", mutating=True)(self.build)
        core.commands.command("pdf.text")(self.text)
        core.tool_checks.append(self._tool_checks)
        core.makers["latex"] = self.build

    def observe(self, callback: Callable[[Made], None]) -> Callable[[], None]:
        """Told on the thread that made it."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def build(self, path: str) -> str:
        """Make the PDF of the LaTeX paper that `path`, a .tex or .bib file, is a part of. What is wrong goes to the problems."""
        if not Trust().trusts(self._root):  # latexmk runs what the folder's latexmkrc says
            return "Making a paper may run what the folder says: trust it first"
        if (program := self._program()) is None:
            return _NONE
        texts = self._texts()
        if (paper := latex.paper_of(path, texts)) is None:
            return _NO_PAPER.format(path)
        folder = self._root / pathlib.PurePosixPath(paper).parent
        argv = latex.command(program, pathlib.PurePosixPath(paper).name, texts.get(paper, ""), os.listdir(folder))
        finished = self._core.programs.run(Program(argv, folder, {"max_print_line": "1000"}))  # else TeX cuts its lines at 79 letters
        errors = self._tell_wrongs(finished.lines, folder, texts)
        beside = self._from_root(folder / latex.pdf_of(finished.lines, paper))
        pdf = beside if latex.written(finished.lines) else self._made.get(paper, beside)
        if ok := finished.exit_code == 0 and not finished.cancelled and is_own_file(self._root, pdf) and (self._root / pdf).is_file():
            self._made[paper] = pdf
        for told in list(self._observers):
            told(Made(path, paper, pdf, ok))
        if ok:
            return f"{pdf} is made"
        if finished.exit_code == 0 and not finished.cancelled:
            return f"{paper} is made, and its PDF was not found"
        return f"{paper}: {errors} {'error' if errors == 1 else 'errors'}" if errors else f"{paper}: {exit_line(finished)}"

    def pdfs_of(self, paths: Iterable[str]) -> dict[str, str]:
        """The PDF of the paper that each is a part of, made or not yet: its own when it is of none. Reads the papers."""
        texts = self._texts()
        papers = {path: latex.paper_of(path, texts) or path for path in paths}
        return {path: self._made.get(paper) or str(pathlib.PurePosixPath(paper).with_suffix(".pdf")) for path, paper in papers.items()}

    def text(self, path: str, first: int = 1, last: int | None = None) -> str:
        """What the pages `first` to `last`, from 1, of a PDF of the project say; at most 20 pages at once."""
        if not is_own_file(self._root, path):
            raise ValueError(f"{path} is no file of the project")
        count = len(pdf_file.contents(self._root / path).sizes)
        end = min(count, last or count, first + _MOST_PAGES - 1)
        return f"Pages {first} to {end} of {count}\n\n{pdf_file.text_of(self._root / path, range(max(0, first - 1), end))}"

    def _program(self) -> str | None:
        return next(filter(None, (programs.find(name, outside=[self._root]) for name in ("latexmk", "tectonic"))), None)

    def _texts(self) -> dict[str, str]:
        """As they are typed: a paper is saved before it is made."""
        files = [path for path in self._core.workspace.files() if path.endswith(".tex")]
        return {path: self._core.runner.read_text(self._root / path) or "" for path in files}

    def _tell_wrongs(self, lines: tuple[str, ...], folder: pathlib.Path, texts: dict[str, str]) -> int:
        ours = {os.path.relpath(self._root / path, folder).replace(os.sep, "/"): path for path in self._core.workspace.files() if path.endswith((".tex", ".sty", ".cls", ".bib", ".bbl"))}
        by_file: dict[str, list[Fact]] = {path: [] for path in texts}
        found = latex.wrongs(lines, ours)
        for wrong in found:
            at = Position(wrong.line, 0)
            data = {"severity": wrong.severity, "notes": [], "column": None}
            by_file.setdefault(ours[wrong.file], []).append(Fact("diagnostic", Location(ours[wrong.file], Range(at, at)), SOURCE, None, wrong.message, data=data))
        self._core.facts.replace_files(SOURCE, by_file)
        return sum(wrong.severity == "error" for wrong in found)

    def _from_root(self, path: pathlib.Path) -> str:
        return os.path.relpath(path, self._root).replace(os.sep, "/")

    def _tool_checks(self) -> list[setup.Check]:
        if not any(path.endswith(".tex") for path in self._core.workspace.files()):
            return []
        return [setup.Check("LaTeX", _WHY, self._program() or "", fix=setup.install("latexmk", setup.package_manager()))]


def activate(core: Core) -> None:
    core.papers = PapersPlugin(core)
