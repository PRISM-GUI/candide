"""LaTeX papers: which file is the paper's own, what makes its PDF, and what was wrong."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import NamedTuple

_SAID = re.compile(r"^\s*%+\s*!\s*TeX\s+(?P<what>root|program|TS-program)\s*=\s*(?P<value>.+?)\s*$", re.IGNORECASE | re.MULTILINE)
_COMMENT = re.compile(r"(?<!\\)%.*")
_CLASS = re.compile(r"\\document(?:class|style)\b")
_PARTS = re.compile(r"\\(?:input|include|subfile|subfileinclude)\s*\{\s*([^}]+?)\s*\}")
_RULES = ("latexmkrc", ".latexmkrc")  # they say themselves how the paper is made
_ENGINES = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}
_SAID_AT = re.compile(r"^(?:(?P<severity>error|warning): )?(?P<file>[^\s:][^:]*):(?P<line>\d+): (?P<message>.+)$")
_WRITTEN = re.compile(r"Output written on (.+?\.(?:pdf|xdv))\b|Writing `(.+?\.pdf)[`']|All targets \((.+?\.pdf)\) are up-to-date")
_HEAD = 2000  # letters of a file where it says how it is made


class Wrong(NamedTuple):
    file: str
    line: int  # from 0
    message: str
    severity: str = "error"


def paper_of(path: str, texts: Mapping[str, str]) -> str | None:
    """The file with the \\documentclass that `path` is a part of, or is itself; `texts`: those of the project's .tex files."""
    if (said := _told(texts.get(path, ""), "root")) is not None:
        named = _joined(path, said if said.endswith(".tex") else f"{said}.tex")
        return named if named in texts else None
    papers = [each for each, text in texts.items() if _CLASS.search(_COMMENT.sub("", text))]
    if path in papers:
        return path
    of_it = [paper for paper in papers if path in _parts(paper, texts)]
    if path.endswith(".bib") and not of_it:
        of_it = [each for each in papers if pathlib.PurePosixPath(path).stem in texts[each]]
    return min(of_it, key=len, default=papers[0] if len(papers) == 1 else None)


def _parts(paper: str, texts: Mapping[str, str]) -> set[str]:
    """What it is made of, and what those are; LaTeX names them from the paper's folder, subfiles from their own."""
    found, left = set(), [paper]
    while left:
        one = left.pop()
        for name in _PARTS.findall(_COMMENT.sub("", texts.get(one, ""))):
            for part in {_joined(at, name if name.endswith(".tex") else f"{name}.tex") for at in (paper, one)}:
                if part in texts and part not in found:
                    found.add(part)
                    left.append(part)
    return found


def _told(text: str, what: str) -> str | None:
    said = {each["what"].lower().removeprefix("ts-"): each["value"] for each in _SAID.finditer(text[:_HEAD])}
    return said.get(what)


def _joined(beside: str, name: str) -> str:
    parts: list[str] = []
    for part in (pathlib.PurePosixPath(beside).parent / name).parts:
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        elif part != ".":
            parts.append(part)
    return "/".join(parts)


def command(program: str, paper: str, text: str, beside: Iterable[str]) -> list[str]:
    """What makes the PDF of `paper`, a file's name, from its folder, where the files `beside` are; `program`: latexmk or
    tectonic."""
    paper = f"./{paper}" if paper.startswith("-") else paper
    if pathlib.PurePath(program).stem.lower() == "tectonic":
        return [program, "-X", "compile", "--synctex", "--keep-logs", paper]
    how = [] if any(name in _RULES for name in beside) else [_ENGINES.get((_told(text, "program") or "").lower(), _engine(text))]
    return [program, *how, "-synctex=1", "-interaction=nonstopmode", "-file-line-error", paper]


def _engine(text: str) -> str:
    """These packages refuse pdflatex."""
    return "-pdflua" if re.search(r"\\(?:usepackage|RequirePackage)(?:\[[^]]*\])?\{[^}]*\b(?:fontspec|unicode-math|luacode)\b", _COMMENT.sub("", text)) else "-pdf"


def wrongs(lines: Sequence[str], files: Collection[str]) -> list[Wrong]:
    """What is said of `files`, named from the paper's folder, each once: the paper is made more than one time. tectonic leaves
    the .tex out."""
    found: dict[Wrong, None] = {}
    for said in filter(None, map(_SAID_AT.match, lines)):
        name = said["file"].removeprefix("./")
        if (file := next((each for each in (name, f"{name}.tex") if each in files), None)) is not None:
            found[Wrong(file, max(0, int(said["line"]) - 1), said["message"], said["severity"] or "error")] = None
    return list(found)


def pdf_of(lines: Sequence[str], paper: str) -> str:
    """As the last run says, else beside the paper."""
    return written(lines) or pathlib.PurePath(paper).with_suffix(".pdf").name


def written(lines: Sequence[str]) -> str:
    """The PDF this run says it wrote, "" when it wrote none: latexmk does nothing when nothing changed. XeTeX's .xdv becomes one."""
    said = [found[found.lastindex] for line in lines for found in _WRITTEN.finditer(line)]
    return str(pathlib.PurePath(said[-1]).with_suffix(".pdf")) if said else ""
