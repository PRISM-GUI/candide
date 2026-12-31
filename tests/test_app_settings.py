import time
import tomllib

import prism
import pytest

from candide.app import build_window
from candide.core import server_choice, shells, tools
from candide.core.core import open_workspace
from candide.core.location import Position, Range
from candide.core.code_model import TextEdit
from candide.core.trust import user_settings
from candide.ui.agent_transcript import ChatTones, chat_tones, has_bubbles
from candide.ui.settings_window import key_rows, zoomed
from candide.ui import menus


def _settings(text):
    user_settings().mkdir(parents=True, exist_ok=True)
    (user_settings() / "settings.toml").write_text(text)


def _saved():
    return tomllib.loads((user_settings() / "settings.toml").read_text())


@pytest.fixture
def make(tmp_path):
    windows = []

    def window():
        (tmp_path / "a.py").write_text("x = 1\n")
        windows.append(build_window(open_workspace(tmp_path)))
        return windows[-1]

    yield window
    for opened in windows:
        opened.close()


def _row(window, name):
    source = window.st_keys_source
    return next(row for row in range(source.row_count()) if source.cell_text(row, 3) == name)


def _type_key(window, name, text):
    return prism._table_set_cell(window.st_keys_source, _row(window, name), 1, text)


def _focus_editor(window, app):
    window.open_file("a.py")
    app.wait_until(lambda: window.current_path == "a.py", 5)
    document = window._documents["a.py"]
    document.open_find("x")
    app.wait_until(lambda: document.selection == ((0, 0), (0, 1)), 5)
    prism._inject_input(["Esc"], "")
    return document


def test_the_users_key_works_while_typing_and_the_old_one_does_not(make):
    _settings('[keys]\n"window.go_to_file" = "Ctrl+Shift+J"\n')
    window = make()
    with prism.headless(window, timeout=20) as app:
        document = _focus_editor(window, app)
        prism._inject_input(["Ctrl+P"], "")
        time.sleep(0.2)
        assert not window.quick_open.open
        prism._inject_input(["Ctrl+Shift+J"], "")
        app.wait_until(lambda: window.quick_open.open, 5)
        assert document.text == "x = 1\n"


def test_a_preset_gives_its_keys(make):
    _settings('keymap = "vscode"\n')
    window = make()
    with prism.headless(window, timeout=20) as app:
        _focus_editor(window, app)
        prism._inject_input(["F9"], "")
        app.wait_until(lambda: window.core.breakpoints.gutter("a.py"), 5)


def test_a_command_without_a_menu_gets_one_when_the_user_gives_it_a_key(make):
    _settings('[keys]\n"window.update_syntax" = "Ctrl+Alt+U"\n')
    window = make()
    assert window.keys_menu.items == ["window.update_syntax"]
    called = []
    window._command_action = lambda name: lambda: called.append(name)
    prism._press_keys(window, ["Ctrl+Alt+U"])
    assert called == ["window.update_syntax"]


def test_a_wrong_key_in_the_file_does_not_stop_candide(make):
    _settings('[keys]\n"window.save" = "Ctrl+Banana"\n')
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        assert "window.save: Banana is not a key" in window.st_note.value
        assert window.st_keys_source.cell_text(_row(window, "window.save"), 1) == prism.shortcut_text("Ctrl+S")


