from candide.ui.quick_open import moved, rank

FILES = ["src/app.py", "src/core/workspace.py", "tests/test_app.py", "README.md"]


def test_characters_must_appear_in_order_ignoring_case():
    assert rank(FILES, "WSP") == ["src/core/workspace.py"]
    assert rank(FILES, "pw") == []


def test_a_match_in_the_file_name_beats_one_only_in_folders():
    files = ["c/o/r/e/other.py", "x/core.py"]

    assert rank(files, "core") == ["x/core.py", "c/o/r/e/other.py"]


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


def test_down_from_nothing_selects_the_first_result():
    assert moved(None, "Down", 5) == 0
    assert moved(None, "Up", 5) == 0


def test_arrows_move_by_one_and_pages_by_ten():
    assert moved(2, "Down", 5) == 3
    assert moved(2, "Up", 5) == 1
    assert moved(0, "PageDown", 30) == 10
    assert moved(15, "PageUp", 30) == 5


def test_moving_stops_at_the_ends():
    assert moved(4, "Down", 5) == 4
    assert moved(0, "Up", 5) == 0
    assert moved(3, "PageDown", 5) == 4
    assert moved(3, "PageUp", 5) == 0


def test_moving_in_no_results_selects_nothing():
    assert moved(None, "Down", 0) is None


def test_characters_with_a_meaning_in_patterns_match_themselves():
    files = ["a+b.py", "ab.py", "x(1).py", "x1.py"]

    assert rank(files, "a+") == ["a+b.py"]
    assert rank(files, "(1") == ["x(1).py"]


def test_a_name_match_beats_one_scattered_over_folders():
    assert rank(["src/vi/e/w.cpp", "src/text/view.cpp"], "view")[0] == "src/text/view.cpp"
