"""Files dropped on the window, as the desktop delivers them."""

import prism
import pytest

from test_app_agents import _start, window  # noqa: F401  (fixture)

pytestmark = pytest.mark.timeout(60)


@pytest.fixture(autouse=True)
def _dropped(window):  # noqa: F811
    prism.on_file_drop(window.files_dropped)
    yield
    prism.on_file_drop(None)


def test_dropped_files_open(window, tmp_path, tmp_path_factory):  # noqa: F811
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "notes.txt"
    elsewhere.write_text("far\n")
    with prism.headless(window, timeout=30) as app:
        prism._simulate_file_drop([str(tmp_path / "a.txt")])
        app.wait_until(lambda: window.current_path == "a.txt", 5)
        prism._simulate_file_drop([str(elsewhere)])
        app.wait_until(lambda: window.current_file.value == str(elsewhere), 5)
        assert window._documents[str(elsewhere)].text == "far\n"
        prism._simulate_file_drop([str(tmp_path)])
        app.wait_until(lambda: "is a folder" in window.status.value, 5)


def test_a_dropped_picture_goes_to_the_conversation(window, tmp_path):  # noqa: F811
    (tmp_path / "shot.PNG").write_bytes(b"one")
    with prism.headless(window, timeout=30) as app:
        prism._simulate_file_drop([str(tmp_path / "shot.PNG")])
        app.wait_until(lambda: window.status.value, 5)
        assert window.ag_prompt.value == ""  # no conversation to go to
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        prism._simulate_file_drop([str(tmp_path / "shot.PNG")])
        app.wait_until(lambda: window.ag_prompt.value == "[Image #1] ", 5)
        [picture] = window._agents._images.named("[Image #1]")
        assert (picture.mime, picture.data) == ("image/png", b"one")