def test_a_key_typed_in_the_table_is_saved_and_takes_the_key_from_the_other(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        assert _type_key(window, "window.go_to_declaration", "ctrl+b")
        assert _saved()["keys"] == {"window.go_to_declaration": "Ctrl+B"}
        assert window.st_note.value == f"{prism.shortcut_text('Ctrl+B')} was the key of “Build”, which has none now"
        rows = window.st_keys_source
        assert rows.cell_text(_row(window, "meson.build"), 1) == ""
        assert rows.cell_text(_row(window, "window.go_to_declaration"), 2) == "you"
        assert _type_key(window, "window.find_references", "Ctrl+B")  # the user moves it again
        assert _saved()["keys"] == {"window.find_references": "Ctrl+B"}
        assert _type_key(window, "window.find_references", "default")
        assert _saved()["keys"] == {} and window.st_note.value == ""
        assert rows.cell_text(_row(window, "meson.build"), 1) == prism.shortcut_text("Ctrl+B")
        assert not _type_key(window, "window.save", "S")
        assert "typing" in window.st_note.value
        assert not _type_key(window, "window.save", "Ctrl+C")
        assert _type_key(window, "window.save", "")
        assert _saved()["keys"] == {"window.save": ""}


def test_the_choices_are_saved_and_the_theme_changes_at_once(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        assert prism.theme() == "dark"
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        assert (window.st_theme.value, window.st_keymap.value) == ("Dark", "Candide")
        window.st_theme.value = "Light"
        app.wait_until(lambda: prism.theme() == "light", 5)
        window.st_keymap.value = "JetBrains"
        app.wait_until(lambda: _saved().get("keymap") == "jetbrains", 5)
        app.wait_until(lambda: window.st_keys_source.cell_text(_row(window, "meson.build"), 1) == prism.shortcut_text("Ctrl+F9"), 5)
    assert _saved() == {"theme": "light", "keymap": "jetbrains"}


def test_the_saved_theme_is_applied_when_candide_opens(make):
    _settings('theme = "light"\n')
    window = make()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: prism.theme() == "light", 5)


def test_a_settings_file_that_does_not_parse_is_reported_not_lost(make):
    _settings("theme = light\n")
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        window.st_format.value = True
        app.wait_until(lambda: window.st_note.value.startswith("Not saved"), 5)
    assert (user_settings() / "settings.toml").read_text() == "theme = light\n"


def test_a_box_that_could_not_be_kept_shows_what_the_settings_hold(make):
    _settings("theme = light\n")
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        window.st_spelling.value = True
        app.wait_until(lambda: window.st_note.value.startswith("Not saved"), 5)
        app.wait_until(lambda: window.st_spelling.value is False, 5)
    assert not window.core.settings.current.spelling


class _Formats:
    """A code model whose formatter upper-cases the first letter, when `answer` lets it."""

    def __init__(self, window):
        import concurrent.futures

        self.future = concurrent.futures.Future()
        window.core.code_model.formatting_async = lambda *_args: self.future

    def answer(self):
        self.future.set_result([TextEdit("a.py", Range(Position(0, 0), Position(0, 1)), "X")])


def _edited(window, app):
    window.open_file("a.py")
    app.wait_until(lambda: window.current_path == "a.py", 5)
    window._documents["a.py"].set_text("x = 2\n")
    app.wait_until(lambda: window.modified and window.current_text == "x = 2\n", 5)


def test_the_languages_page_says_what_is_found_and_changes_it(make, monkeypatch):
    monkeypatch.setattr(server_choice, "installed", lambda program: program.name in ("basedpyright", "ty", "ruff", "nothing"))
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._post(window._settings.show)
        app.wait_until(lambda: window.st_popup.open, 5)
        server, formatter = window.st_server, window.st_formatter
        assert {"Rust", "Fortran", "C++"} <= set(window.st_language.options)
        window.st_language.value = "Python"
        app.wait_until(lambda: (server.value, formatter.value) == ("basedpyright", "ruff"), 5)
        assert "black (not installed: install)" in formatter.options and "nothing" in formatter.options
        server.value = "ty"
        formatter.value = "nothing"
        app.wait_until(lambda: window.core.settings.current.formatters and window.core.settings.current.servers, 5)
        assert _saved() == {"servers": {"python": "ty"}, "formatters": {"python": "nothing"}}
        app.wait_until(lambda: window.st_note.value == "", 5)
        monkeypatch.setattr(tools, "install", _no_network)
        window.st_language.value = "C++"
        app.wait_until(lambda: server.options == ["clangd (not installed: install)"], 5)
        formatter.value = next(label for label in formatter.options if label.startswith("clang-format"))
        app.wait_until(lambda: "no network" in window.st_note.value, 5)
        assert formatter.value == "nothing"
        window.st_language.value = "Arduino"
        app.wait_until(lambda: len(server.options) == 1 and server.options[0].startswith("arduino-language-server (not installed"), 5)
        assert any(label.startswith("clang-format") for label in formatter.options)
        window.st_language.value = "Python"
        app.wait_until(lambda: server.value == "ty", 5)


def test_a_choice_that_comes_back_shows_and_undoes_no_other_one(make, monkeypatch):
    monkeypatch.setattr(server_choice, "installed", lambda program: program.name in ("basedpyright", "ty", "ruff", "nothing"))
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._post(window._settings.show)
        app.wait_until(lambda: window.st_popup.open, 5)
        picked = []
        window._pick_server = lambda language, name: picked.append(name)  # it takes its time
        window._post(lambda: setattr(window.st_language, "value", "Python"))
        app.wait_until(lambda: window.st_server.value == "basedpyright", 5)
        window._post(lambda: setattr(window.st_server, "value", "ty"))
        app.wait_until(lambda: picked == ["ty"], 5)
        window._post(window._settings._languages.show)  # the formatter's choice is done
        app.wait_until(lambda: window.st_server.value == "basedpyright", 5)
        monkeypatch.setattr(server_choice, "chosen", lambda language: next(each for each in language.servers if each.name == "ty"))
        window._post(window._settings._languages.show)
        app.wait_until(lambda: window.st_server.value == "ty", 5)
        assert picked == ["ty"]


def _no_network(*_args):
    raise tools.InstallError("no network")


def test_a_save_that_cannot_format_says_so(make, tmp_path):
    _settings("format_on_save = true\n")
    window = make()
    formats = _Formats(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window.save_current)
        formats.future.set_exception(RuntimeError("black is not installed"))
        app.wait_until(lambda: window.status.value == "Saved, but not formatted: black is not installed", 5)
        assert (tmp_path / "a.py").read_text() == "x = 2\n"


def test_format_on_save_writes_first_then_again_once_formatted(make, tmp_path):
    _settings("format_on_save = true\n")
    window = make()
    formats = _Formats(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window.save_current)
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "x = 2\n", 5)
        formats.answer()
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "X = 2\n", 5)
        app.wait_until(lambda: not window.modified, 5)


