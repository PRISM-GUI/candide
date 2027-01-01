import hashlib
import os
import tomllib

import pydantic
import pytest

from candide.core.settings import Settings, SettingsError, SettingsStore
from candide.core.trust import user_state


def _store(tmp_path, user="", project="", here=""):
    folder = tmp_path / "project"
    (folder / ".candide").mkdir(parents=True)
    if project:
        (folder / ".candide" / "settings.toml").write_text(project)
    file = tmp_path / "user" / "settings.toml"
    if user:
        file.parent.mkdir()
        file.write_text(user)
    here_file = tmp_path / "here" / "settings.toml" if here else None
    if here_file is not None:
        here_file.parent.mkdir()
        here_file.write_text(here)
    return SettingsStore(folder, file, here_file)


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


def test_a_project_says_which_of_its_build_files_are_code(tmp_path):
    assert _store(tmp_path, project='[languages]\ncmake = "primary"\n').current.languages == {"cmake": "primary"}


def test_what_the_user_counts_as_code_stays_beside_what_a_project_does(tmp_path):
    store = _store(tmp_path, user='[languages]\ntoml = "primary"\n', project='[languages]\ncmake = "primary"\n')
    assert store.current.languages == {"cmake": "primary", "toml": "primary"}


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


def _old_choice(store, text):
    old = store.file.with_name("languages.toml")
    old.parent.mkdir(exist_ok=True)
    old.write_text(text)
    return old


def test_the_old_file_of_language_servers_moves_into_the_settings(tmp_path):
    store = _store(tmp_path, user='theme = "light"\n[servers]\ncpp = "ccls"\n')
    old = _old_choice(store, 'python = "ty"\ncpp = "clangd"\nrust = 3\n')

    current = SettingsStore(tmp_path / "project", store.file).current

    assert current.servers == {"python": "ty", "cpp": "ccls"}
    assert tomllib.loads(store.file.read_text()) == {"theme": "light", "servers": current.servers}
    assert not old.exists()


def test_an_old_file_that_cannot_move_is_still_read(tmp_path):
    store = _store(tmp_path, user="theme = light\n")
    old = _old_choice(store, 'python = "ty"\n')

    assert SettingsStore(tmp_path / "project", store.file).current.servers == {"python": "ty"}

    assert old.read_text() == 'python = "ty"\n' and store.file.read_text() == "theme = light\n"
    store.file.write_text('theme = "light"\n')
    assert SettingsStore(tmp_path / "project", store.file).current == Settings(theme="light", servers={"python": "ty"})
    assert not old.exists()


def test_a_line_of_a_table_leaves_the_others(tmp_path):
    store = _store(tmp_path)
    other = SettingsStore(tmp_path / "project", store.file)
    store.set_entry("servers", "python", "ty")
    other.set_entry("servers", "cpp", "ccls")
    assert other.current.servers == {"python": "ty", "cpp": "ccls"}


def test_a_project_does_not_choose_the_programs_that_run(tmp_path):
    store = _store(tmp_path, project='[servers]\npython = "ty"\n[formatters]\npython = "black"\n')
    assert store.current == Settings()


def test_a_value_kept_for_one_project_wins_over_the_users(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    store.set_here("build_jobs", 2)
    assert (store.current.build_jobs, store.here("build_jobs"), store.everywhere("build_jobs")) == (2, 2, 4)
    assert SettingsStore(tmp_path / "project", store.file).current.build_jobs == 2  # another window of it


def test_what_one_project_keeps_is_kept_out_of_the_project_and_of_the_users_file(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    store.set_here("build_jobs", 2)
    assert not store.here_file.is_relative_to(tmp_path / "project")
    assert tomllib.loads(store.here_file.read_text()) == {"build_jobs": 2}
    assert tomllib.loads(store.file.read_text()) == {"build_jobs": 4}


def test_the_file_of_one_projects_settings_is_the_same_each_time(tmp_path):
    store = _store(tmp_path)
    digest = hashlib.sha256(os.fsencode((tmp_path / "project").resolve())).hexdigest()[:16]
    assert store.here_file == user_state() / "settings" / f"{digest}.toml"


def test_another_project_does_not_have_it(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    store.set_here("build_jobs", 2)
    (tmp_path / "other" / ".candide").mkdir(parents=True)
    elsewhere = SettingsStore(tmp_path / "other", store.file)
    assert elsewhere.current.build_jobs == 4
    assert elsewhere.here("build_jobs") is None and elsewhere.everywhere("build_jobs") == 4


def test_none_takes_the_value_of_one_project_back(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    store.set_here("build_jobs", 2)
    store.set_here("build_jobs", None)
    assert store.current.build_jobs == 4 and store.here("build_jobs") is None
    assert tomllib.loads(store.here_file.read_text()) == {}


def test_a_wrong_value_and_another_name_are_refused_for_one_project(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(pydantic.ValidationError):
        store.set_here("build_jobs", 5000)
    with pytest.raises(ValueError, match="theme"):
        store.set_here("theme", "light")
    assert not store.here_file.exists()


def test_a_project_file_cannot_set_the_files_compiled_at_once(tmp_path):
    store = _store(tmp_path, project="build_jobs = 2\n")
    assert store.current.build_jobs == Settings().build_jobs


def test_what_another_window_changed_is_read_again(tmp_path):
    ours, theirs = SettingsStore(tmp_path), SettingsStore(tmp_path)
    told = []
    ours.observe(told.append)
    theirs.set("build_jobs", 2)
    assert ours.current.build_jobs == 0
    ours.read_again()
    ours.read_again()
    assert ours.current.build_jobs == 2 and [each.build_jobs for each in told] == [2]


def test_observers_are_told_when_a_project_keeps_one_of_its_own(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    told = []
    store.observe(told.append)
    store.set_here("build_jobs", 2)
    assert told[-1] == store.current and told[-1].build_jobs == 2


def test_a_broken_file_of_one_project_is_ignored(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    store.here_file.parent.mkdir(parents=True, exist_ok=True)
    store.here_file.write_text("build_jobs = \n")
    assert SettingsStore(tmp_path / "project", store.file).current.build_jobs == 4


def test_setting_the_same_one_everywhere_leaves_the_projects_own_alone(tmp_path):
    store = _store(tmp_path, user="build_jobs = 4\n")
    store.set_here("build_jobs", 2)
    store.set("build_jobs", 8)
    assert (store.current.build_jobs, store.everywhere("build_jobs")) == (2, 8)


def test_the_value_of_everywhere_is_the_users_or_the_usual_one(tmp_path):
    assert _store(tmp_path).everywhere("build_jobs") == Settings().build_jobs
