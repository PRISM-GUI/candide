"""The window with Neovim keys on: a real Neovim, and PRISM's part of the keys when this PRISM has none."""

import threading
import time
from concurrent.futures import Future

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust, user_settings
from candide.ui import editor_keys, neovim_window
from neovim_help import NVIM, needs_nvim
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


class Keys:
    """Stands for `Document.set_key_handler` and the others of a newer PRISM."""

    def __init__(self, monkeypatch):
        self.handlers, self.shapes = {}, {}
        document = prism._prism_ext.BoundDocument
        monkeypatch.setattr(document, "set_key_handler", lambda d, handler: self.handlers.update({id(d): handler}), raising=False)
        monkeypatch.setattr(document, "set_caret_shape", lambda d, shape: self.shapes.update({id(d): shape}), raising=False)

    def press(self, window, app, path, *keys):
        handler = self.handlers[id(window._documents[path])]
        for key in keys:
            told = ("key", key[1:-1]) if key.startswith("[") and len(key) > 2 else ("text", key)
            _on_logic_thread(window, app, lambda told=told: handler(*told))


@pytest.fixture
def keys(monkeypatch):
    if NVIM is not None:
        monkeypatch.setattr(neovim_window, "find", lambda name, **_: NVIM if name == "nvim" else None)
    return Keys(monkeypatch)


