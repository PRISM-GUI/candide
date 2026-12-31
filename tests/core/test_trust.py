import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from candide.core import trust as trust_module
from candide.core.trust import Trust, user_settings


def test_a_folder_is_not_trusted_until_the_user_says_so(tmp_path):
    trust = Trust(tmp_path / "settings" / "trusted.json")
    project = tmp_path / "project"
    project.mkdir()

    assert not trust.trusts(project)
    trust.trust(project)
    assert trust.trusts(project)
    assert Trust(tmp_path / "settings" / "trusted.json").trusts(project)  # kept


def test_trusting_a_folder_trusts_the_folders_inside_it(tmp_path):
    trust = Trust(tmp_path / "trusted.json")
    (tmp_path / "work" / "sub").mkdir(parents=True)
    (tmp_path / "workshop").mkdir()
    trust.trust(tmp_path / "work")

    assert trust.trusts(tmp_path / "work" / "sub")
    assert not trust.trusts(tmp_path / "workshop")  # a name that starts the same is not inside


def test_an_unreadable_settings_file_trusts_nothing(tmp_path):
    (tmp_path / "trusted.json").write_text("{not json")
    assert not Trust(tmp_path / "trusted.json").trusts(tmp_path)


def test_the_settings_live_outside_any_project(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path / "mine"))
    assert user_settings() == tmp_path / "mine"


def test_a_folder_to_ask_about_is_not_trusted_with_the_one_holding_it(tmp_path):
    trust = Trust(tmp_path / "settings" / "trusted.json")
    clone = tmp_path / "work" / "clone"
    trust.trust(tmp_path / "work")
    trust.ask_about(clone)
    assert not trust.trusts(clone) and not trust.trusts(clone / "sub")
    assert trust.trusts(tmp_path / "work" / "mine")
    trust.trust(clone)
    assert trust.trusts(clone / "sub")


def test_what_comes_from_elsewhere_does_not_get_the_trust_its_folder_had(tmp_path):
    trust = Trust(tmp_path / "settings" / "trusted.json")
    gone, inside = tmp_path / "tool", tmp_path / "tool" / "sub"
    trust.trust(gone)
    trust.trust(inside)
    trust.ask_about(gone)
    assert not trust.trusts(gone) and not trust.trusts(inside)


def test_an_unreadable_list_of_folders_to_ask_about_trusts_nothing(tmp_path):
    trust = Trust(tmp_path / "settings" / "trusted.json")
    trust.trust(tmp_path / "work")
    (tmp_path / "settings" / "ask.json").write_text("[broken")
    assert not trust.trusts(tmp_path / "work" / "clone")
    with pytest.raises(ValueError):
        trust.ask_about(tmp_path / "other")
    assert (tmp_path / "settings" / "ask.json").read_text() == "[broken"


def test_the_folders_below_that_need_an_answer_of_their_own(tmp_path):
    trust = Trust(tmp_path / "settings" / "trusted.json")
    root = tmp_path / "work"
    trust.ask_about(root)
    trust.trust(root)
    assert not trust.needs_its_own(root)("clone")
    trust.ask_about(root / "clone")
    apart = trust.needs_its_own(root)
    assert apart("clone") and apart("clone/sub") and not apart("mine") and not apart("")
    trust.trust(root / "clone")
    assert not trust.needs_its_own(root)("clone/sub")
    (tmp_path / "settings" / "ask.json").write_text("[broken")
    assert trust.needs_its_own(root)("mine")


def test_no_answer_is_lost_when_several_come_at_once(tmp_path, monkeypatch):
    """One lost would leave a folder that came from elsewhere with the trust of the one holding it."""
    monkeypatch.setattr(trust_module, "_write", lambda *args, write=trust_module._write: (time.sleep(0.005), write(*args)))
    trust = Trust(tmp_path / "trusted.json")
    trust.trust(tmp_path)
    folders = [tmp_path / f"new{number}" for number in range(12)]
    with ThreadPoolExecutor(12) as together:
        list(together.map(trust.ask_about, folders))
    assert not any(map(trust.trusts, folders))