def test_an_edit_made_while_it_formats_is_not_overwritten(make, tmp_path):
    _settings("format_on_save = true\n")
    window = make()
    formats = _Formats(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window.save_current)
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "x = 2\n", 5)
        window._documents["a.py"].set_text("x = 3\n")
        app.wait_until(lambda: window.current_text == "x = 3\n", 5)
        formats.answer()
        time.sleep(0.3)
        assert window._documents["a.py"].text == "x = 3\n"
        assert (tmp_path / "a.py").read_text() == "x = 2\n"


def test_every_action_is_listed_once(make):
    window = make()
    names = [info.name for info in window.core.commands.list()]
    rows = key_rows(window.core.settings.current, names)
    assert len({row.name for row in rows}) == len(rows)
    assert {item.id for item in menus.items()} <= {row.name for row in rows}


def test_a_key_typed_in_the_table_works_at_once(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        assert _type_key(window, "window.go_to_file", "Ctrl+Shift+J")
        assert _type_key(window, "window.update_syntax", "Ctrl+Alt+U")
        app.wait_until(lambda: window.has_own_keys.value, 5)
        assert window.keys_menu.items == ["window.update_syntax"]
        window._post(lambda: setattr(window.st_popup, "open", False))
        app.wait_until(lambda: not window.st_popup.open, 5)

        document = _focus_editor(window, app)
        prism._inject_input(["Ctrl+P"], "")
        time.sleep(0.2)
        assert not window.quick_open.open
        prism._inject_input(["Ctrl+Shift+J"], "")
        app.wait_until(lambda: window.quick_open.open, 5)
        assert document.text == "x = 1\n"


def test_the_first_start_offers_the_settings_in_one_line(make):
    window = make()
    window.welcome()
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: window.of_there.value and "First time here?" in window.of_text.value, 5)
        assert window.of_no.text == "No, thanks"
        window.of_yes.value += 1
        app.wait_until(lambda: window.st_popup.open and not window.of_there.value, 5)


