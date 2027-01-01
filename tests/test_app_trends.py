import prism
import pytest

from candide.app import build_window
from candide.core.charts import BUILT_IN, read_charts
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import user_settings
from candide.ui.trends_panel import TRENDS_KEY

AT = Range(Position(0, 0), Position(0, 0))


def _compile(path, seconds):
    return Fact("compile", Location(path, AT), "meson.build", None, value=seconds)


@pytest.fixture
def make(tmp_path):
    windows = []

    def window():
        (tmp_path / "a.c").write_text("int a;\n")
        windows.append(build_window(open_workspace(tmp_path)))
        return windows[-1]

    yield window
    for opened in windows:
        opened.close()


def _labels(window):
    """Each row of the table, its cells by column title."""
    source = window.tr_rows_source
    titles = [source.header(col) for col in range(source.column_count())]
    return [
        {title: source.cell_text(row, col) for col, title in enumerate(titles)} for row in range(source.row_count())
    ]


def test_a_chart_shows_its_rows_then_one_files_history_then_the_file(make):
    window = make()
    facts = window.core.facts
    facts.record("meson.build", [_compile("a.c", 1.0), _compile("b.c", 2.0)])
    with prism.headless(window, timeout=20) as app:
        window.core.commands.run("trends.show", name="Compile time per file")
        app.wait_until(lambda: len(_labels(window)) == 2, 5)
        assert _labels(window)[0]["Path"] == "b.c"
        assert _labels(window)[0]["Share %"] == "66.7" and window.tr_note.value == "2 rows, 3 seconds in all"
        assert window.tr_has_plot.value and window.tr_plot.series_count() == 0  # a bar each
        source = window.tr_rows_source
        assert {source.header(col): source.align_right(col) for col in range(2)} == {"Path": False, "Seconds": True}

        facts.record("meson.build", [_compile("a.c", 4.0)], complete=False)  # shown without asking
        app.wait_until(lambda: _labels(window)[0]["Path"] == "a.c", 5)

        window._post(lambda: window.tr_rows_source.activate(0))
        app.wait_until(lambda: window.tr_title.value == "a.c", 5)
        assert window.tr_in_detail.value
        assert [row["Seconds"] for row in _labels(window)] == ["4", "1"]
        assert "Path" not in _labels(window)[0]  # the title says it

        window._post(lambda: window.tr_rows_source.activate(0))
        app.wait_until(lambda: window.current_path == "a.c", 5)
        window._post(lambda: window._trends._picked(window.tr_chart.value))
        app.wait_until(lambda: not window.tr_in_detail.value and len(_labels(window)) == 2, 5)


def test_a_click_on_a_bar_opens_it_and_a_sort_lasts_until_another_chart(make):
    window = make()
    facts = window.core.facts
    facts.record("meson.build", [_compile("a.c", 1.0), _compile("b.c", 2.0)])
    with prism.headless(window, timeout=20) as app:
        window.core.commands.run("trends.show", name="Compile time per file")
        app.wait_until(lambda: len(_labels(window)) == 2, 5)
        window.tr_rows.sort = (0, False)
        facts.record("meson.build", [_compile("a.c", 4.0)], complete=False)
        app.wait_until(lambda: _labels(window)[0]["Path"] == "a.c", 5)
        assert window.tr_rows.sort == (0, False)

        window._post(lambda: window._trends._open_point(1))  # the second bar: b.c
        app.wait_until(lambda: window.tr_title.value == "b.c", 5)
        assert window.tr_rows.sort is None


