import os
import tomllib

import pydantic
import pytest

from candide.core.settings import Settings, SettingsError, SettingsStore


def _store(tmp_path, user="", project=""):
    folder = tmp_path / "project"
    (folder / ".candide").mkdir(parents=True)
    if project:
        (folder / ".candide" / "settings.toml").write_text(project)
    file = tmp_path / "user" / "settings.toml"
    if user:
        file.parent.mkdir()
        file.write_text(user)
    return SettingsStore(folder, file)


def test_without_a_file_the_settings_are_the_defaults(tmp_path):
    assert _store(tmp_path).current == Settings()


def test_a_saved_setting_is_read_back_and_told(tmp_path):
    store = _store(tmp_path)
    told = []
    store.observe(told.append)
    store.set("keys", {"window.save": "Ctrl+Alt+S", 'odd "name"\\': "F5"})
    store.set("format_on_save", True)
    again = SettingsStore(tmp_path / "project", store.file).current
    assert again == store.current == told[-1]
    assert again.keys == {"window.save": "Ctrl+Alt+S", 'odd "name"\\': "F5"}
    assert again.format_on_save is True


def test_one_wrong_value_does_not_lose_the_others(tmp_path):
    store = _store(tmp_path, user='theme = "plaid"\nformat_on_save = "yes"\nkeymap = "vscode"\n')
    assert store.current == Settings(keymap="vscode")


def test_a_project_only_sets_what_is_harmless(tmp_path):
    store = _store(
        tmp_path, user='theme = "light"\n',
        project='format_on_save = true\ntheme = "dark"\nkeymap = "vscode"\n[keys]\n"window.save" = "F5"\n',
    )
    assert store.current == Settings(theme="light", format_on_save=True)


def test_a_file_that_does_not_parse_is_ignored_and_never_rewritten(tmp_path):
    store = _store(tmp_path, user="theme = light\n")
    assert store.current == Settings()
    with pytest.raises(SettingsError):
        store.set("theme", "light")
    assert store.file.read_text() == "theme = light\n"


def test_a_wrong_value_is_refused(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(pydantic.ValidationError):
        store.set("theme", "plaid")
    assert not store.file.exists()


def test_what_a_newer_candide_saved_is_kept(tmp_path):
    store = _store(tmp_path, user='tab_size = 4\nrulers = [80, 100]\nborn = 2026-12-22\n[fonts]\neditor = "Mono"\nzoom = {x = 1.5}\n')
    store.set("theme", "light")
    saved = tomllib.loads(store.file.read_text())
    assert saved.pop("born").isoformat() == "2026-12-22"
    assert saved == {"tab_size": 4, "rulers": [80, 100], "theme": "light", "fonts": {"editor": "Mono", "zoom": {"x": 1.5}}}


@pytest.mark.skipif(os.name == "nt", reason="making a link needs a right on Windows")
def test_a_linked_settings_file_stays_a_link(tmp_path):
    store = _store(tmp_path, user='theme = "light"\n')
    real = tmp_path / "dotfiles.toml"
    store.file.rename(real)
    store.file.symlink_to(real)
    store.set("keymap", "vscode")
    assert store.file.is_symlink()
    assert tomllib.loads(real.read_text()) == {"theme": "light", "keymap": "vscode"}
