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
