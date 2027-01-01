import base64
import sqlite3
import time

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core import science_file
from candide.core.data_file import DataFile
from candide.core.science_file import MissingPackage
from candide.ui.data_page import IMAGE
from candide.ui.file_pages import said_size

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="no Markdown in this build of PRISM")

DOT = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
ROWS = "time,speed,note\n2025-01-01 00:00:00,400,calm\n2025-01-01 01:00:00,500,\n2025-01-01 02:00:00,712,fast\n"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/a.csv").write_text(ROWS)
    (tmp_path / "dot.png").write_bytes(DOT)
    (tmp_path / "bad.png").write_bytes(b"\0no picture")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _see(window, path):
    window._post(lambda: window._activated(window.tree_source.id_of(path)))
    key = f"page:{path}"
    window.app.wait_until(lambda: window.current_file.value == key and window._file_pages._pages[key].note.value != "Reading\u2026", 20)
    return window._file_pages._pages[key]


def test_a_table_is_shown_filtered_and_plotted(window):
    page = _see(window, "data/a.csv")
    window.app.wait_until(lambda: page.note.value == "3 rows, 3 columns", 20)
    assert [page.source.header(col) for col in range(3)] == ["time", "speed", "note"]
    assert page.source.cell_text(2, 1) == "712" and page.source.sorted_rows(1, True) == [2, 1, 0]
    assert page.across.value == "time" and not page.drawn[0].value
    page.first.value = "speed"
    window.app.wait_until(lambda: page.drawn[0].value and page.plots[0].series_count() == 1 and page.plots[0].series_len(0) == 3, 20)
    window._post(page.where.focus)
    window.app.type_text("speed > 450")
    window.app.press_keys(["Enter"])
    window.app.wait_until(lambda: page.note.value == "2 rows, 3 columns" and page.plots[0].series_len(0) == 2, 20)
    window._post(lambda: page.where.__setattr__("value", "sped > 1"))
    window._post(page._ask)
    window.app.wait_until(lambda: "sped" in page.note.value, 20)
    assert page.source.row_count() == 2


def test_a_table_of_many_columns_is_drawn_as_an_image(window, tmp_path):
    (tmp_path / "data/grid.csv").write_text("a,b,c\n" + "".join(f"{n},{n * 2},{-n}\n" for n in range(50)))
    window.app.wait_until(lambda: window.tree_source.id_of("data/grid.csv") is not None, 20)
    page = _see(window, "data/grid.csv")
    window.app.wait_until(lambda: page.note.value == "50 rows, 3 columns", 20)
    shown = []
    page._imaged = lambda done, real=page._imaged: (real(done), shown.append(done.result().cells.shape))
    page.first.value = IMAGE
    window.app.wait_until(lambda: shown == [(50, 3)] and page.drawn[0].value, 20)
    drawn = []
    page._plotted = lambda done, real=page._plotted: (real(done), drawn.append(done.result()[0]))
    page.first.value = "b"
    window.app.wait_until(lambda: drawn == [["b"]], 20)


def test_a_plot_that_cannot_be_drawn_says_why(window, monkeypatch):
    page = _see(window, "data/a.csv")
    window.app.wait_until(lambda: page.note.value == "3 rows, 3 columns", 20)

    def fails(_file, _across, _names):
        raise ValueError("no points for that")

    monkeypatch.setattr(DataFile, "points", fails)
    page.first.value = "speed"
    window.app.wait_until(lambda: page.note.value == "Not drawn: no points for that", 20)


def test_a_database_shows_its_tables_one_at_a_time(window, tmp_path):
    told = []
    window.core.workspace.observe(told.append)
    with sqlite3.connect(tmp_path / "a.db") as made:
        made.execute("create table fast (speed integer)")
        made.execute("create table slow (speed integer, note text)")
        made.execute("insert into slow values (3, 'calm')")
    made.close()
    window.app.wait_until(lambda: any("a.db" in paths for paths in told), 20)  # else it is read again when it is told
    while told:  # Windows tells of one file several times
        told.clear()
        time.sleep(1)
    window._post(lambda: window._file_pages.open("a.db"))
    window.app.wait_until(lambda: "page:a.db" in window._file_pages._pages, 20)
    page = window._file_pages._pages["page:a.db"]
    window.app.wait_until(lambda: page.note.value == "0 rows, 1 column" and page.has_tables.value, 20)
    page.tables.value = "slow"
    window.app.wait_until(lambda: page.note.value == "1 row, 2 columns" and page.source.header(1) == "note", 20)
    before = page.source.file
    window._post(lambda: window._file_pages.files_changed({"a.db"}))  # read again: the same table
    window.app.wait_until(lambda: page.source.file is not before and page.source.file.table == "slow", 20)
    assert page.tables.value == "slow"
    reads, read = [], page.read
    page.read = lambda: reads.append(1) or read()
    window._post(lambda: page._choose_table("fast"))
    window.app.wait_until(lambda: page.note.value == "0 rows, 1 column", 20)
    time.sleep(1)
    assert len(reads) == 1  # looking at the file is no change of it
    window._post(lambda: (page._choose_table("slow"), page.read(), page._choose_table("fast"), page.read()))
    window.app.wait_until(lambda: len(reads) == 5, 20)
    window._file_pages._worker.submit(lambda: None).result()
    window.app.wait_until(lambda: page.source.file.table == page.tables.value == "fast", 20)