def test_the_zoom_goes_by_steps_and_is_kept(make):
    window = make()
    run = lambda name: window._post(lambda: window.core.commands.run(name))
    with prism.headless(window, timeout=20) as app:
        run("window.zoom_in")
        app.wait_until(lambda: prism._zoom() == pytest.approx(1.1) and window.status.value == "Zoom: 110%", 5)
        assert _saved()["zoom"] == 110
        window.st_zoom.value = "150%"
        app.wait_until(lambda: prism._zoom() == pytest.approx(1.5), 5)
        run("window.zoom_out")
        app.wait_until(lambda: window.st_zoom.value == "125%", 5)
        run("window.zoom_reset")
        app.wait_until(lambda: prism._zoom() == pytest.approx(1), 5)


def test_numbers_are_chosen_and_one_written_by_hand_is_kept(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window.core.settings.set("memory_alert_percent", 60)
        window._post(window._settings.show)
        app.wait_until(lambda: window.st_memory_alert_percent.value == "60", 5)
        assert window.st_tab_size.value == "4" and window.st_cpu_alert_minutes.value == "30 minutes"
        window.st_cpu_alert_minutes.value = "Never"
        window.st_tab_size.value = "2"
        app.wait_until(lambda: _saved().get("tab_size") == 2 and _saved().get("cpu_alert_minutes") == 0, 5)
        assert _saved()["memory_alert_percent"] == 60


def test_how_many_agents_agents_start_is_chosen(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._post(window._settings.show)
        app.wait_until(lambda: window.st_agents_at_once.value == "4 at most" and window.st_agent_levels.value == "2 levels", 5)
        window.st_agents_at_once.value = "2 at most"
        window.st_agent_levels.value = "Workers only"
        app.wait_until(lambda: _saved().get("agents_at_once") == 2 and _saved().get("agent_levels") == 1, 5)


@pytest.mark.parametrize("now, steps, then", [(100, 1, 110), (100, -1, 90), (120, 1, 125), (120, -1, 110), (300, 1, 300), (50, -1, 50)])
def test_the_steps_of_the_zoom(now, steps, then):
    assert zoomed(now, steps) == then


def test_the_files_compiled_at_once_of_one_project_are_its_own(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        assert (window.st_build_jobs.value, window.st_build_jobs_here.value) == ("As many as the machine can", "As everywhere")
        window.st_build_jobs.value = "2 at most"
        app.wait_until(lambda: window.core.settings.everywhere("build_jobs") == 2, 5)
        window.st_build_jobs_here.value = "3 at most"
        app.wait_until(lambda: window.core.settings.current.build_jobs == 3, 5)
        assert _saved() == {"build_jobs": 2}
        assert tomllib.loads(window.core.settings.here_file.read_text()) == {"build_jobs": 3}
        assert window.st_build_jobs.value == "2 at most"  # it says what is so everywhere
        window.st_build_jobs.value = "3 at most"  # the same as here: still to be kept for the others
        app.wait_until(lambda: _saved() == {"build_jobs": 3}, 5)
        window.st_build_jobs.value = "2 at most"
        app.wait_until(lambda: _saved() == {"build_jobs": 2}, 5)
        window.st_build_jobs_here.value = "As everywhere"
        app.wait_until(lambda: window.core.settings.current.build_jobs == 2, 5)
        assert window.core.settings.here("build_jobs") is None and _saved() == {"build_jobs": 2}


def test_a_save_does_what_the_editorconfig_asks(make, tmp_path):
    window = make()
    (tmp_path / ".editorconfig").write_text("[*.py]\ntrim_trailing_whitespace = true\ninsert_final_newline = true\n")
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        window._documents["a.py"].set_text("x = 2  \ny = 3")
        app.wait_until(lambda: window.modified, 5)
        window._post(window.save_current)
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "x = 2\ny = 3\n", 5)
        app.wait_until(lambda: not window.modified and window.current_text == "x = 2\ny = 3\n", 5)


def test_brackets_close_as_they_are_typed_unless_the_settings_say_no(tmp_path):
    (tmp_path / "a.py").write_text("f\n", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            document.set_caret(0, 1)
            app.wait_until(lambda: document.caret == (0, 1), 5)
            app.type_text("(")
            app.wait_until(lambda: document.text == "f()\n", 5)
            window._settings.show()
            window.st_close_pairs.value = False
            app.wait_until(lambda: not window.core.settings.current.close_pairs, 5)
            window.st_popup.open = False
            document.set_caret(0, 2)
            app.wait_until(lambda: document.caret == (0, 2) and not window.st_popup.open, 5)
            app.type_text("[")
            app.wait_until(lambda: document.text == "f([)\n", 5)
    finally:
        window.close()


def test_an_editorconfig_that_changes_is_read_again(make, tmp_path):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        assert window._indents["a.py"].width == 4
        (tmp_path / ".editorconfig").write_text("[*]\nindent_size = 2\n")
        app.wait_until(lambda: window._indents["a.py"].width == 2, 10)
        (tmp_path / ".editorconfig").unlink()
        app.wait_until(lambda: window._indents["a.py"].width == 4, 10)


def test_the_font_of_code_is_chosen_among_the_machines_and_shows_at_once(make, monkeypatch):
    shown = []
    monkeypatch.setattr(prism, "mono_fonts", lambda: {"Hack": "hack.ttf", "Iosevka": "iosevka.ttf"})
    monkeypatch.setattr(prism, "set_mono_font", shown.append)
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_font.options == ["Candide's own", "Hack", "Iosevka"], 5)
        assert window.st_font.value == "Candide's own" and not user_settings().joinpath("settings.toml").exists()
        for name, file in (("Hack", "hack.ttf"), ("Iosevka", "iosevka.ttf"), ("Candide's own", "")):
            window.st_font.value = name
            app.wait_until(lambda: shown and shown[-1] == file, 5)
        assert _saved()["font"] == "" and shown == ["hack.ttf", "iosevka.ttf", ""]


@pytest.mark.skipif(not prism.has_terminal, reason="no terminal in this build of PRISM")
def test_the_shell_of_terminals_is_chosen_among_the_machines(make, monkeypatch):
    monkeypatch.setattr(shells, "installed", lambda _project: ["bash", "fish"])
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_shell.options == ["The system's own", "bash", "fish"], 5)
        assert window.st_shell.value == "The system's own"
        window.st_shell.value = "fish"
        app.wait_until(lambda: window.core.settings.current.shell == "fish", 5)
        window.st_shell.value = "The system's own"
        app.wait_until(lambda: _saved()["shell"] == "", 5)


def test_a_project_cannot_choose_the_shell(make, tmp_path):
    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / "settings.toml").write_text('shell = "evil"\n')
    assert make().core.settings.current.shell == ""


