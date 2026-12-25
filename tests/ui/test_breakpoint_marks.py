import pytest

prism = pytest.importorskip("prism")

from candide.core.bookmarks import Bookmarks
from candide.core.breakpoints import Breakpoints
from candide.ui.breakpoint_marks import attach
from candide.ui.open_name import OpenName


def _probe(breakpoints, bookmarks=None):
    class Probe(prism.Model):
        source = prism.document("one\ntwo\nthree\n")

        def view(self, vb):
            vb.code_editor(self.source)

    probe = Probe()
    attach(probe.source, OpenName("a.py"), breakpoints, bookmarks or Bookmarks())
    return probe


def test_a_click_on_a_line_number_toggles_that_lines_breakpoint():
    breakpoints = Breakpoints()
    probe = _probe(breakpoints)

    prism._click(probe, "2")
    assert breakpoints.lines("a.py") == [1]

    prism._click(probe, "2")
    assert breakpoints.lines("a.py") == []


def test_the_editor_starts_with_the_breakpoints_the_file_already_has():
    breakpoints = Breakpoints()
    breakpoints.set_lines("a.py", [0, 2])

    probe = _probe(breakpoints)

    assert [(b, k) for b, k, _t in probe.source.gutter_marks()] == [(0, "breakpoint"), (2, "breakpoint")]


def test_a_bookmark_and_a_breakpoint_on_one_line_each_follow_the_edits():
    breakpoints, bookmarks = Breakpoints(), Bookmarks()
    breakpoints.set_lines("a.py", [1])
    bookmarks.set_lines("a.py", [1, 2])
    probe = _probe(breakpoints, bookmarks)

    assert [(line, kind) for line, kind, _tag in probe.source.gutter_marks()] == [(1, "breakpoint"), (1, "bookmark"), (2, "bookmark")]
    probe.source.replace((0, 0), (0, 0), "zero\n")
    prism._texts(probe)

    assert breakpoints.lines("a.py") == [2] and bookmarks.lines("a.py") == [2, 3]
