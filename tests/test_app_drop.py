"""Files dropped on the window, as the desktop delivers them."""

import prism
import pytest

from test_app_agents import _focus_prompt, _start, window  # noqa: F401  (fixture)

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
        app.wait_until(lambda: "shot.PNG" in window._agents._attachments.shown(), 5)
        [attached] = window._agents._attachments.attached
        assert (attached.image.mime, attached.image.data) == ("image/png", b"one")
        assert window.ag_prompt.value == ""


def test_any_file_dropped_on_the_prompt_goes_with_it(window, tmp_path):  # noqa: F811
    """As PRISM tells the prompt, then the window, of the same drop."""
    (tmp_path / "notes.txt").write_text("far\n")
    dropped = [str(tmp_path / "notes.txt")]
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        window._post(lambda: (window._agents._attachments.dropped_on_prompt(dropped), window.files_dropped(dropped, 0.0, 0.0)))
        app.wait_until(lambda: "notes.txt" in window._agents._attachments.shown(), 5)
        assert window.current_path != "notes.txt"  # attached, not opened
        prism._simulate_file_drop(dropped)  # elsewhere in the window
        app.wait_until(lambda: window.current_path == "notes.txt", 5)



def test_a_drop_the_prompt_took_long_ago_does_not_hold_the_next_one(window, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.agent_attachments._SAME_DROP_SECONDS", 0.0)
    (tmp_path / "notes.txt").write_text("far\n")
    dropped = [str(tmp_path / "notes.txt")]
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        window._post(lambda: window._agents._attachments.dropped_on_prompt(dropped))  # the window never heard of it
        prism._simulate_file_drop(dropped)
        app.wait_until(lambda: window.current_path == "notes.txt", 5)


def test_a_file_dropped_on_the_prompt_by_prism_goes_with_it(window, tmp_path):  # noqa: F811
    if not hasattr(window.ag_prompt, "simulate_drop"):
        pytest.skip("a PRISM that tells the prompt of a drop")
    (tmp_path / "notes.txt").write_text("far\n")
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        window._post(lambda: window.ag_prompt.simulate_drop([str(tmp_path / "notes.txt")]))
        app.wait_until(lambda: "notes.txt" in window._agents._attachments.shown(), 5)
        assert window.current_path != "notes.txt" and window.ag_prompt.value == ""  # attached, not opened nor written


def test_files_copied_in_a_file_manager_are_attached_when_pasted(window, tmp_path):  # noqa: F811
    if not hasattr(prism, "_set_clipboard_files"):
        pytest.skip("a PRISM that pastes copied files")
    (tmp_path / "notes.txt").write_text("far\n")
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _focus_prompt(window, app)
        prism._set_clipboard_files([str(tmp_path / "notes.txt")], text=str(tmp_path / "notes.txt"))
        prism.paste()
        app.wait_until(lambda: "notes.txt" in window._agents._attachments.shown(), 5)
        assert window.ag_prompt.value == ""  # its path is not written in the prompt


def test_a_file_of_the_tree_given_to_the_prompt_goes_with_it_a_folder_does_not(window, tmp_path):  # noqa: F811
    tree = window.tree_source
    assert tree.drag(0) is None  # the project's folder
    window._agents._files_dragged(tree.drag(tree.id_of("a.txt")), 0, 0)
    assert [each.path for each in window._agents._attachments.attached] == [tmp_path / "a.txt"]


@pytest.mark.xfail(reason="PRISM's _drag_text lays out one frame: the dock's panels come on the second", strict=False)
def test_a_file_dragged_from_the_file_tree_onto_the_prompt_goes_with_it(window, tmp_path):  # noqa: F811
    if not hasattr(prism, "chip"):  # the drags between widgets came with chips
        pytest.skip("a PRISM whose tree rows are dragged onto other widgets")
    window.layout.auto_hidden = [entry for entry in window.layout.auto_hidden if entry["name"] not in ("files", "agents")]
    window.layout.value = {"vertical": False, "sizes": [150.0, 250.0], "parts": [  # beside each other, in 400 pixels
        {"panels": ["files"], "active": 0}, {"panels": ["agents", "start"], "active": 0}]}
    prism._drag_text(window, "a.txt", "Ask the agent: / commands, @ files, # symbols")
    assert [each.path for each in window._agents._attachments.attached] == [tmp_path / "a.txt"]
    assert window._agents._attachments.shown() == "a.txt"
