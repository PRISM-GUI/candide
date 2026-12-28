from candide.core.recent import RecentFiles, RecentFolders


def test_a_file_moved_to_its_own_name_stays_in_the_list(tmp_path):
    recent = RecentFiles(tmp_path, None)
    recent.add("a.py")
    recent.move("a.py", "a.py")
    assert recent.paths_kept() == ["a.py"]


def test_an_opened_folder_comes_first(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    recent = RecentFolders(tmp_path / "recent.json")
    recent.add(a)
    recent.add(b)
    assert recent.folders() == [b, a]


def test_opening_a_folder_again_moves_it_first_without_a_duplicate(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    recent = RecentFolders(tmp_path / "recent.json")
    recent.add(a)
    recent.add(b)
    recent.add(a / ".")
    assert recent.folders() == [a, b]


def test_at_most_ten_are_kept(tmp_path):
    recent = RecentFolders(tmp_path / "recent.json")
    for n in range(12):
        (tmp_path / str(n)).mkdir()
        recent.add(tmp_path / str(n))
    assert recent.folders() == [tmp_path / str(n) for n in range(11, 1, -1)]


def test_a_folder_that_is_gone_is_not_shown(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    recent = RecentFolders(tmp_path / "recent.json")
    recent.add(a)
    a.rmdir()
    assert recent.folders() == []


def test_a_broken_file_means_no_recent_folders(tmp_path):
    file = tmp_path / "recent.json"
    file.write_text("{not json", encoding="utf-8")
    assert RecentFolders(file).folders() == []


def test_it_is_kept_in_the_user_settings_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path))
    assert RecentFolders().file == tmp_path / "recent.json"
