"""A panel with nothing to show says what will be there, and says it no more once something is."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.ui import hints
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _says(build, words) -> bool:
    """Whether a page of `build` alone says `words`."""

    class Page(prism.Model):
        def view(self, vb):
            build(vb)

    return words[:12] in " ".join(prism._texts(Page()))


def test_a_console_says_what_it_is_for_until_a_line_comes_and_again_once_cleared(window):
    consoles = window._consoles
    run = consoles._output_panel("run", window.run_lines, window.run_output_menu)
    assert _says(run, hints.RUN) and _says(consoles._build_console, hints.SCRIPTING)
    assert _says(window._debug.build_console, hints.DEBUG_CONSOLE) and window._debug._hint.shown.value
    consoles.run_log.write(["hello"])
    assert not _says(run, hints.RUN)
    consoles.menu_choice(window.run_lines, consoles.run_log, "Clear")
    assert _says(run, hints.RUN)


def test_the_symbol_graph_says_how_to_fill_it_until_it_is(window):
    with prism.headless(window, timeout=20) as app:
        assert window._symbol_hint.shown.value
        _on_logic_thread(window, app, window._reveal_symbol_graph)
        app.wait_until(lambda: not window._symbol_hint.shown.value, 5)


def test_the_problems_and_the_search_say_what_will_be_there(window):
    assert _says(window._marks.build_problems, hints.PROBLEMS) and _says(window._search.build, hints.SEARCH)
    window.se_query.value = "nowhere"
    assert not _says(window._search.build, hints.SEARCH)
    window.se_query.value = ""
    assert _says(window._search.build, hints.SEARCH)


def test_a_project_with_programs_is_told_how_to_run_one(tmp_path):
    (tmp_path / "meson.build").write_text("project('a', 'c')\n")
    window = build_window(open_workspace(tmp_path))
    run = window._consoles._output_panel("run", window.run_lines, window.run_output_menu)
    assert "Run Target" in " ".join(prism._texts(type("Page", (prism.Model,), {"view": lambda _self, vb: run(vb)})()))
    window.close()
