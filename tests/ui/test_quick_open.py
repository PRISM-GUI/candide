from candide.ui.quick_open import rank

FILES = ["src/app.py", "src/core/workspace.py", "tests/test_app.py", "README.md"]


def test_characters_must_appear_in_order_ignoring_case():
    assert rank(FILES, "WSP") == ["src/core/workspace.py"]
    assert rank(FILES, "pw") == []


def test_a_match_in_the_file_name_beats_one_only_in_folders():
    files = ["core/other.py", "x/core.py"]

    assert rank(files, "core") == ["x/core.py", "core/other.py"]


def test_shorter_paths_win_ties():
    assert rank(["a/b/app.py", "app.py", "a/app.py"], "app") == [
        "app.py",
        "a/app.py",
        "a/b/app.py",
    ]


def test_at_most_fifty_are_shown():
    files = [f"f{index:03}.py" for index in range(80)]

    assert len(rank(files, "f")) == 50
    assert len(rank(files, "")) == 50


def test_an_empty_query_lists_recent_files_then_the_rest_alphabetically():
    recent = ["tests/test_app.py", "README.md", "gone.py"]

    assert rank(FILES, "", recent) == [
        "tests/test_app.py",
        "README.md",
        "src/app.py",
        "src/core/workspace.py",
    ]


def test_nothing_matches_nothing():
    assert rank(FILES, "zzz") == []
