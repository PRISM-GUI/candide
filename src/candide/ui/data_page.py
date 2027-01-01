"""Rows and columns in a tab, with the plots of some of them. UI thread, but where it is said."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.core import data_file
from candide.core.data_file import DataFile
from candide.ui.file_page import FilePage

_PAGE = 200  # rows read at once
_PAGES_KEPT = 50
_ROW_NUMBER = "the row's number"
NO_PLOT = "nothing"
IMAGE = "all columns, as an image"
_LEAST_OF_IMAGE = 3  # columns
_HOW = "What follows WHERE in SQL: speed > 400 and note = 'calm'. It may end with an order: order by speed desc"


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


class DataPage(FilePage):
    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        make, self.source, self._table = self._make, _Rows(), ""  # of a file that has several, the one shown
        self.tables = make("tables", prism.choice([""], ""))
        self.has_tables = make("has_tables", prism.field(False))
        self.is_table = make("is_table", prism.field(True))  # False: nothing to filter nor plot, the note says why
        self.where = make("where", prism.text_field("", placeholder="Rows where\u2026  speed > 400 order by time", tooltip=_HOW))
        self.first = make("first", prism.choice([NO_PLOT], NO_PLOT))
        self.second = make("second", prism.choice([NO_PLOT], NO_PLOT))
        self.across = make("across", prism.choice([_ROW_NUMBER], _ROW_NUMBER))
        self.says = [make(f"says_{n}", prism.label(word)) for n, word in enumerate(("Plot", "and", "against"))]
        # Each its own: two columns seldom have the same unit.
        self.plots = [make(f"plot_{n}", prism.plot_field()) for n in range(2)]
        self.drawn = [make(f"drawn_{n}", prism.field(False)) for n in range(2)]
        self.table = make("table", prism.table_field(self.source))
        self.where.on_submit(lambda _text: self._ask())
        self.tables.observe(lambda name: self._choose_table(name))
        for choice in (self.first, self.second, self.across):
            choice.observe(lambda _name: self._draw())
        self.read()

    def close(self) -> None:
        super().close()
        if (file := self.source.file) is not None:
            self.source.show(None)
            self._worker.submit(file.close)

    def build(self, vb) -> None:
        vb.vstack(
            lambda: (
                self.head(vb),
                self._choosers(vb),
                self._plotters(vb),
                *[vb.visible_if(drawn, lambda shown=shown: vb.canvas(shown)) for drawn, shown in zip(self.drawn, self.plots)],
                vb.visible_if(self.is_table, lambda: vb.table(self.table)),
            )
        )

    def _choosers(self, vb) -> None:
        """Which table of a file, and which of its rows: nothing when the value is no table."""
        vb.visible_if(
            self.is_table,
            lambda: vb.hstack(lambda: (vb.visible_if(self.has_tables, lambda: vb.widget(self.tables)), vb.widget(self.where))),
        )

    def _plotters(self, vb) -> None:
        """What is plotted against what: nothing when the value is no table."""
        plot, both, against = self.says
        vb.visible_if(
            self.is_table,
            lambda: vb.hstack(lambda: [vb.widget(each) for each in (plot, self.first, both, self.second, against, self.across)] + [vb.spacer()]),
        )

    def read(self) -> None:
        path = self.w.core.workspace.root / self.path
        self.later(lambda: DataFile(path, self._table), self._opened)

    def _said(self, file: DataFile) -> str:
        start = f"the first {data_file.MOST_ROWS:,} rows of the file, " if file.cut else ""
        rows, columns = file.count, len(file.columns)
        return f"{start}{rows:,} {'row' if rows == 1 else 'rows'}, {columns} {'column' if columns == 1 else 'columns'}"

    def _choose_table(self, name: str | None) -> None:
        if name and name != self._table:
            self._table = name
            self.where.value = ""
            self.read()

    def _opened(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.is_table.value = False
            self.note.value = f"Not shown: {error}"
            return
        self.is_table.value = True
        old, file = self.source.file, done.result()
        if self._table != file.table and self._table in file.tables:  # another was chosen meanwhile, and is being read
            self._worker.submit(file.close)
            return
        self._table = file.table
        self.source.show(file)
        if old is not None:
            self._worker.submit(old.close)
        self.tables.options = file.tables or [""]
        self.tables.value = file.table
        self.has_tables.value = len(file.tables) > 1
        numbers = [column.name for column in file.columns if column.is_number]
        times = [column.name for column in file.columns if column.is_time]
        image = [IMAGE] if len(numbers) >= _LEAST_OF_IMAGE else []
        for choice, names in ((self.first, [NO_PLOT, *image, *numbers]), (self.second, [NO_PLOT, *numbers]), (self.across, [_ROW_NUMBER, *times, *numbers])):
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
        self.note.value = self._said(file)
        self._draw()

    def _draw(self) -> None:
        file = self.source.file
        if file is not None and self.first.value == IMAGE:
            numbers = [column.name for column in file.columns if column.is_number]
            self.drawn[0].value, self.drawn[1].value = True, False
            self.later(lambda: file.grid(numbers), lambda done: self._imaged(done) if self.source.file is file else None)
            return
        wanted = list(dict.fromkeys(choice.value for choice in (self.first, self.second) if choice.value not in (None, NO_PLOT)))
        for n, drawn in enumerate(self.drawn):
            drawn.value = file is not None and n < len(wanted)
        if file is not None and wanted:
            across = None if self.across.value == _ROW_NUMBER else self.across.value
            self.later(lambda: (wanted, across, file.points(across, wanted)), lambda done: self._plotted(done) if self.source.file is file else None)

    def _imaged(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = f"Not drawn: {error}"
            return
        if done.result().cells is None:
            return
        plot, (cells, among) = self.plots[0], done.result()
        plot.replace_series([])
        plot.set_date_axis(False)
        plot.set_grid(cells, waterfall=True)
        plot.set_labels(x="the column's number", y=_ROW_NUMBER if among == 1 else f"one row of each {among:,}")
        plot.reset_view()

    def _plotted(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = f"Not drawn: {error}"
            return
        wanted, across, points = done.result()
        is_time = next((column.is_time for column in self.source.file.columns if column.name == across), False)
        each = f", the lowest and the highest of each {points.among:,} rows" if points.among > 1 else ""
        for plot, name, y in zip(self.plots, wanted, points.y):
            plot.clear_graph()
            plot.set_date_axis(is_time)
            plot.replace_series([(points.x, y)])
            plot.set_labels(x=f"{across or _ROW_NUMBER}{each}", y=name)
            plot.reset_view()
        self.plots[0].link(*([self.plots[1]] if len(wanted) > 1 else []))
