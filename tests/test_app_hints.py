"""A panel with nothing to show says what will be there, and says it no more once something is."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def test_a_console_says_what_it_is_for_until_a_line_comes_and_again_once_cleared(window):
    hint = window._consoles._hints["run"]
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: hint.shown.value, 5)
        window._consoles.run_log.write(["hello"])
        app.wait_until(lambda: not hint.shown.value, 5)
        _on_logic_thread(window, app, lambda: window._consoles.menu_choice(window.run_lines, window._consoles.run_log, "Clear"))
        app.wait_until(lambda: hint.shown.value, 5)
        assert window._debug._hint.shown.value and window._debug._console_hint.shown.value


def test_the_symbol_graph_says_how_to_fill_it_until_it_is(window):
    with prism.headless(window, timeout=20) as app:
        assert window._symbol_hint.shown.value
        _on_logic_thread(window, app, window._reveal_symbol_graph)
        app.wait_until(lambda: not window._symbol_hint.shown.value, 5)