def test_a_font_this_machine_lost_stays_the_one_chosen(make, monkeypatch):
    shown = []
    monkeypatch.setattr(prism, "mono_fonts", lambda: {"Hack": "hack.ttf"})
    monkeypatch.setattr(prism, "set_mono_font", shown.append)
    _settings('font = "Gone"\n')
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_font.options == ["Candide's own", "Gone", "Hack"], 5)
        assert window.st_font.value == "Gone" and _saved() == {"font": "Gone"} and set(shown) <= {""}


def test_prose_wraps_code_does_not_and_the_user_decides_for_a_file(make, tmp_path):
    (tmp_path / "a.md").write_text("words\n")
    window = make()
    with prism.headless(window, timeout=20) as app:
        for name in ("a.py", "a.md"):
            window.open_file(name)
            app.wait_until(lambda: window.current_path == name, 5)
        code, prose = window._documents["a.py"], window._documents["a.md"]
        app.wait_until(lambda: (code.wrap, prose.wrap) == (False, True), 5)
        window._post(lambda: window.core.commands.run("window.wrap_lines"))
        app.wait_until(lambda: prose.wrap is False, 5)
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        window.st_wrap.value = "In every file"
        app.wait_until(lambda: code.wrap is True, 5)
        assert prose.wrap is False and _saved() == {"wrap": "always"}


