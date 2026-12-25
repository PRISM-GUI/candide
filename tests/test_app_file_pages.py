import base64

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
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
    assert page.note.value == f"1 \u00d7 1 pixels, {len(DOT)} bytes"
    assert _see(window, "bad.png").note.value.startswith("No picture: ")


def test_a_picture_opened_by_name_and_closed(window):
    window._post(lambda: window._open("dot.png"))
    window.app.wait_until(lambda: window.current_file.value == "page:dot.png", 20)
    assert "dot.png" in window._recent_files.paths()
    window._post(lambda: window.open_files.erase(0))
    window.app.wait_until(lambda: not window._file_pages._pages, 20)


def test_sizes_in_words():
    assert [said_size(n) for n in (12, 2048, 15000, 5 << 20, 3 << 30)] == ["12 bytes", "2.0 KB", "15 KB", "5.0 MB", "3.0 GB"]
