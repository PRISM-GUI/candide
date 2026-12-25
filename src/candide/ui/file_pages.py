"""Files that are read better than as text, each in a tab of its own: a picture, and rows and columns with their plot.
Held by the window. UI thread, but where it is said."""

from __future__ import annotations

import pathlib
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.core import data_file, page_pictures
from candide.core.data_file import DataFile
from candide.core.files import read_regular
from candide.ui.late_fields import late_field

PREFIX = "page:"  # and the file's name: the tab's key among the files
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg")
_TEXT_TOO = (".svg", ".csv", ".tsv", ".jsonl", ".ndjson")
_MOST_BYTES = 64 << 20
_PAGE = 200  # rows read at once
_PAGES_KEPT = 50
_ROW_NUMBER = "the row's number"
_NO_PLOT = "nothing"
_HOW = "What follows WHERE in SQL: speed > 400 and note = 'calm'. It may end with an order: order by speed desc"


def is_page_key(key: str) -> bool:
    return key.startswith(PREFIX)


def page_path(key: str) -> str:
    return key.removeprefix(PREFIX)


class FilePages:
    def __init__(self, window):
        self.w = window
        self._pages: dict[str, _PicturePage | _DataPage] = {}
        self._made = 0
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-data")

    def close(self) -> None:
        for page in self._pages.values():
            page.close()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def takes(self, path: str) -> bool:
        return path.lower().endswith((*PICTURES, *data_file.SUFFIXES)) and prism.has_markdown

    def open(self, path: str) -> None:
        key = PREFIX + path
        if key not in self._pages:
            self._made += 1
            kind = _PicturePage if path.lower().endswith(PICTURES) else _DataPage
            self._pages[key] = kind(self.w, path, self._made, self._worker)
        self.w._open_tool_tab(key)

    def build_tab(self, vb, key: str) -> None:
        if (page := self._pages.get(key)) is not None:
            page.build(vb)

    def tabs_closed(self, names: set[str]) -> set[str]:
        for key in [key for key in self._pages if key not in names]:
            self._pages.pop(key).close()
        return {name for name in names if not is_page_key(name)}

    def files_changed(self, paths: set[str]) -> None:
        for key, page in self._pages.items():
            if page_path(key) in paths:
                page.read()


class _Page:
    """A line that says what the file is, over what it shows."""

    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        self.w, self.path, self._worker = window, path, worker
        self._closed = False
        self._make = lambda what, field: late_field(window, field, f"page_{number}_{what}")
        self.note = self._make("note", prism.label("Reading\u2026"))
        self.as_text = self._make("text", prism.link("Open as text"))
        self.as_text.observe(lambda _clicks: window._open(path))

    def head(self, vb) -> None:
        vb.hstack(lambda: (vb.widget(self.note), self.path.lower().endswith(_TEXT_TOO) and vb.widget(self.as_text), vb.spacer()))

    def close(self) -> None:
        self._closed = True

    def later(self, work: Callable[[], object], then: Callable[[Future], None]) -> None:
        """`work` on the worker, then `then` here unless the tab was closed."""
        future = self._worker.submit(work)
        future.add_done_callback(lambda done: self.w._post(lambda: None if self._closed or done.cancelled() else then(done)))


