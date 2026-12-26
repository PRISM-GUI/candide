"""The PDF of a LaTeX paper beside its text, from a line to its place in the PDF and back. Held by the window, `w`. UI thread, but
where it is said."""

from __future__ import annotations

import os
import pathlib
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.core import synctex
from candide.plugins.papers import Made
from candide.ui.pdf_page import PdfPage

_NOT_MADE = "Make the PDF first: Run > Run File"


class PapersSide:
    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root
        self._shown: dict[str, prism.BoundField] = {}  # by .tex file: whether the PDF is beside it
        self._pages: dict[str, PdfPage] = {}
        self._count = 0
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-paper")
        papers = window.core.papers
        self._unobserve = papers.observe(lambda made: window._post(lambda: self._made(made))) if papers is not None else lambda: None

    def close(self) -> None:
        self._unobserve()
        for page in self._pages.values():
            page.close()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def takes(self, path: str) -> bool:
        return path.endswith(".tex") and self.w.core.papers is not None

    def build(self, vb, path: str, document) -> None:
        vb.code_editor(document, preview=lambda beside: self._page(path).build(beside), preview_shown=self._is_shown(path), preview_button="PDF")

    def closed(self, path: str) -> None:
        self._shown.pop(path, None)
        if (page := self._pages.pop(path, None)) is not None:
            page.close()

    def _is_shown(self, path: str):
        if path not in self._shown:
            self._count += 1
            self._shown[path] = self.w.new_field(prism.field(False), f"paper_{self._count}_shown")
        return self._shown[path]

    def _page(self, path: str) -> PdfPage:
        if path not in self._pages:
            self._count += 1
            beside = str(pathlib.PurePosixPath(path).with_suffix(".pdf"))
            self._pages[path] = PdfPage(self.w, beside, f"of_{self._count}", self._worker, missing=_NOT_MADE)
            self._follow([path])
        return self._pages[path]

    def _follow(self, paths: list[str], again: str = "") -> None:
        """The pages show the PDFs these files are parts of; `again`: the one just made, read again where it is shown."""
        done = lambda found: self.w._post(lambda: self._followed(found.result(), again))
        self._worker.submit(self.w.core.papers.pdfs_of, paths).add_done_callback(lambda found: None if found.cancelled() else done(found))

    def _followed(self, pdfs: dict[str, str], again: str) -> None:
        for path, pdf in pdfs.items():
            if (page := self._pages.get(path)) is None:
                continue
            if page.path != pdf:
                page.show_file(pdf)
            elif pdf == again:
                page.read()

    def _made(self, made: Made) -> None:
        """The pages stay where they are; what was made anew is read again."""
        if made.ok and made.asked in self._shown:
            self._shown[made.asked].value = True
        if self._pages:
            self._follow(list(self._pages), again=made.pdf)
        self.w._file_pages.files_changed({made.pdf})

    # From the text to the PDF, and back

    def show_line(self) -> None:
        w, path = self.w, self.w._path
        if path is None or not self.takes(path) or path not in self._shown:
            w.status.value = "Open a file of a LaTeX paper first"
            return
        self._shown[path].value = True
        page, line = self._page(path), w._documents[path].caret[0]
        self._worker.submit(self._places, path, line).add_done_callback(lambda done: w._post(lambda: self._show_places(page, done)))

    def _places(self, path: str, line: int) -> list:
        pdf = self._root / self.w.core.papers.pdfs_of([path])[path]
        if not pdf.is_file():
            raise FileNotFoundError(_NOT_MADE)
        return synctex.read(pdf).places(os.path.normpath(self._root / path), line)

    def _show_places(self, page: PdfPage, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.w.status.value = str(error)
        elif not (places := done.result()):
            self.w.status.value = "The PDF shows nothing of this file"
        else:
            page.go_to(places[0].page, places[0].y, [place[1:] for place in places])

    def show_source(self, pdf: str, page: int, x: float, y: float) -> None:
        """Of what is there in a PDF."""
        file = self._root / pdf
        self._worker.submit(lambda: synctex.read(file).line_at(page, x, y)).add_done_callback(lambda done: self.w._post(lambda: self._go_to_source(done)))

    def _go_to_source(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.w.status.value = str(error)
        elif (place := done.result()) is not None:
            file, line = pathlib.Path(place[0]), place[1]
            path = file.relative_to(self._root).as_posix() if file.is_relative_to(self._root) else ""
            if path in self.w.core.workspace.files():
                self.w._go_to_line(path, line)
            else:
                self.w.status.value = f"It comes from {file}, which is not in the project"
