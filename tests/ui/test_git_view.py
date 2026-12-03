from candide.plugins.git_model import Commit, FileChange, GitStatus
from candide.plugins.github_model import PullRequest
from candide.ui.git_view import (
    Row,
    branch_summary,
    change_rows,
    menu_items,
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

    assert [row.label for row in rows] == [
        "Conflicts (1)",
        "  U c.py",
        "Staged (1)",
        "  M both.py",
        "Changes (2)",
        "  M both.py",
        "  ? new.py",
        "Incoming (1)",
        "  0123456 fix it — Ann",
    ]
    assert rows[0].target is None
    assert rows[1].target == ("file", "c.py", False)
    assert rows[3].target == ("file", "both.py", True)
    assert rows[5].target == ("file", "both.py", False)
    assert rows[8].target == ("commit", "0123456789abcdef")


def test_an_empty_section_is_left_out():
    assert change_rows(_status(), []) == [Row("No changes", None)]


def test_pull_requests_come_last_each_row_naming_its_number():
    pulls = [PullRequest(12, "Fix the parser", "alice", "fix", False, "passing")]
    rows = change_rows(_status(), [], pulls)
    assert [row.label for row in rows] == [
        "Pull Requests (1)",
        "  #12 Fix the parser — alice ✓",
    ]
    assert rows[1].target == ("pr", 12)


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
    assert menu_items(Row("  #12 Fix — bob", ("pr", 12))) == [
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


def test_the_changes_heading_offers_stage_all_and_other_headings_nothing():
    assert menu_items(Row("Changes (2)", None)) == ["Stage all"]
    assert menu_items(Row("Staged (1)", None)) == []
    assert menu_items(Row("Incoming (1)", None)) == []
    assert menu_items(Row("No changes", None)) == []
    assert menu_items(Row("Pull Requests", None)) == []