def test_an_empty_chart_says_how_to_fill_it(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window.core.commands.run("trends.show", name="Failed tests")
        app.wait_until(lambda: "No whole test run yet" in window.tr_note.value, 5)
        assert not window.tr_has_plot.value


def test_one_run_is_no_plot_and_the_note_says_what_it_needs(make):
    window = make()
    window.core.facts.record("pytest", [_compile("a.c", 1.0)], seconds=1.0)
    with prism.headless(window, timeout=20) as app:
        window.core.commands.run("trends.show", name="Time of whole test runs")
        app.wait_until(lambda: "needs two" in window.tr_note.value, 5)
        assert not window.tr_has_plot.value and window.tr_plot.series_count() == 0
        window.core.facts.record("pytest", [_compile("a.c", 3.0)], seconds=3.0)
        app.wait_until(lambda: window.tr_has_plot.value, 5)
        assert "needs two" not in window.tr_note.value


def test_the_tab_opens_on_the_first_chart_that_has_something(make, tmp_path):
    (tmp_path / "meson.build").write_text("project('a', 'c')\n")
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._post(window._show_trends)
        app.wait_until(lambda: window.tr_note.value == "Nothing kept yet: build the project or run its tests, then look here.", 5)
        assert window.tr_chart.value not in window._trends.names()

        window.core.facts.record("meson.build", [_compile("a.c", 1.0), _compile("b.c", 2.0)], complete=False)
        window._post(window._show_trends)
        app.wait_until(lambda: window.tr_chart.value == "Compile time per file" and len(_labels(window)) == 2, 5)

        window.core.commands.run("trends.show", name="Failed tests")
        app.wait_until(lambda: "No whole test run yet" in window.tr_note.value, 5)
        window._post(window._show_trends)  # the user's choice stays
        window._runner.submit(lambda: None).result(5)
        app.wait_until(lambda: window.tr_chart.value == "Failed tests", 5)


def test_a_query_is_plotted_and_a_wrong_one_refused(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        sql = "select range as n, range * 2 as twice from range(5)"
        assert window.core.commands.run("trends.plot", sql=sql, title="Mine") == 5
        app.wait_until(lambda: window.tr_title.value == "Mine", 5)
        assert window.tr_plot.series_count() == 2
        sql = "select 'job ' || range as name, range / 2.0 as start, 1.0 as seconds from range(3)"
        window.core.commands.run("trends.plot", sql=sql, title="Jobs", kind="timeline")
        app.wait_until(lambda: window.tr_title.value == "Jobs" and window.tr_plot.series_count() == 0, 5)
        assert window.tr_has_plot.value
        with pytest.raises(PermissionError):
            window.core.commands.run("trends.plot", sql="drop table facts")
        with pytest.raises(ValueError, match="no chart named"):
            window.core.commands.run("trends.show", name="nope")


def test_the_users_charts_join_the_list_and_a_broken_file_is_said(make):
    user_settings().mkdir(parents=True, exist_ok=True)
    file = user_settings() / "charts.toml"
    file.write_text('[[chart]]\nname = "Mine"\ny = ["n"]\nsql = "select 1 as n"\n')
    first = make()
    assert "Mine" in first.core.commands.run("trends.charts")
    first.close()
    file.write_text("[[chart]\n")
    window = make()
    assert "Your charts are not used" in window.tr_note.value
    assert "Failed tests" in window.core.commands.run("trends.charts")


def test_trends_is_a_tab_that_opens_once_and_closes(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.c")
        app.wait_until(lambda: window.current_path == "a.c", 5)
        for _ in range(2):
            window._post(lambda: window._menu_bar._view_chosen("Trends"))
        app.wait_until(lambda: window.current_file.value == TRENDS_KEY, 5)
        assert window.open_files.to_list() == ["a.c", TRENDS_KEY]
        assert window.current_path is None  # Save has no file to act on
        window._post(lambda: window.open_files.erase(1))
        app.wait_until(lambda: window.current_path == "a.c", 5)
    window.close()
    make()  # the saved layout names a tab that is not a file


def test_a_chart_has_its_facts_read_and_a_row_opens_its_line(make, tmp_path):
    window = make()
    (tmp_path / "a.c").write_text("int a;\n// one\n// TODO two\n")
    rounds = []

    def read():
        rounds.append(1)
        note = Fact("note", Location("a.c", Range(Position(2, 0), Position(2, 0))), "git.notes", None, "// TODO two", data={"word": "TODO"})
        window.core.facts.replace_source("git.notes", {"a.c": [note] * len(rounds)})
        return len(rounds) < 2  # the first round leaves some

    window.core.fact_readers["notes"] = read
    with prism.headless(window, timeout=20) as app:
        window.core.commands.run("trends.show", name="TODO, FIXME and HACK notes")
        app.wait_until(lambda: len(_labels(window)) == 2 and "Reading" not in window.tr_note.value, 5)
        assert len(rounds) == 2 and _labels(window)[0] == {"Path": "a.c", "Line": "3", "Word": "TODO", "Text": "// TODO two"}
        window._post(lambda: window.tr_rows_source.activate(0))
        app.wait_until(lambda: window.current_path == "a.c" and window._documents["a.c"].caret[0] == 2, 5)


def test_a_reader_that_fails_is_said(make):
    window = make()

    def read():
        raise RuntimeError("git: it timed out")

    window.core.fact_readers["notes"] = read
    with prism.headless(window, timeout=20) as app:
        window.core.commands.run("trends.show", name="Notes over time")
        app.wait_until(lambda: window.tr_note.value == "git: it timed out", 5)


def test_a_project_in_python_has_no_chart_of_compiled_programs(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'a'\nversion = '1'\n")
    (tmp_path / "a.py").write_text("x = 1\n")
    window = build_window(open_workspace(tmp_path))
    try:
        offered = window._trends.names()
        assert offered == list(window.tr_chart.options)
        assert {"Failed tests", "Test coverage, Python", "Problems per file"} <= set(offered)
        assert not [name for name in offered if "build" in name or "Compile" in name or "programs" in name or "git" in name]
        window.core.facts.record("meson.build", [_compile("a.c", 1.0)])
        with prism.headless(window, timeout=20) as app:
            window.core.commands.run("trends.show", name="Compile time per file")  # asked by name: shown all the same
            app.wait_until(lambda: window.tr_chart.value == "Compile time per file" and len(_labels(window)) == 1, 5)
    finally:
        window.close()


def test_a_project_that_compiles_has_them_and_not_those_of_python(tmp_path):
    (tmp_path / "meson.build").write_text("project('a', 'c')\n")
    window = build_window(open_workspace(tmp_path))
    try:
        assert {"Compile time per file", "Code size of the programs", "Test coverage, the build's tests"} <= set(window._trends.names())
        assert "Test coverage, Python" not in window._trends.names()
    finally:
        window.close()


def test_what_a_chart_needs_is_a_word_the_menus_know(make):
    window = make()
    assert {chart.needs for chart in read_charts(BUILT_IN) if chart.needs} <= set(window._menu_bar.needs())
