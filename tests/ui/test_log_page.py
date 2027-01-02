"""A log in a tab: its entries, a filter, the kinds of its messages, and its line in the file."""

import datetime
import threading
from concurrent.futures import Future

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.log_file import Bar
from candide.ui import log_page
from candide.ui.log_page import ENTRIES, PATTERNS, curves, said_time

pytestmark = pytest.mark.timeout(60)
LINES = [
    "2027-01-01 16:00:00,000 INFO net.link: connected to 10.0.0.1",
    "2027-01-01 16:00:01,000 INFO net.link: connected to 10.0.0.2",
    "2027-01-01 16:00:02,000 ERROR net.link: 10.0.0.2 lost",
    "Traceback (most recent call last):",
    "TimeoutError: 12 s",
    "2027-01-01 16:00:05,000 WARNING disk: 91 % full",
]


@pytest.fixture
def window(tmp_path):
    (tmp_path / "app.log").write_text("\n".join([*LINES, ""]))
    (tmp_path / "out.txt").write_text("\n".join([*LINES, ""]))
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _page(window, app, path="app.log"):
    window._post(lambda: window._see(path))
    app.wait_until(lambda: f"page:{path}" in window._file_pages._pages, 5)
    page = window._file_pages._pages[f"page:{path}"]
    app.wait_until(lambda: "entries" in page.note.value, 10)
    return page


def _filter(page, words):
    page.words.value = words
    page._ask()


def _messages(page):
    return _told(page, lambda: [page.rows.cell_text(row, 3) for row in range(page.rows.row_count())])


def _told(page, ask):
    """By the window's thread, the only one that reads the rows."""
    answer = Future()
    page.w._post(lambda: answer.set_result(ask()))
    return answer.result(5)


def test_a_log_opens_as_its_entries_and_says_what_it_holds(window):
    with prism.headless(window, timeout=30) as app:
        page = _page(window, app)
        assert page.note.value == "Python logging \u00b7 4 entries \u00b7 1 error \u00b7 1 warning"
        assert _told(page, lambda: [page.rows.cell_text(2, col) for col in range(4)]) == ["2027-01-01 16:00:02", "error", "net.link", "10.0.0.2 lost"]
        assert page.has_times.value and page.chart.series_count() == 3


def test_the_words_the_level_and_a_kind_of_messages_choose_the_entries(window):
    with prism.headless(window, timeout=30) as app:
        page = _page(window, app)
        window._post(lambda: _filter(page, "timeouterror"))
        app.wait_until(lambda: _messages(page) == ["10.0.0.2 lost"] and "1 of 4 entries" in page.note.value, 5)
        window._post(lambda: _filter(page, ""))
        window._post(lambda: setattr(page.level, "value", "Warnings and worse"))
        app.wait_until(lambda: _messages(page) == ["10.0.0.2 lost", "91 % full"], 5)
        window._post(lambda: setattr(page.level, "value", "All levels"))
        window._post(lambda: setattr(page.view, "value", PATTERNS))
        app.wait_until(lambda: _messages(page)[:1] == ["connected to <ip>"] and _told(page, lambda: page.rows.cell_text(0, 0)) == "2", 5)
        window._post(lambda: page._opened_row(0))
        app.wait_until(lambda: page.view.value == ENTRIES and len(_messages(page)) == 2 and page.has_only.value, 5)
        window._post(lambda: page._show_only(""))
        app.wait_until(lambda: len(_messages(page)) == 4 and not page.has_only.value, 5)


def test_an_entry_shows_the_lines_under_it_and_opens_its_line(window):
    with prism.headless(window, timeout=30) as app:
        page = _page(window, app)
        window._post(lambda: page.table.reveal(2))
        app.wait_until(lambda: page.has_detail.value and page.detail.text.endswith("TimeoutError: 12 s"), 5)
        window._post(lambda: page._opened_row(3))
        app.wait_until(lambda: window.current_file.value == "app.log", 5)
        app.wait_until(lambda: window._documents["app.log"].caret[0] == 5, 5)


def test_any_file_opens_as_a_log_and_another_format_may_be_chosen(window):
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._open("out.txt"))
        app.wait_until(lambda: window.current_file.value == "out.txt", 5)
        window._post(lambda: window._menu_chosen("Open as Log"))
        app.wait_until(lambda: "page:out.txt" in window._file_pages._pages, 5)
        page = window._file_pages._pages["page:out.txt"]
        app.wait_until(lambda: "4 entries" in page.note.value, 10)
        window._post(lambda: setattr(page.format, "value", "No format"))
        app.wait_until(lambda: page.note.value == "no known format \u00b7 6 entries" and not page.has_times.value, 10)


def test_what_is_written_into_the_log_is_shown(window):
    with prism.headless(window, timeout=30) as app:
        page = _page(window, app)
        with (window.core.workspace.root / "app.log").open("a") as log:
            log.write("2027-01-01 16:00:09,000 ERROR disk: full\n")
        window._post(lambda: window._file_pages.files_changed({"app.log"}))
        app.wait_until(lambda: "5 entries \u00b7 2 errors" in page.note.value, 10)


def test_a_log_that_is_gone_is_said_to_be_shown_as_it_was(window):
    with prism.headless(window, timeout=30) as app:
        page = _page(window, app)
        (window.core.workspace.root / "app.log").unlink()
        window._post(page.read)
        app.wait_until(lambda: page.note.value.startswith("As it was before, not read again:"), 10)
        window._post(lambda: _filter(page, "full"))
        app.wait_until(lambda: "1 of 4 entries" in page.note.value and page.note.value.startswith("As it was before"), 5)


def test_what_is_read_for_a_closed_tab_is_closed(window, monkeypatch):
    begun, go_on, closed = threading.Event(), threading.Event(), []
    read = log_page._read
    monkeypatch.setattr(log_page, "_read", lambda *asked: (begun.set(), go_on.wait(10), read(*asked))[2])
    monkeypatch.setattr(log_page.LogFile, "close", lambda self: closed.append(self))
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._see("app.log"))
        assert begun.wait(10)
        window._post(lambda: window._file_pages.tabs_closed(set()))
        app.wait_until(lambda: not window._file_pages._pages, 5)
        go_on.set()
        app.wait_until(lambda: closed, 10)


def test_the_steps_without_an_entry_are_at_zero_and_the_worst_is_drawn_last():
    at = datetime.datetime(2027, 1, 1, 16, 0, 0)
    later = at + datetime.timedelta(seconds=20)
    drawn = curves(at, later, 5, [Bar(at, "info", 3), Bar(at, "error", 1), Bar(later, "info", 2)])
    assert [(level, counts) for level, _xs, counts in drawn] == [("info", [3, 0, 0, 0, 2]), ("error", [1, 0, 0, 0, 0])]


def test_a_time_since_a_start_is_in_seconds():
    assert said_time(datetime.datetime(1970, 1, 1, 0, 1, 2, 500000)) == "62.500 s"
    assert said_time(datetime.datetime(2027, 1, 1, 16, 0)) == "2027-01-01 16:00:00" and said_time(None) == ""
