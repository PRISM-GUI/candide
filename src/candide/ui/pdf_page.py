"""A PDF as a tab: its pages one under another, its chapters, what is looked for in it. Built with PRISM's page view, which asks
for the pages in sight; a program of its own draws them (core/pdf_file.py)."""

from __future__ import annotations

import functools
import threading
from concurrent.futures import Future, ThreadPoolExecutor

import prism
from prism import icons

from candide.core import pdf_file
from candide.core.pdf_file import Chapter, Contents, Drawing, Found, Link, PdfLocked
from candide.ui.clipboard import copy_text
from candide.ui.file_page import FilePage
from candide.ui.page_links import open_web

SUFFIX = ".pdf"
_DENSE = 2  # pixels drawn for one of the window: sharp on a dense screen
_ABOVE = 40.0  # points left in sight above what is shown
_COPY, _COPY_PAGE = "Copy", "Copy the Page's Text"


class PdfPage(FilePage):
    def __init__(self, window, path: str, number: int | str, worker: ThreadPoolExecutor, missing: str = ""):
        """`missing`: what to say while there is no such file."""
        super().__init__(window, path, number, worker)
        make, self._missing = self._make, missing
        self.chapters_button = make("chapters", prism.button("Chapters\u2026", primary=False))
        self.find = make("find", prism.text_field("", placeholder="Find in the pages", tooltip="Enter: the next one"))
        self.before = make("before", prism.button(icons.chevron_left, flat=True, tooltip="The one before"))
        self.after = make("after", prism.button(icons.chevron_right, flat=True, tooltip="The next one"))
        self.locked = make("locked", prism.field(False))
        self.password = make("password", prism.text_field("", placeholder="Its password", password=True, tooltip="Kept while the tab is open, and nowhere else"))
        self._password = ""
        self.has_chapters = make("has_chapters", prism.field(False))
        self.pages = make("pages", prism.page_view())
        self.menu = make("menu", prism.context_menu([_COPY, _COPY_PAGE]))
        self._path = window.core.workspace.root / path
        self._contents = Contents([], [])
        self._drawing: Drawing | None = None
        self._lock = threading.Lock()
        self._pictures = ThreadPoolExecutor(1, thread_name_prefix="candide-pdf")  # a long page waits for no other file
        self._found: list[Found] = []
        self._looked_for, self._at = "", 0
        self._kept = [
            self.pages.on_wanted(self._draw),
            self.pages.on_click(self._clicked),
            self.pages.on_page(lambda _page: self._say()),
            self.menu.on_choice(self._copy),
            self.find.on_submit(lambda _text: self._look()),
            self.password.on_submit(self._unlock),
            self.chapters_button.observe(lambda _clicks: self._choose_chapter()),
            self.before.observe(lambda _clicks: self._look(-1)),
            self.after.observe(lambda _clicks: self._look()),
        ]
        self.read()

    def build(self, vb) -> None:
        def head():
            vb.widget(self.note)
            vb.visible_if(self.locked, lambda: vb.widget(self.password))
            vb.spacer()
            vb.visible_if(self.has_chapters, lambda: vb.widget(self.chapters_button))
            for each in (self.find, self.before, self.after):
                vb.widget(each)

        vb.vstack(lambda: (vb.hstack(head), vb.canvas(self.pages), vb.context_menu(self.menu)))

    def close(self) -> None:
        super().close()
        self._draw([], 1.0)
        self._pictures.shutdown(wait=False, cancel_futures=True)

    def show_file(self, path: str) -> None:
        """Another one."""
        self.path, self._path, self._password = path, self.w.core.workspace.root / path, ""
        self.read()

    def read(self) -> None:
        if self._missing and not self._path.is_file():
            self.note.value = self._missing
            return
        self.later(lambda: pdf_file.contents(self._path, self._password), self._opened)

    def _unlock(self, password: str) -> None:
        self._password = password
        self.read()

    def go_to(self, page: int, y: float, boxes: list[pdf_file.Box] = ()) -> None:
        """Shows this place, `boxes` lit."""
        self.pages.clear_marks()
        self.pages.set_marks(page, boxes)
        self.pages.go_to(page, max(0.0, y - _ABOVE))

    def _opened(self, done: Future) -> None:
        error = done.exception()
        self.locked.value, self.password.value = isinstance(error, PdfLocked), ""
        if self.locked.value and self.w._file_pages._pages.get(self.w.current_file.value) is self:
            self.password.focus()
        if error is not None:
            if not self._contents.sizes:  # else it is being written: the pages read before stay
                self.note.value = f"Not shown: {error}"
            return
        self._contents = done.result()
        self._found, self._looked_for = [], ""
        self.pages.show(self._contents.sizes)
        self.has_chapters.value = bool(self._contents.chapters)
        self._say()

    def _say(self) -> None:
        if count := len(self._contents.sizes):
            self.note.value = f"Page {self.pages.page + 1} of {count}"

    # The pages in sight

    def _draw(self, pages: list[int], scale: float) -> None:
        """In place of those asked for before."""
        with self._lock:
            old, self._drawing = self._drawing, None
            if old is not None:
                old.stop()
            if self._closed or not pages:
                return
            self._drawing = drawing = Drawing(self._path, pages, scale * _DENSE, self._password)
        self._pictures.submit(drawing.run, lambda page: self._drawn(drawing, page, scale))

    def _drawn(self, drawing: Drawing, page: pdf_file.Page, scale: float) -> None:
        if self._drawing is drawing and not self._closed:
            self.pages.set_picture(page.number, page.rgba, page.width, page.height, scale)
            self.pages.set_text(page.number, page.letters)

    # Its text

    def _copy(self, label: str) -> None:
        if label == _COPY_PAGE:
            page = self.pages.page
            self.later(lambda: pdf_file.text_of(self._path, [page], self._password), self._copied)
        elif selected := self.pages.selection:
            copy_text(selected)
        else:
            self.w.status.value = "Select some text first: drag over it"

    def _copied(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = str(error)
            return
        copy_text(done.result())

    # Going to a place

    def _choose_chapter(self) -> None:
        rows = [(f"{'    ' * each.level}{each.title}   {each.page + 1}", functools.partial(self._show_chapter, each)) for each in self._contents.chapters]
        self.w._quick.choose(rows, "Go to which chapter?")

    def _show_chapter(self, chapter: Chapter) -> None:
        self.pages.go_to(chapter.page, chapter.y)

    def _clicked(self, page: int, x: float, y: float, ctrl: bool) -> None:
        if ctrl:
            self.w._papers.show_source(self.path, page, x, y)
            return
        self.later(lambda: pdf_file.link_at(self._path, page, x, y, self._password), self._follow)

    def _follow(self, done: Future) -> None:
        link: Link | None = None if done.exception() else done.result()
        if link is None:
            return
        if link.page is not None:
            self.pages.go_to(link.page, link.y)
        elif not open_web(link.address):
            self.w.status.value = f"This link is not followed: {link.address}"

    def _look(self, step: int = 1) -> None:
        text = self.find.value.strip()
        if text and text == self._looked_for:
            self._show_found(self._at + step)
        elif text:
            self.note.value = f"Looking for {text}\u2026"
            self.later(lambda: (text, pdf_file.find(self._path, text, self._password)), self._have_found)
        else:
            self._found, self._looked_for = [], ""
            self.pages.clear_marks()
            self._say()

    def _have_found(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = str(error)
            return
        self._looked_for, self._found = done.result()
        here = self.pages.page
        self._show_found(next((n for n, each in enumerate(self._found) if each.page >= here), 0))

    def _show_found(self, at: int) -> None:
        if not self._found:
            self.pages.clear_marks()
            self.note.value = f"{self._looked_for} is not there"
            return
        self._at = at % len(self._found)
        shown = self._found[self._at]
        self.go_to(shown.page, shown.boxes[0][1] if shown.boxes else 0.0, shown.boxes)
        self.note.value = f"{self._at + 1} of {len(self._found)}, page {shown.page + 1} of {len(self._contents.sizes)}"
