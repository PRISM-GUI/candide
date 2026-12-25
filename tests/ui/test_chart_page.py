"""A Mermaid chart in a diagram's tab, its picture and its numbers."""

import threading

import pytest

prism = pytest.importorskip("prism")

from candide.core.mermaid import parse
from candide.ui import chart_page
from candide.ui.chart_page import ChartPage, chart_summary, page_text
from candide.ui.diagram_export import ExportMenu
from candide.ui.diagram_tab import DiagramTabs

PIE = 'pie title Pets\n"Cats" : 1\n"Dogs | [x](https://a.b) <hr>" : 3\n'
XY = 'xychart\nx-axis [jan, feb, mar]\nbar "2025" [1, 2.5, 3000]\nline [4]\n'


class Page:
    def __init__(self):
        self.text, self.images = "", {}

    def set_text(self, text, markdown=False):
        assert markdown
        self.text = text

    def set_image(self, address, data, scale):
        self.images[address] = data


def chart(source):
    return parse(source).chart


def drawing():
    return [each for each in threading.enumerate() if each.name == "candide-chart"]


def finish(posted):
    """The jobs the drawing threads posted, done."""
    for thread in drawing():
        thread.join(10)
    jobs, posted[:] = list(posted), []
    for job in jobs:
        job()
    return jobs


def test_the_numbers_stand_under_the_picture():
    lines = page_text(chart(PIE)).splitlines()
    assert lines[0] == "![Pets](chart.svg)"
    assert lines[2:] == [
        "|  | Value | Share |",
        "| --- | --: | --: |",
        "| Dogs \\| \\[x\\]\\(https\\:\\/\\/a\\.b\\) \\<hr\\> | 3 | 75\\.0 \\% |",
        "| Cats | 1 | 25\\.0 \\% |",
    ]
    assert page_text(chart(XY)).splitlines()[2:] == [
        "|  | 2025 | Line 1 |",
        "| --- | --: | --: |",
        "| jan | 1 | 4 |",
        "| feb | 2\\.5 |  |",
        "| mar | 3\\,000 |  |",
    ]


def test_a_long_table_is_cut_and_says_so():
    text = page_text(chart("xychart\nline [" + ",".join(["1"] * 500) + "]"))
    assert text.count("\n| ") == 202 and text.endswith("300 more rows are not shown.\n")


def test_what_a_tab_says_of_a_chart():
    assert chart_summary(chart(PIE)) == "Pie chart, drawn as bars, the largest first"
    assert chart_summary(chart(XY)) == "Chart of 4 values"


def test_only_the_newest_charts_pictures_are_shown(monkeypatch):
    may_draw = threading.Event()

    def draw(svg):
        may_draw.wait(10)
        return (b"pets" if b"Pets" in svg else b"months") + (b", light" if b"#f5f4f0" in svg else b""), 2.0

    monkeypatch.setattr(chart_page, "draw_svg", draw)
    posted, page = [], Page()
    shown = ChartPage(page, posted.append)
    assert shown.hidden.value and not shown.shown.value
    shown.show(chart(PIE))
    shown.show(chart(XY))
    shown.show(chart(XY))  # the same: not drawn again
    assert shown.shown.value and not shown.hidden.value
    assert len(drawing()) == 2
    may_draw.set()
    finish(posted)
    assert page.images == {"chart.svg": b"months"}
    shown.set_light(True)
    shown.set_light(True)
    assert len(finish(posted)) == 1 and page.images == {"chart.svg": b"months, light"}
    shown.show(None)
    assert shown.hidden.value and shown.picture is None


def test_a_chart_that_cannot_be_drawn_keeps_its_numbers(monkeypatch):
    def fails(svg):
        raise ValueError("it takes too long to draw")

    monkeypatch.setattr(chart_page, "draw_svg", fails)
    posted, page = [], Page()
    page.images["chart.svg"] = b"of the chart before"
    ChartPage(page, posted.append).show(chart(PIE))
    finish(posted)
    assert page.images == {"chart.svg": None} and "| Cats |" in page.text


def test_a_right_click_on_a_chart_offers_to_save_it(tmp_path):
    said, opened = [], []

    class Plugin:
        def observe(self, callback):
            return lambda: None

        observe_shown = observe

    class Window(prism.Model):
        def view(self, vb):
            tabs.build(vb, "diagram:x.mmd")

    window = Window()
    tabs = DiagramTabs(
        Plugin(), post=lambda job: job(), open_tab=None, open_at=None, new_document=window.new_document,
        menu_for=lambda diagram_of, title: opened.append(diagram_of) or ExportMenu(diagram_of, title, tmp_path, said.append),
    )
    tabs._show_chart("diagram:x.mmd", chart(PIE))
    prism._texts(window)
    tabs._menus["diagram:x.mmd"].menu.on_open(lambda: said.append("menu"))
    prism._click(window, "Cats", right=True)
    assert said == ["menu"]
    assert opened[0]() is tabs._page("diagram:x.mmd").picture
