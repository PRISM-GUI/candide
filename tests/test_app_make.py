"""A project with a Makefile, in the window, with the real make."""

import shutil

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from test_app_agents import _on_logic_thread

pytestmark = [pytest.mark.timeout(60), pytest.mark.skipif(shutil.which("make") is None or shutil.which("gcc") is None, reason="needs make and gcc")]
MAKEFILE = "app: a.c\n\tgcc -o app a.c\nclean:\n\trm -f app\n"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "Makefile").write_text(MAKEFILE)
    (tmp_path / "a.c").write_text("int main(void) { return 0; }\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _names(window):
    return [target.name for target in window.core.commands.run("make.model").targets]


def test_a_changed_makefile_is_offered_and_runs_only_then(window, tmp_path):
    offered = lambda: window.of_there.value and window.of_text.value.startswith("Makefile changed: the targets")  # noqa: E731
    with prism.headless(window, timeout=40) as app:
        app.wait_until(lambda: "app" in _names(window), 20)
        (tmp_path / "Makefile").write_text("$(shell touch ran)\n" + MAKEFILE + "more: app\n")
        _on_logic_thread(window, app, lambda: window.core.workspace._tell([(str(tmp_path / "Makefile"), "modified")]))
        app.wait_until(offered, 20)
        assert window.of_yes.text == "Ask make" and not (tmp_path / "ran").exists()
        _on_logic_thread(window, app, window._offers._accept)
        app.wait_until(lambda: "more" in _names(window) and not offered(), 20)
        assert (tmp_path / "ran").exists() and not (tmp_path / "app").exists()
