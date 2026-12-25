from candide.ui.quick_open import distinct, moved, rank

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



def test_name_matches_beyond_the_limit_are_cut_to_the_limit():
    files = [f"d{n}/item.py" for n in range(6)] + ["item/other.py"]
    ranked = rank(files, "item", limit=3)
    assert len(ranked) == 3
    assert "item/other.py" not in ranked


def test_path_matches_fill_what_the_name_matches_leave_without_repeats():
    files = ["src/widget.py", "widget/x.py", "widget/y.py", "other.py"]
    assert rank(files, "widget", limit=3) == ["src/widget.py", "widget/x.py", "widget/y.py"]
    assert rank(files, "widget", limit=2) == ["src/widget.py", "widget/x.py"]
    assert rank(files, "widget") == ["src/widget.py", "widget/x.py", "widget/y.py"]


def test_a_file_name_with_a_lone_surrogate_still_ranks():
    name = "caf\udce9.txt"
    assert rank([name, "b.py"], "caf") == [name]


def test_hidden_folders_come_last_until_something_is_typed():
    files = [".github/workflows/ci.yml", "README.md", "src/.cache/x", ".gitignore"]
    assert rank(files, "") == ["README.md", ".github/workflows/ci.yml", ".gitignore", "src/.cache/x"]
    assert rank(files, "ci")[0] == ".github/workflows/ci.yml"


def test_rows_said_twice_are_numbered():
    assert distinct(["a", "b", "a", "a (2)", "a"]) == ["a", "b", "a (2)", "a (2) (2)", "a (3)"]


def test_choices_come_in_the_order_given_until_something_is_typed():
    given = ["2026-12-25 Saved", "2026-12-24 Saved", "2026-12-23 As it was"]
    assert rank(given, "", recent=given) == given


def test_what_was_typed_beats_its_letters_scattered_in_a_name():
    files = [".github/workflows/check_for_updates.yml", "tests/test_cache_force_refresh.py", "speasy/core/http.py", "score.py"]

    assert rank(files, "core") == ["score.py", "speasy/core/http.py", "tests/test_cache_force_refresh.py", ".github/workflows/check_for_updates.yml"]