def test_a_file_written_again_is_read_again_and_its_text_is_a_click_away(window, tmp_path):
    page = _see(window, "data/a.csv")
    window.app.wait_until(lambda: page.note.value == "3 rows, 3 columns", 20)
    page.first.value = "speed"
    (tmp_path / "data/a.csv").write_text(ROWS + "2025-01-01 03:00:00,9,\n")
    window._post(lambda: window._file_pages.files_changed({"data/a.csv"}))
    window.app.wait_until(lambda: page.note.value == "4 rows, 3 columns" and page.first.value == "speed", 20)
    page.as_text.value += 1
    window.app.wait_until(lambda: window.current_path == "data/a.csv", 20)
    window._post(lambda: window._activated(window.tree_source.id_of("data/a.csv")))  # the text is open: it comes back
    window.app.wait_until(lambda: window.current_file.value == "data/a.csv", 20)


def test_a_picture_is_shown_with_its_size(window):
    page = _see(window, "dot.png")
    assert page.note.value.startswith(f"1 \u00d7 1 pixels, {len(DOT)} bytes. ") and page.picture.size == (1, 1)
    assert _see(window, "bad.png").note.value.startswith("No picture: ")


def test_a_picture_opened_by_name_and_closed(window):
    window._post(lambda: window._open("dot.png"))
    window.app.wait_until(lambda: window.current_file.value == "page:dot.png", 20)
    assert "dot.png" in window._recent_files.paths()
    window._post(lambda: window.open_files.erase(0))
    window.app.wait_until(lambda: not window._file_pages._pages, 20)


def test_sizes_in_words():
    assert [said_size(n) for n in (12, 2048, 15000, 5 << 20, 3 << 30)] == ["12 bytes", "2.0 KB", "15 KB", "5.0 MB", "3.0 GB"]


def test_a_value_that_is_no_table_says_why_without_a_filter_nor_a_plot(window, monkeypatch):
    def refuse(_expression, _path):
        raise ValueError("a str is no table")

    monkeypatch.setattr(window.core.debugger, "write_value", refuse)
    window._post(lambda: window._file_pages.open_value("rain"))
    window.app.wait_until(lambda: "value:rain" in window._file_pages._pages, 20)
    page = window._file_pages._pages["value:rain"]
    window.app.wait_until(lambda: page.note.value != "Reading\u2026", 20)
    assert page.note.value == "Not shown: a str is no table"
    assert not page.is_table.value


def test_the_variables_of_a_cdf_file_are_listed_and_drawn(window, tmp_path):
    pycdfpp, np = pytest.importorskip("pycdfpp"), pytest.importorskip("numpy")
    cdf = pycdfpp.CDF()
    times = np.datetime64("2025-01-03T00:00", "ns") + np.arange(6) * np.timedelta64(60, "s")
    cdf.add_variable("Epoch", values=times, data_type=pycdfpp.DataType.CDF_TIME_TT2000, attributes={"VAR_TYPE": ["support_data"]})
    about = {"DEPEND_0": ["Epoch"], "UNITS": ["nT"], "CATDESC": ["The field"], "VAR_TYPE": ["data"]}
    cdf.add_variable("B", values=np.ones((6, 3)), attributes=about)
    cdf.add_variable("Flux", values=np.ones((6, 20)), attributes={"DEPEND_0": ["Epoch"], "VAR_TYPE": ["data"]})
    pycdfpp.save(cdf, str(tmp_path / "a.cdf"))
    window._post(lambda: window._open("a.cdf"))
    window.app.wait_until(lambda: "page:a.cdf" in window._file_pages._pages, 20)
    page = window._file_pages._pages["page:a.cdf"]
    window.app.wait_until(lambda: page.plots[0].drawn.value and page.plots[0].plot.series_count() == 3, 30)
    assert page.note.value == "3 variables. Ctrl+click: several together" and page.plots[0].about.value == "B [nT]: The field"
    assert [page.source.cell_text(row, 0) for row in range(3)] == ["B", "Flux", "Epoch"] and page.source.cell_text(0, 3) == "6 \u00d7 3"
    window._post(lambda: setattr(page.table, "selection", [1]))
    window.app.wait_until(lambda: page.plots[0].plot.series_count() == 0 and page.plots[0].about.value == "Flux", 30)
    window._post(lambda: setattr(page.table, "selection", [2]))
    window.app.wait_until(lambda: window.status.value == "Epoch is no series of numbers: nothing to draw", 20)