class _PicturePage(_Page):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        self.page = window.new_document("")
        self._address = "picture"
        self.page.set_text(f"![]({self._address})", markdown=True)
        self.read()

    def build(self, vb) -> None:
        vb.vstack(lambda: (self.head(vb), vb.text_view(self.page)))

    def read(self) -> None:
        path = self.w.core.workspace.root / self.path
        self.later(lambda: _picture(path), self._show)

    def _show(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = f"No picture: {error}"
            return
        image, said = done.result()
        self.page.set_image(self._address, image.data, image.scale)
        self.note.value = said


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


class _Rows:
    """What prism.table_field reads; the pages looked at last stay."""

    def __init__(self) -> None:
        self.file: DataFile | None = None
        self._read: OrderedDict[int, list[tuple[str, ...]]] = OrderedDict()

    def show(self, file: DataFile | None) -> None:
        self.file = file
        self._read.clear()

    def column_count(self) -> int:
        return len(self.file.columns) if self.file is not None else 0

    def row_count(self) -> int:
        return self.file.count if self.file is not None else 0

    def header(self, col: int) -> str:
        return self.file.columns[col].name

    def align_right(self, col: int) -> bool:
        return self.file.columns[col].is_number

    def column_width(self, col: int) -> float:
        first = [len(row[col]) for row in self._page(0)[:50]]
        return min(320.0, max(70.0, 24 + 8.0 * max([len(self.header(col)) + 1, *first])))

    def sorted_rows(self, col: int, descending: bool) -> list[int]:
        return self.file.order(col, descending)

    def cell_text(self, row: int, col: int) -> str:
        page = self._page(row // _PAGE)
        return page[row % _PAGE][col].replace("\n", " ") if row % _PAGE < len(page) else ""

    def _page(self, number: int) -> list[tuple[str, ...]]:
        if number not in self._read:
            self._read[number] = self.file.rows(number * _PAGE, _PAGE)
            if len(self._read) > _PAGES_KEPT:
                self._read.popitem(last=False)
        self._read.move_to_end(number)
        return self._read[number]


class _DataPage(_Page):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        make, self.source = self._make, _Rows()
        self.where = make("where", prism.text_field("", placeholder="Rows where\u2026  speed > 400 order by time", tooltip=_HOW))
        self.first = make("first", prism.choice([_NO_PLOT], _NO_PLOT))
        self.second = make("second", prism.choice([_NO_PLOT], _NO_PLOT))
        self.across = make("across", prism.choice([_ROW_NUMBER], _ROW_NUMBER))
        self.says = [make(f"says_{n}", prism.label(word)) for n, word in enumerate(("Plot", "and", "against"))]
        # Each its own: two columns seldom have the same unit.
        self.plots = [make(f"plot_{n}", prism.plot_field()) for n in range(2)]
        self.drawn = [make(f"drawn_{n}", prism.field(False)) for n in range(2)]
        self.table = make("table", prism.table_field(self.source))
        self.where.on_submit(lambda _text: self._ask())
        for choice in (self.first, self.second, self.across):
            choice.observe(lambda _name: self._draw())
        self.read()

    def close(self) -> None:
        super().close()
        if (file := self.source.file) is not None:
            self.source.show(None)
            self._worker.submit(file.close)

    def build(self, vb) -> None:
        plot, both, against = self.says
        vb.vstack(
            lambda: (
                self.head(vb),
                vb.widget(self.where),
                vb.hstack(lambda: [vb.widget(each) for each in (plot, self.first, both, self.second, against, self.across)] and vb.spacer()),
                *[vb.visible_if(drawn, lambda shown=shown: vb.canvas(shown)) for drawn, shown in zip(self.drawn, self.plots)],
                vb.table(self.table),
            )
        )

    def read(self) -> None:
        path = self.w.core.workspace.root / self.path
        self.later(lambda: DataFile(path), self._opened)

    def _opened(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = f"Not shown: {error}"
            return
        old, file = self.source.file, done.result()
        self.source.show(file)
        if old is not None:
            self._worker.submit(old.close)
        numbers = [column.name for column in file.columns if column.is_number]
        times = [column.name for column in file.columns if column.is_time]
        for choice, names in ((self.first, [_NO_PLOT, *numbers]), (self.second, [_NO_PLOT, *numbers]), (self.across, [_ROW_NUMBER, *times, *numbers])):
            kept = choice.value
            choice.options = names
            choice.value = kept if kept in names and old is not None else names[1] if choice is self.across and times else names[0]
        self._ask()

    def _ask(self) -> None:
        file, condition = self.source.file, self.where.value
        if file is not None:
            self.later(lambda: file.where(condition), self._answered)

    def _answered(self, done: Future) -> None:
        file = self.source.file
        if (error := done.exception()) is not None:
            self.note.value = str(error)
            return
        self.source.show(file)
        self.table.sort = None
        self.table.refresh()
        start = f"the first {data_file.MOST_ROWS:,} rows of the file, " if file.cut else ""
        self.note.value = f"{start}{file.count:,} {'row' if file.count == 1 else 'rows'}, {len(file.columns)} columns"
        self._draw()

    def _draw(self) -> None:
        file = self.source.file
        wanted = list(dict.fromkeys(choice.value for choice in (self.first, self.second) if choice.value not in (None, _NO_PLOT)))
        for n, drawn in enumerate(self.drawn):
            drawn.value = file is not None and n < len(wanted)
        if file is not None and wanted:
            across = None if self.across.value == _ROW_NUMBER else self.across.value
            self.later(lambda: (wanted, across, file.points(across, wanted)), self._plotted)

    def _plotted(self, done: Future) -> None:
        if done.exception() is not None:  # another file came meanwhile
            return
        wanted, across, points = done.result()
        is_time = next((column.is_time for column in self.source.file.columns if column.name == across), False)
        each = f", one row in {points.every:,}" if points.every > 1 else ""
        for plot, name, y in zip(self.plots, wanted, points.y):
            if hasattr(plot, "set_date_axis"):  # PRISM since 2026-12-25
                plot.set_date_axis(is_time)
            plot.replace_series([(points.x, y)])
            plot.set_labels(x=f"{across or _ROW_NUMBER}{each}", y=name)
            plot.reset_view()


