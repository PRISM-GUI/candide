from candide.plugins.git_model import Commit, FileChange, GitStatus
from candide.plugins.github_model import PullRequest
from candide.ui.git_view import (
    ADD,
    CHECK_OUT,
    DISCARD,
    NEW_PR,
    REMOVE,
    REVIEW,
    Row,
    branch_summary,
    change_rows,
    letter_tone,
    menu_items,
    row_actions,
    tree_letters,
)


def _status(*files, branch="main", upstream="origin/main", ahead=0, behind=0):
    return GitStatus(branch, upstream, ahead, behind, list(files))


def test_the_branch_shows_ahead_and_behind_only_when_there_are_some():
    assert branch_summary(_status()) == "main"
    assert branch_summary(_status(ahead=2, behind=1)) == "main ↑2 ↓1"
    assert branch_summary(_status(behind=3)) == "main ↓3"
    assert branch_summary(_status(branch="(detached)", upstream="")) == "(detached)"


def test_the_branch_says_when_files_are_conflicted():
    status = _status(
        FileChange("a.py", "U", "U", "conflicted"),
        FileChange("b.py", "U", "U", "conflicted"),
    )
    assert branch_summary(status) == "main · 2 conflicted"


def test_tree_letters_by_path():
    status = _status(
        FileChange("a.py", ".", "M", "modified"),
        FileChange("new.py", "", "", "untracked"),
        FileChange("b.py", "R", ".", "renamed", old_path="old.py"),
    )
    assert tree_letters(status) == {"a.py": "M", "new.py": "?", "b.py": "R"}


def test_rows_list_conflicts_first_then_staged_changes_and_incoming():
    status = _status(
        FileChange("both.py", "M", "M", "modified"),
        FileChange("new.py", "", "", "untracked"),
        FileChange("c.py", "U", "U", "conflicted"),
    )
    incoming = [Commit("0123456789abcdef", "Ann", 0, "fix it")]

    rows = change_rows(status, incoming)

    assert [(row.letter, row.label, row.note) for row in rows] == [
        ("", "Conflicts (1)", ""),
        ("U", "c.py", ""),
        ("", "Staged (1)", ""),
        ("M", "both.py", ""),
        ("", "Changes (2)", ""),
        ("M", "both.py", ""),
        ("?", "new.py", ""),
        ("", "Incoming (1)", ""),
        ("", "  fix it", "Ann, 0123456"),
    ]
    assert rows[0].target is None
    assert rows[1].target == ("file", "c.py", False)
    assert rows[3].target == ("file", "both.py", True)
    assert rows[5].target == ("file", "both.py", False)
    assert rows[8].target == ("commit", "0123456789abcdef")


def test_a_changed_file_shows_its_name_then_its_folder():
    status = _status(FileChange("src/app/a.py", ".", "M", "modified"), FileChange("src/new/", "", "", "untracked"))
    assert [(row.label, row.note) for row in change_rows(status, [])[1:]] == [("a.py", "src/app"), ("new", "src")]


def test_a_letter_has_a_colour_and_a_conflict_the_colour_of_an_error():
    assert [letter_tone(letter) for letter in ("M", "?", "D", "U", "")] == ["modified", "added", "deleted", "error", None]


def test_an_empty_section_is_left_out():
    assert change_rows(_status(), []) == [Row("No changes", None)]


def test_pull_requests_come_last_each_row_naming_its_number():
    pulls = [PullRequest(12, "Fix the parser", "alice", "fix", False, "passing")]
    rows = change_rows(_status(), [], pulls)
    assert [row.label for row in rows] == [
        "Pull Requests (1)",
        "#12 Fix the parser",
    ]
    assert (rows[1].target, rows[1].note, rows[1].checks) == (("pr", 12), "alice", "passing")


def test_a_gh_problem_shows_in_the_pull_requests_section():
    rows = change_rows(_status(), [], "gh is not logged in: run gh auth login")
    assert rows == [
        Row("Pull Requests", None),
        Row("  gh is not logged in: run gh auth login", None),
    ]


def test_no_pull_requests_read_no_section():
    assert change_rows(_status(), [], None) == [Row("No changes", None)]
    assert change_rows(_status(), [], []) == [Row("No changes", None)]


def test_the_menu_of_an_unstaged_file():
    row = Row("  M a.py", ("file", "a.py", False))
    assert menu_items(row) == [
        "Open diff",
        "Open file",
        "Stage",
        "Discard changes",
        "-",
        "Copy path",
        "Show in Files",
    ]


def test_the_menu_of_a_staged_file_says_unstage():
    row = Row("  M a.py", ("file", "a.py", True))
    assert menu_items(row)[2] == "Unstage"


def test_the_menu_of_a_pull_request():
    assert menu_items(Row("#12 Fix", ("pr", 12))) == [
        "Check out",
        "Open in browser",
        "Copy link",
    ]


def test_the_menu_of_a_commit():
    assert menu_items(
        Row("  0123456 fix it — Ann", ("commit", "0123456789abcdef"))
    ) == [
        "Open diff",
        "Copy hash",
    ]


def test_the_headings_offer_their_actions_in_the_menu():
    assert menu_items(Row("Changes (2)", None)) == ["Review changes", "Stage all"]
    assert menu_items(Row("Staged (1)", None)) == ["Review changes", "Unstage all"]
    assert menu_items(Row("Incoming (1)", None)) == []
    assert menu_items(Row("Conflicts (1)", None)) == []
    assert menu_items(Row("No changes", None)) == []
    assert menu_items(Row("Pull Requests (1)", None)) == ["New pull request…"]
    assert menu_items(Row("Pull Requests", None)) == ["New pull request…"]


def test_the_actions_of_an_unstaged_file_row():
    assert row_actions(Row("  M a.py", ("file", "a.py", False))) == [
        ("Discard changes", DISCARD),
        ("Stage", ADD),
    ]


def test_the_actions_of_a_staged_file_row():
    assert row_actions(Row("  M a.py", ("file", "a.py", True))) == [("Unstage", REMOVE)]


def test_the_actions_of_a_pull_request_row():
    assert row_actions(Row("#12 Fix", ("pr", 12))) == [("Check out", CHECK_OUT)]


def test_the_heading_rows_offer_their_actions():
    assert row_actions(Row("Changes (2)", None)) == [("Review changes", REVIEW), ("Stage all", ADD)]
    assert row_actions(Row("Staged (1)", None)) == [("Review changes", REVIEW), ("Unstage all", REMOVE)]
    assert row_actions(Row("Pull Requests (1)", None)) == [
        ("New pull request…", NEW_PR)
    ]
    assert row_actions(Row("Pull Requests", None)) == [("New pull request…", NEW_PR)]


def test_other_rows_have_no_actions():
    assert row_actions(Row("Conflicts (1)", None)) == []
    assert row_actions(Row("Incoming (1)", None)) == []
    assert row_actions(Row("No changes", None)) == []
    assert row_actions(Row("  gh is not logged in: run gh auth login", None)) == []
    assert (
        row_actions(Row("  0123456 fix it — Ann", ("commit", "0123456789abcdef"))) == []
    )
