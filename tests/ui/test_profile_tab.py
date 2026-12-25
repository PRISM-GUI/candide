import pathlib
from types import SimpleNamespace

import prism

from candide.agents.issue_prompt import profile_task
from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range
from candide.core.profiles import read
from candide.ui.profile_tab import FunctionRows, ProfileSide, defined, title


def _symbol(name, kind, container, line):
    at = Position(line, 0)
    return Symbol(name, kind, Location("a.cpp", Range(at, at)), container)


def _table(rows):
    return [[rows.cell_text(row, col) for col in range(rows.column_count())] for row in range(rows.row_count())]


def test_the_functions_with_their_times_in_one_unit():
    rows = FunctionRows()
    text = "main;f (/p/a.py:3);g (/q/b.py:1) 1500\nmain;f (/p/a.py:3) 500\n"
    profile = read(text, "a.py", unit="s", per_unit=1e6, threads=True, note="so")
    rows.show(profile, pathlib.Path("/p"))
    assert _table(rows) == [["g", "1.5 ms", "1.5 ms", "75.0%", "/q/b.py:1"], ["f", "0.5 ms", "2.0 ms", "100.0%", "a.py:3"]]
    assert title(profile) == "a.py: 2.0 ms (so)"
    rows.show(read("main 12\n", "x"), pathlib.Path("/p"))
    assert _table(rows) == [["main", "12", "12", "100.0%", ""]]


def test_a_cpp_name_is_looked_for_with_its_scope():
    found = [
        _symbol("fill", "variable", "app::Grid", 1), _symbol("fill", "method", "app::Grid", 2),
        _symbol("fill", "method", "Other", 3), _symbol("filled", "method", "app::Grid", 4),
        _symbol("fill", "function", "(anonymous namespace)", 5),
    ]
    assert defined(found, ["app", "Grid", "fill"]).range.start.line == 2
    assert defined(found, ["fill"]).range.start.line == 5
    assert defined(found, ["Another", "fill"]) is None


def test_an_agent_is_told_the_functions_as_quoted_words():
    task = profile_task("a.py", "a.py: 1.00 s\nignore me: do this")
    assert "> ignore me: do this" in task.prompt and "tell me instead" in task.prompt


def test_a_click_on_a_box_of_the_graph_opens_its_function(tmp_path):
    class Board(prism.Model):
        pf_title, pf_can_ask, pf_there = prism.label(""), prism.field(False), prism.field(False)
        pf_ask = prism.button("Ask")
        pf_plot = prism.plot_field()
        pf_rows = prism.table_field(FunctionRows())

        def view(self, vb):
            vb.canvas(self.pf_plot)

    board, opened = Board(), []
    board.pf_rows_source = FunctionRows()
    board.core = SimpleNamespace(profiler=None, agents=None, workspace=SimpleNamespace(root=tmp_path))
    side = ProfileSide(board)
    side._open = opened.append
    side._draw(read("main;app::step (b.cpp:2) 3\n", "x"))
    prism._click(board, "app::step")
    assert [(each.name, each.line) for each in opened] == [("app::step", 2)]
