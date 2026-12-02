from candide.plugins.git_model import (
    Commit,
    FileChange,
    LineChange,
    line_changes,
    parse_log,
    parse_status,
    status_letter,
)

_H = "3582182a1f64c9f6ec59ce981bfe0a59e85f1301"
_H0 = "0000000000000000000000000000000000000000"


def _status(entries, branch="main", upstream="origin/main", ahead=0, behind=0):
    records = ["# branch.oid 018cd46cbe2ac625d787734ea417519e4c7809cd"]
    records.append(f"# branch.head {branch}")
    if upstream:
        records.append(f"# branch.upstream {upstream}")
        records.append(f"# branch.ab +{ahead} -{behind}")
    return "\0".join(records + list(entries)) + "\0"


def test_modified_and_staged_files():
    raw = _status(
        [
            f"1 .M N... 100644 100644 100644 {_H} {_H} a.txt",
            f"1 M. N... 100644 100644 100644 {_H} {_H} staged.txt",
        ]
    )
    status = parse_status(raw)
    assert status.branch == "main"
    assert status.upstream == "origin/main"
    assert status.files == [
        FileChange("a.txt", ".", "M", "modified"),
        FileChange("staged.txt", "M", ".", "modified"),
    ]


def test_paths_with_a_space_and_with_non_ascii():
    raw = _status(
        [
            f"1 .M N... 100644 100644 100644 {_H} {_H} new file.txt",
            f"1 .M N... 100644 100644 100644 {_H} {_H} é.txt",
        ]
    )
    assert [change.path for change in parse_status(raw).files] == [
        "new file.txt",
        "é.txt",
    ]


def test_a_staged_addition_is_added_and_a_worktree_deletion_deleted():
    raw = _status(
        [
            f"1 A. N... 000000 100644 100644 {_H0} {_H} new.txt",
            f"1 .D N... 100644 000000 000000 {_H} {_H0} gone.txt",
        ]
    )
    assert parse_status(raw).files == [
        FileChange("new.txt", "A", ".", "added"),
        FileChange("gone.txt", ".", "D", "deleted"),
    ]


def test_a_rename_keeps_the_old_path_in_the_next_field():
    raw = _status(
        [
            f"2 R. N... 100644 100644 100644 {_H} {_H} R100 c.txt",
            "b.txt",
            "? u.txt",
        ]
    )
    assert parse_status(raw).files == [
        FileChange("c.txt", "R", ".", "renamed", "b.txt"),
        FileChange("u.txt", "", "", "untracked"),
    ]


def test_a_conflict_is_conflicted():
    raw = _status(
        [
            f"u AA N... 000000 100644 100644 100644 {_H0} {_H} {_H} c.txt",
        ]
    )
    status = parse_status(raw)
    assert status.files == [FileChange("c.txt", "A", "A", "conflicted")]
    assert status_letter(status.files[0]) == "U"


def test_ignored_files_are_skipped():
    raw = _status(["! out.o", "? u.txt"])
    assert parse_status(raw).files == [FileChange("u.txt", "", "", "untracked")]


def test_a_detached_head():
    raw = _status([], branch="(detached)", upstream=None)
    status = parse_status(raw)
    assert status.branch == "(detached)"
    assert status.upstream == ""
    assert status.ahead == 0
    assert status.behind == 0


def test_without_an_upstream_there_is_no_ahead_behind():
    raw = _status(["? u.txt"], upstream=None)
    status = parse_status(raw)
    assert status.upstream == ""
    assert status.ahead == 0
    assert status.behind == 0
    assert status.files == [FileChange("u.txt", "", "", "untracked")]


def test_ahead_and_behind():
    raw = _status([], ahead=2, behind=5)
    status = parse_status(raw)
    assert status.upstream == "origin/main"
    assert status.ahead == 2
    assert status.behind == 5


def test_a_repository_without_commits():
    raw = "# branch.oid (initial)\x00# branch.head main\x00? u.txt\x00"
    status = parse_status(raw)
    assert status.branch == "main"
    assert status.files == [FileChange("u.txt", "", "", "untracked")]


def test_parse_log_splits_on_the_field_separator_not_on_pipes():
    raw = (
        "31f1f5e8c0d0b1a2c3d4e5f6a7b8c9d0e1f2a3b4\x1fAda\x1f1700000000\x1ffix the | pipe"
        "\x00"
        "018cd46cbe2ac625d787734ea417519e4c7809cd\x1fBob\x1f1700000100\x1fadd a thing"
        "\x00"
    )
    assert parse_log(raw) == [
        Commit(
            "31f1f5e8c0d0b1a2c3d4e5f6a7b8c9d0e1f2a3b4",
            "Ada",
            1700000000,
            "fix the | pipe",
        ),
        Commit(
            "018cd46cbe2ac625d787734ea417519e4c7809cd", "Bob", 1700000100, "add a thing"
        ),
    ]


def test_line_changes_for_an_insertion():
    assert line_changes("a\nb\n", "a\nx\nb\n") == [LineChange(1, 1, "added")]


def test_line_changes_for_a_deletion():
    assert line_changes("a\nb\nc\n", "a\nb\n") == [LineChange(2, 0, "deleted")]
    assert line_changes("a\nb\nc\n", "a\nc\n") == [LineChange(1, 0, "deleted")]


def test_line_changes_for_a_replacement():
    assert line_changes("a\nb\nc\n", "a\nX\nC\n") == [LineChange(1, 2, "modified")]


def test_line_changes_for_no_change():
    assert line_changes("a\nb\n", "a\nb\n") == []
    assert line_changes("", "") == []


def test_status_letters():
    assert status_letter(FileChange("a", ".", "M", "modified")) == "M"
    assert status_letter(FileChange("a", "A", ".", "added")) == "A"
    assert status_letter(FileChange("a", "D", ".", "deleted")) == "D"
    assert status_letter(FileChange("a", "R", ".", "renamed")) == "R"
    assert status_letter(FileChange("a", "A", "A", "conflicted")) == "U"
    assert status_letter(FileChange("a", "", "", "untracked")) == "?"