class _Imports:
    """A code model that puts a line first, when `answer` lets it."""

    def __init__(self, window):
        import concurrent.futures

        self.future = concurrent.futures.Future()
        window.core.code_model.organize_imports_async = lambda _path: self.future

    def answer(self, path="a.py"):
        self.future.set_result([TextEdit(path, Range(Position(0, 0), Position(0, 0)), "import os\n")])


def test_organize_imports_is_one_step_of_undo(make, tmp_path):
    window = make()
    imports = _Imports(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        app.press_keys(["Shift+Alt+O"])
        imports.answer()
        app.wait_until(lambda: window._documents["a.py"].text == "import os\nx = 2\n", 5)
        assert window.status.value == "Imports organized" and window.modified
        window._post(window._documents["a.py"].undo)
        app.wait_until(lambda: window._documents["a.py"].text == "x = 2\n", 5)


def test_a_file_typed_in_meanwhile_is_not_organized(make):
    window = make()
    imports = _Imports(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window._tidy_code.organize_imports)
        app.wait_until(lambda: imports.future._done_callbacks, 5)
        window._documents["a.py"].set_text("x = 3\n")
        app.wait_until(lambda: window.current_text == "x = 3\n", 5)
        imports.answer()
        app.wait_until(lambda: "meanwhile" in window.status.value, 5)
        assert window._documents["a.py"].text == "x = 3\n"


def test_a_save_organizes_the_imports_then_formats_when_the_settings_say_so(make, tmp_path):
    _settings("format_on_save = true\norganize_imports_on_save = true\n")
    window = make()
    imports, formats = _Imports(window), _Formats(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window.save_current)
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "x = 2\n", 5)
        imports.answer()
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "import os\nx = 2\n", 5)
        formats.answer()
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "Xmport os\nx = 2\n", 5)
        app.wait_until(lambda: not window.modified, 5)


def test_imports_that_cannot_be_organized_do_not_hold_the_format_back(make, tmp_path):
    _settings("format_on_save = true\norganize_imports_on_save = true\n")
    window = make()
    imports, formats = _Imports(window), _Formats(window)
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window.save_current)
        imports.future.set_exception(RuntimeError("ruff is not installed"))
        app.wait_until(lambda: "imports were left as they are: ruff is not installed" in window.status.value, 5)
        formats.answer()
        app.wait_until(lambda: (tmp_path / "a.py").read_text() == "X = 2\n", 5)


def test_a_save_leaves_the_imports_unless_the_settings_say_so(make):
    window = make()
    window.core.code_model.organize_imports_async = lambda _path: pytest.fail("not asked for")
    with prism.headless(window, timeout=20) as app:
        _edited(window, app)
        window._post(window.save_current)
        app.wait_until(lambda: not window.modified, 5)


def test_the_tone_of_each_kind_of_message_in_an_agents_chat_is_chosen(make):
    window = make()
    with prism.headless(window, timeout=20) as app:
        window._menu_chosen("Settings…")
        app.wait_until(lambda: window.st_popup.open, 5)
        assert (window.st_chat_you_tone.value, window.st_chat_thinking_tone.value) == ("Information", "Muted")
        window.st_chat_you_tone.value = "None"
        window.st_chat_candide_tone.value = "Warning"
        app.wait_until(lambda: _saved() == {"chat_you_tone": "none", "chat_candide_tone": "warning"}, 5)
        assert chat_tones(window.core.settings.current) == ChatTones("", "warning", "muted", bubbles=has_bubbles())