@pytest.fixture
def folder(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.txt").write_text("one two\nthree\n")
    (project / "b.txt").write_text("bee\n")
    Trust().trust(project)
    return project


@pytest.fixture
def window(folder):
    made = build_window(open_workspace(folder))
    yield made
    made.close()


def _turn_on(window, app):
    window._post(lambda: window.core.settings.set("neovim", True))
    app.wait_until(lambda: window.nv_there.value, 15)


def _open(window, app, path):
    _on_logic_thread(window, app, lambda: window._open(path))
    app.wait_until(lambda: window._neovim._session is None or window._neovim._session.shown == path, 5)


@needs_nvim
def test_typed_changed_saved_and_closed(window, folder, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        document = window._documents["a.txt"]
        keys.press(window, app, "a.txt", "wciwTWO")
        app.wait_until(lambda: document.text == "one TWO\nthree\n" and window.nv_mode.value == "INSERT", 5)
        assert keys.shapes[id(document)] == "bar"
        keys.press(window, app, "a.txt", "[Esc]")
        app.wait_until(lambda: tuple(document.caret) == (0, 6) and window.nv_mode.value == "NORMAL", 5)
        assert keys.shapes[id(document)] == "block" and window.modified
        assert window.core.documents.get("a.txt").text == "one TWO\nthree\n"
        keys.press(window, app, "a.txt", ":w")
        app.wait_until(lambda: window.status.value.startswith(":w"), 5)
        keys.press(window, app, "a.txt", "[Enter]")
        app.wait_until(lambda: (folder / "a.txt").read_text() == "one TWO\nthree\n" and not window.modified, 5)
        keys.press(window, app, "a.txt", ":e b.txt", "[Enter]")
        app.wait_until(lambda: window.current_path == "b.txt", 5)
        keys.press(window, app, "b.txt", "x", ":wq", "[Enter]")
        app.wait_until(lambda: window.open_files.to_list() == ["a.txt"], 5)
        assert (folder / "b.txt").read_text() == "ee\n"
        app.wait_until(lambda: window.current_path == "a.txt", 5)
        keys.press(window, app, "a.txt", "vj")
        app.wait_until(lambda: tuple(document.selection) == ((0, 6), (1, 5)), 5)


@needs_nvim
def test_keys_typed_while_another_file_opens_are_for_that_file(window, folder, keys, monkeypatch):
    """The keyboard is still in the first file's editor when they are typed, and Neovim is slow."""
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        client = window._neovim._client
        opens = window._neovim.open

        def opens_slowly(path, at):
            client.request("nvim_exec_lua", "vim.wait(600, function() return false end, 600, true)", [])
            opens(path, at)

        monkeypatch.setattr(window._neovim, "open", opens_slowly)
        keys.press(window, app, "a.txt", ":e b.txt", "[Enter]", "x")
        app.wait_until(lambda: window.current_path == "b.txt", 5)
        keys.press(window, app, "a.txt", "x")
        keys.press(window, app, "b.txt", ":wq", "[Enter]")
        app.wait_until(lambda: window.open_files.to_list() == ["a.txt"], 10)
        assert (folder / "b.txt").read_text() == "e\n" and window._documents["a.txt"].text == "one two\nthree\n"


@needs_nvim
def test_a_search_and_neovims_completions_show_in_the_editor(window, folder, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        document = window._documents["a.txt"]
        keys.press(window, app, "a.txt", "/t")
        app.wait_until(lambda: document.uses == [(0, 4, 5), (1, 0, 1)], 5)
        keys.press(window, app, "a.txt", "[Enter]", "0")
        app.wait_until(lambda: tuple(document.caret) == (0, 0) and window._neovim._session.mode == "n", 5)
        assert document.uses == [(0, 4, 5), (1, 0, 1)]
        keys.press(window, app, "a.txt", ":noh", "[Enter]")
        app.wait_until(lambda: not document.uses, 5)
        keys.press(window, app, "a.txt", "ot", "[Ctrl+N]")
        app.wait_until(lambda: document.call_hint == "three  two" and document.text.split("\n")[1] in ("two", "three"), 5)
        keys.press(window, app, "a.txt", "[Esc]")
        app.wait_until(lambda: document.call_hint is None, 5)
        keys.press(window, app, "a.txt", ":%s/e/E/")
        app.wait_until(lambda: window.status.value.startswith(":%s/e/E/") and window._neovim._noted, 5)
        keys.press(window, app, "a.txt", "[Esc]")
        app.wait_until(lambda: not window._neovim._noted, 5)


@needs_nvim
def test_new_files_and_other_names(window, folder, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        keys.press(window, app, "a.txt", ":w copy.txt", "[Enter]")
        app.wait_until(lambda: (folder / "copy.txt").exists() and window.status.value == "copy.txt is written", 5)
        assert (folder / "copy.txt").read_text() == "one two\nthree\n" and window.current_path == "a.txt"
        keys.press(window, app, "a.txt", ":w ../out.txt", "[Enter]")
        app.wait_until(lambda: "not a place in the project" in window.status.value, 5)
        keys.press(window, app, "a.txt", ":w b.txt", "[Enter]")
        app.wait_until(lambda: "exists" in window.status.value, 5)
        keys.press(window, app, "a.txt", ":e ../out.txt", "[Enter]")
        app.wait_until(lambda: "out.txt is not a place in the project" in window.status.value, 5)
        assert not (folder.parent / "out.txt").exists() and (folder / "b.txt").read_text() == "bee\n"
        keys.press(window, app, "a.txt", ":e new.txt", "[Enter]", "inew", "[Esc]", ":w", "[Enter]")
        app.wait_until(lambda: (folder / "new.txt").exists() and (folder / "new.txt").read_text().strip() == "new", 5)
        assert window.current_path == "new.txt" and window._documents["a.txt"].text == "one two\nthree\n"


@needs_nvim
def test_several_carets_type_together_until_esc(window, folder, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        document = window._documents["a.txt"]
        _on_logic_thread(window, app, lambda: document.focus())
        _on_logic_thread(window, app, lambda: document.add_carets("below"))
        app.wait_until(lambda: len(document.selections) == 2, 5)
        taken = []
        _on_logic_thread(window, app, lambda: taken.append(keys.handlers[id(document)]("text", "x")))
        app.type_text("x")
        app.type_text("y")
        app.wait_until(lambda: document.text == "xyone two\nxythree\n" and window.nv_mode.value == "SEVERAL CARETS", 5)
        assert len(document.selections) == 2
        app.press_keys(["Esc"])
        app.wait_until(lambda: len(document.selections) == 1 and window.nv_mode.value == "NORMAL", 5)
        keys.press(window, app, "a.txt", "gg0x")
        app.wait_until(lambda: document.text == "yone two\nxythree\n", 5)
        _on_logic_thread(window, app, lambda: taken.append(keys.handlers[id(document)]("key", "Ctrl+Z")))
        assert taken == [False, True]
        app.wait_until(lambda: document.text == "xyone two\nxythree\n", 5)


@needs_nvim
def test_what_candide_changes_reaches_neovim(window, folder, keys):
    with prism.headless(window, timeout=40) as app:
        _turn_on(window, app)
        _open(window, app, "a.txt")
        document = window._documents["a.txt"]
        _on_logic_thread(window, app, lambda: window.replace_and_save("a.txt", "agent\none two\nthree\n"))
        keys.press(window, app, "a.txt", "ggx")
        app.wait_until(lambda: document.text == "gent\none two\nthree\n", 5)
        keys.press(window, app, "a.txt", "Gx")
        app.wait_until(lambda: document.text == "gent\none two\nhree\n", 5)
        _on_logic_thread(window, app, document.undo)
        keys.press(window, app, "a.txt", "k0x")
        app.wait_until(lambda: document.text == "gent\nne two\nthree\n", 5)
        _on_logic_thread(window, app, lambda: document.set_caret(2, 1))
        keys.press(window, app, "a.txt", "x")
        app.wait_until(lambda: document.text == "gent\nne two\ntree\n", 5)
        (folder / "a.txt").write_text("disk\n")
        keys.press(window, app, "a.txt", ":e!", "[Enter]")
        app.wait_until(lambda: document.text == "disk\n" and not window.modified, 5)


@needs_nvim
def test_a_renamed_file_keeps_its_keys(window, folder, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        keys.press(window, app, "a.txt", "x")
        document = window._documents["a.txt"]
        app.wait_until(lambda: document.text == "ne two\nthree\n", 5)

        def rename():
            (folder / "a.txt").rename(folder / "c.txt")
            window._moves.follow_tabs("a.txt", "c.txt")

        _on_logic_thread(window, app, rename)
        keys.press(window, app, "c.txt", "x")
        app.wait_until(lambda: document.text == "e two\nthree\n", 5)


@needs_nvim
def test_off_again_the_editor_has_its_keys_and_neovim_is_gone(window, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        process, document = window._neovim._client.process, window._documents["a.txt"]
        _on_logic_thread(window, app, window._neovim.toggle)
        app.wait_until(lambda: process.poll() is not None and not window.nv_there.value, 5)
        assert keys.handlers[id(document)] is None and keys.shapes[id(document)] == "bar"
        assert not window.core.settings.current.neovim


@needs_nvim
def test_it_ends_with_the_window(folder, keys):
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=40) as app:
        _turn_on(window, app)
        process = window._neovim._client.process
    window.close()
    assert process.poll() is not None


@needs_nvim
def test_a_window_closed_while_neovim_starts_ends_it(folder, keys, monkeypatch):
    window, started = build_window(open_workspace(folder)), []

    class Client(neovim_window.NeovimClient):
        def __init__(self, *arguments):
            super().__init__(*arguments)
            started.append(self.process)

    monkeypatch.setattr(neovim_window, "NeovimClient", Client)
    window._neovim.apply(window.core.settings.current.model_copy(update={"neovim": True}))
    end = time.monotonic() + 10
    while window._calls.empty() or not started:
        assert time.monotonic() < end
        time.sleep(0.01)
    time.sleep(0.3)
    window.close()
    assert started[0].poll() is not None


@needs_nvim
def test_neovim_ended_by_the_user_says_how_it_comes_back(window, keys):
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        keys.press(window, app, "a.txt", ":qa!", "[Enter]")
        app.wait_until(lambda: window.status.value.startswith("Neovim ended"), 5)
        assert keys.handlers[id(window._documents["a.txt"])] is None
        _on_logic_thread(window, app, window._neovim.toggle)
        app.wait_until(lambda: window.nv_there.value, 15)
        assert window.core.settings.current.neovim


@needs_nvim
@pytest.mark.parametrize("trusted", [True, False])
def test_the_users_configuration_runs_only_in_a_trusted_folder(folder, tmp_path, keys, monkeypatch, trusted):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "nvim").mkdir(parents=True)
    (tmp_path / "config" / "nvim" / "init.lua").write_text("vim.o.exrc = true vim.keymap.set('i', 'jk', '<Esc>')")
    (folder / ".nvim.lua").write_text("vim.g.caught = 1")
    if not trusted:
        monkeypatch.setattr(Trust, "trusts", lambda _self, _root: False)
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=40) as app:
        _open(window, app, "a.txt")
        _turn_on(window, app)
        keys.press(window, app, "a.txt", "i", "j", "k")
        typed = "one two\nthree\n" if trusted else "jkone two\nthree\n"
        app.wait_until(lambda: window.nv_mode.value == ("NORMAL" if trusted else "INSERT") and window._documents["a.txt"].text == typed, 5)
        asked = window._neovim._client.request("nvim_exec_lua", "return {vim.g.candide, vim.g.caught or 0, vim.fn.getcwd()}", [])
        assert asked.result(5) == [1, 0, str(folder.resolve())]
    window.close()


def test_without_neovim_one_line_says_so_and_set_up_lists_it(window, monkeypatch):
    from candide.plugins.project_setup import project_checks

    Keys(monkeypatch)
    monkeypatch.setattr(neovim_window, "find", lambda *_args, **_more: None)
    monkeypatch.setattr("candide.core.setup.find", lambda *_args, **_more: None)
    assert "Neovim" not in [check.title for check in project_checks(window.core)]
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window.core.settings.set("neovim", True))
        app.wait_until(lambda: window.status.value == neovim_window.MISSING, 5)
        assert not window.nv_there.value
        check = next(check for check in project_checks(window.core) if check.title == "Neovim")
        assert check.missing and check.fix is not None


def test_an_older_prism_is_said(window, monkeypatch):
    monkeypatch.setattr(editor_keys, "there", lambda: False)
    with prism.headless(window, timeout=40) as app:
        _on_logic_thread(window, app, lambda: window.core.settings.set("neovim", True))
        app.wait_until(lambda: "newer prism-gui" in window.status.value, 5)


def test_a_project_cannot_turn_it_on(folder):
    (folder / ".candide").mkdir()
    (folder / ".candide" / "settings.toml").write_text("neovim = true\n")
    core = open_workspace(folder)
    assert not core.settings.current.neovim
    core.close()
    assert not (user_settings() / "settings.toml").exists()


class SilentNeovim:
    """Its client and its session: it starts, and never answers."""

    def __init__(self, *_about):
        self.began = Future()

    def begin(self, _root):
        return self.began

    def close(self, *_how):
        pass


def _timers_of(window):
    return [each for each in threading.enumerate() if isinstance(each, threading.Timer) and each.function == window._post]


def test_a_neovim_that_never_answered_does_not_keep_a_closed_window(folder, keys, monkeypatch):
    monkeypatch.setattr(neovim_window, "find", lambda name, **_: "nvim" if name == "nvim" else None)
    for name in ("NeovimClient", "Session"):
        monkeypatch.setattr(neovim_window, name, SilentNeovim)
    window = build_window(open_workspace(folder))
    with prism.headless(window, timeout=40) as app:
        window._post(lambda: window.core.settings.set("neovim", True))
        app.wait_until(lambda: _timers_of(window), 10)
    window.close()
    end = time.monotonic() + 2
    while _timers_of(window) and time.monotonic() < end:
        time.sleep(0.02)
    assert _timers_of(window) == []
