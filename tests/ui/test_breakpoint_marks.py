import pytest

prism = pytest.importorskip("prism")

from candide.core.breakpoints import Breakpoints
from candide.ui.breakpoint_marks import attach
from candide.ui.open_name import OpenName


def _probe(breakpoints):
    class Probe(prism.Model):
        source = prism.document("one\ntwo\nthree\n")

        def view(self, vb):
            vb.code_editor(self.source)

    probe = Probe()
    attach(probe.source, OpenName("a.py"), breakpoints)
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