def test_the_package_that_reads_it_is_offered(window, tmp_path, monkeypatch):
    def refuse(_root, _path):
        raise MissingPackage("pycdfpp")

    monkeypatch.setattr(science_file, "contents", refuse)
    (tmp_path / "a.cdf").write_bytes(b"\xcd\xf3\0\1\0")
    asked = []
    monkeypatch.setattr(window.core.commands, "run", lambda name, **args: asked.append((name, args)))
    page = _open_page(window, "a.cdf")
    assert page.needs.value and page.note.value == "Not shown: Reading it needs pycdfpp in the project's Python"
    page.install.value += 1
    window.app.wait_until(lambda: asked == [("python.add_package", {"package": "pycdfpp"})], 20)


def _open_page(window, path):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: f"page:{path}" in window._file_pages._pages, 20)
    page = window._file_pages._pages[f"page:{path}"]
    window.app.wait_until(lambda: page.note.value != "Reading\u2026", 20)
    return page


@pytest.fixture
def science(window, tmp_path):
    """A field and its strength in nT, a density, a spectrogram that starts later, and a cube."""
    pycdfpp, np = pytest.importorskip("pycdfpp"), pytest.importorskip("numpy")
    cdf = pycdfpp.CDF()
    cdf.add_attribute("Mission", ["Themis"])
    times = np.datetime64("2025-01-03T00:00", "ns") + np.arange(8) * np.timedelta64(60, "s")
    for name, along in (("Epoch", times), ("Later", times + np.timedelta64(120, "s"))):
        cdf.add_variable(name, values=along, data_type=pycdfpp.DataType.CDF_TIME_TT2000, attributes={"VAR_TYPE": ["support_data"]})
    cdf.add_variable("Phi", values=np.arange(4.0) * 90, attributes={"UNITS": ["deg"], "VAR_TYPE": ["support_data"]})
    data = (
        ("B", (8, 3), "nT", "Epoch"), ("Btot", (8,), "nT", "Later"), ("N", (8,), "cm^-3", "Epoch"), ("Flux", (8, 20), "", "Later"), ("Cube", (8, 4, 10, 3), "", "Epoch"),
    )
    for name, shape, unit, along in data:
        about = {"DEPEND_0": [along], "VAR_TYPE": ["data"], **({"UNITS": [unit]} if unit else {}), **({"DEPEND_1": ["Phi"]} if name == "Cube" else {})}
        cdf.add_variable(name, values=np.arange(float(np.prod(shape))).reshape(shape), attributes=about)
    pycdfpp.save(cdf, str(tmp_path / "b.cdf"))
    page = _open_page(window, "b.cdf")
    window.app.wait_until(lambda: page.plots[0].drawn.value, 30)
    return page


def _select(window, page, *names):
    rows = sorted([each.name for each in page.source.variables].index(name) for name in names)
    window._post(lambda: setattr(page.table, "selection", rows))


def _plots(page):
    return [plot.about.value for plot in page.plots if plot.drawn.value]


def test_several_variables_are_drawn_together(window, science):
    _select(window, science, "B", "Btot", "N", "Flux")
    window.app.wait_until(lambda: len(_plots(science)) == 3, 30)
    assert _plots(science) == ["B [nT]. Btot [nT]", "N [cm^-3]", "Flux"]
    assert science.plots[0].plot.series_count() == 4 and science.plots[0].plot.y_label == "nT"
    left, right = science.plots[0].plot.x_range
    window._post(lambda: setattr(science.plots[0].plot, "x_range", (left, (left + right) / 2)))
    window.app.wait_until(lambda: science.plots[2].plot.x_range == science.plots[0].plot.x_range != (left, right), 20)  # they move together
    assert not science.picks.there.value
    _select(window, science, "N")
    window.app.wait_until(lambda: _plots(science) == ["N [cm^-3]"] and science.plots[0].plot.series_count() == 1, 30)


def test_where_a_variable_of_many_axes_is_cut(window, science):
    _select(window, science, "Cube")
    picks = science.picks
    window.app.wait_until(lambda: picks.there.value, 30)
    assert (picks.along.value, picks.up.value) == ("Epoch", "Phi")
    names = [(name.value, choice.value) for there, name, choice in picks.others if there.value]
    assert names == [("axis 3", "1"), ("axis 4", "1")]
    window._post(lambda: setattr(picks.up, "value", "axis 3"))
    window.app.wait_until(lambda: picks.others[0][1].value == "Phi" and picks.others[0][2].value == "mean", 30)
    window._post(lambda: setattr(picks.others[0][2], "value", "2: 90 deg"))
    window.app.wait_until(lambda: picks.by_name.get("Cube") == {"along": 0, "up": 2, "at": {"1": 1, "3": 0}}, 30)
    window._post(lambda: setattr(picks.along, "value", "axis 3"))  # the two change places
    window.app.wait_until(lambda: (picks.along.value, picks.up.value) == ("axis 3", "Epoch"), 30)


def test_what_the_file_says_of_itself_is_folded(window, science):
    assert science.has_facts.value and not science.facts_open.value and science.facts.text == "Mission: Themis"
