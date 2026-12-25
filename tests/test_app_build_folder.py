"""Building before there is a build folder: the form that makes one opens, and Enter is enough."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


@pytest.mark.parametrize(
    "ask",
    [
        lambda w: w._build_chosen("Build"),
        lambda w: w._build_chosen("Build Target…"),
        lambda w: w._run_chosen("Run Target…"),
        lambda w: w._debug.show_targets(),
    ],
)
def test_the_form_opens_when_there_is_nowhere_to_build(window, ask):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: ask(window))
        assert window.setup_popup.open and not window.quick_open.open
        assert window.status.value == "Nothing is built yet: first choose how"


def test_enter_in_the_form_makes_the_folder(window, monkeypatch):
    ran = []
    monkeypatch.setattr(window, "_run_command", lambda command, /, **given: ran.append((command, given["name"])))
    with prism.headless(window, timeout=20) as app:
        app.press_keys(["Ctrl+B"])
        app.wait_until(lambda: window.setup_popup.open, 5)
        app.type_text("mine")  # the name is selected: typing replaces it
        app.press_keys(["Enter"])
        app.wait_until(lambda: ran == [("meson.setup", "mine")] and not window.setup_popup.open, 5)
