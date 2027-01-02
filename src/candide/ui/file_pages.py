"""Files that are read better than as text, each in a tab of its own: a picture, and rows and columns with their plot.
Held by the window. UI thread, but where it is said."""

from __future__ import annotations

import pathlib
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.core import data_file, log_file, page_pictures, science_file, tables
from candide.core.files import read_regular
from candide.ui import pdf_page
from candide.ui.data_page import DataPage
from candide.ui.file_page import FilePage
from candide.ui.log_page import LogPage
from candide.ui.instructions_page import InstructionsPage
from candide.ui.interface_page import InterfacePage
from candide.ui.manual_tab import ManualPage
from candide.ui.memory_page import MemoryPage
from candide.ui.science_page import SciencePage
from candide.ui.value_page import INSTRUCTIONS, PREFIX as VALUE
from candide.ui.value_page import INTERFACE, MANUAL, MEMORY, ValuePage, VariablePage, is_value_key, variable_key

PREFIX = "page:"  # and the file's name: the tab's key among the files
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg")
_MOST_BYTES = 64 << 20


def is_page_key(key: str) -> bool:
    return key.startswith(PREFIX)


def page_path(key: str) -> str:
    return key.removeprefix(PREFIX)


class FilePages:
    def __init__(self, window):
        self.w = window
        self._pages: dict[str, FilePage] = {}
        self._made = 0
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-data")
        self._asking = ThreadPoolExecutor(1, thread_name_prefix="candide-values")  # waits for the program one debugs

    def close(self) -> None:
        for page in self._pages.values():
            page.close()
        for worker in (self._worker, self._asking):
            worker.shutdown(wait=False, cancel_futures=True)

    def takes(self, path: str) -> bool:
        return log_file.is_log(path) or (path.lower().endswith((*PICTURES, *data_file.SUFFIXES, *science_file.SUFFIXES, pdf_page.SUFFIX)) and prism.has_markdown)

    def is_text(self, path: str) -> bool:
        """Whatever its name says."""
        return tables.may_be_text(self.w.core.workspace.root / path)

    def open(self, path: str) -> None:
        key = PREFIX + path
        if key not in self._pages:
            self._made += 1
            self._pages[key] = _kind_of(path)(self.w, path, self._made, self._worker)
        self.w._open_tool_tab(key)

    def open_as_log(self, path: str) -> None:
        """Whatever its name is."""
        self._open_page(PREFIX + path, LogPage, path, worker=self._worker)

    def open_value(self, expression: str) -> None:
        """Of the paused program."""
        self._open_page(VALUE + expression, ValuePage, expression)

    def open_memory(self, expression: str) -> None:
        """Of the paused program."""
        self._open_page(MEMORY + expression, MemoryPage, expression)

    def open_instructions(self) -> None:
        """Of the paused program, round where it is."""
        self._open_page(INSTRUCTIONS, InstructionsPage, "")

    def open_manual(self, name: str) -> None:
        """What `man` says of it."""
        self._open_page(MANUAL + name, ManualPage, name, worker=self._worker)

    def open_interface(self, since: str) -> None:
        """What the library offers, against that release."""
        self._open_page(INTERFACE + since, InterfacePage, since, worker=self._worker)

    def _open_page(self, key: str, kind: type[FilePage], *args, worker: ThreadPoolExecutor | None = None) -> None:
        if key in self._pages:
            self._pages[key].read()
        else:
            self._made += 1
            self._pages[key] = kind(self.w, *args, self._made, worker or self._asking)
        self.w._open_tool_tab(key)

    def open_variable(self, path: str, name: str) -> None:
        """Of the kernel of a script or a notebook."""
        self._open_page(variable_key(path, name), VariablePage, path, name)

    def stopped(self) -> None:
        """The program one debugs is paused, in the frame the window shows."""
        for key, page in self._pages.items():
            if key.startswith((VALUE, MEMORY)) or key == INSTRUCTIONS:
                page.stopped(key == self.w.current_file.value)

    def ran(self, path: str) -> None:
        """A cell of this script or notebook did."""
        for key, page in self._pages.items():
            if isinstance(page, VariablePage) and page.script == path:
                page.stopped(key == self.w.current_file.value)

    def chosen(self, key: str) -> None:
        if is_value_key(key) and key in self._pages:
            self._pages[key].chosen()

    def build_tab(self, vb, key: str) -> None:
        if (page := self._pages.get(key)) is not None:
            page.build(vb)

    def tabs_closed(self, names: set[str]) -> set[str]:
        for key in [key for key in self._pages if key not in names]:
            self._pages.pop(key).close()
        return {name for name in names if not is_page_key(name) and not is_value_key(name)}

    def files_changed(self, paths: set[str]) -> None:
        for key, page in self._pages.items():
            if page_path(key) in paths:
                page.read()


def _kind_of(path: str) -> type[FilePage]:
    if path.lower().endswith(PICTURES):
        return _PicturePage
    if path.lower().endswith(pdf_page.SUFFIX):
        return pdf_page.PdfPage
    if log_file.is_log(path):
        return LogPage
    return SciencePage if path.lower().endswith(science_file.SUFFIXES) else DataPage


class _PicturePage(FilePage):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        self.picture = self._make("picture", prism.image_view())
        self.read()

    def build(self, vb) -> None:
        vb.vstack(lambda: (self.head(vb), vb.canvas(self.picture)))

    def read(self) -> None:
        path = self.w.core.workspace.root / self.path
        self.later(lambda: _picture(path), self._show)

    def _show(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = f"No picture: {error}"
            return
        image, said = done.result()
        self.picture.set_image(image.data)
        self.note.value = f"{said}. Wheel: zoom, drag: move, double click: real size"


def _picture(path: pathlib.Path) -> tuple[page_pictures.PageImage, str]:
    data = read_regular(path, _MOST_BYTES, allow_symlink=True)
    image = page_pictures.image_of(data)
    width, height = page_pictures.size_of(image.data)
    return image, f"{width / image.scale:.0f} \u00d7 {height / image.scale:.0f} pixels, {said_size(len(data))}"


def said_size(size: float) -> str:
    for unit in ("bytes", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "bytes" or size >= 10 else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"
