import os
import subprocess
import sys

import pytest

from candide.agents.review import (
    AGENT_CHANGED,
    CONFLICT,
    NOT_ALONE,
    STALE_SAVE,
    changes,
    drop,
    drop_file,
    is_plain_relative,
    keep,
    keep_all,
    keep_file,
    write_agent_file,
)
from candide.agents.worktree import create, merge

LINES = "".join(f"line {n}\n" for n in range(1, 11))


def _git(root, *args):
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _written(path, text):
    """A file of a repository, with the line endings git keeps in it: Windows writes `\\r\\n` by itself, where a commit holds `\\n`."""
    path.write_text(text, newline="\n")


def _repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "core.autocrlf", "false")  # as Git for Windows is set up, a checkout would end lines otherwise
    _written(root / "a.txt", LINES)
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    return root


@pytest.fixture
def repo(tmp_path):
    return _repo(tmp_path)


def _edit(path, name, old, new):
    """A line of a file of a worktree, as git checked it out: Windows keeps `\\r\\n` in it."""
    file = path / name
    data = file.read_bytes()
    ending = "\r\n" if b"\r\n" in data else "\n"
    file.write_bytes(data.replace(old.replace("\n", ending).encode(), new.replace("\n", ending).encode()))


def _seen(repo, wt, path):
    return next(file for file in changes(repo, wt) if file.path == path)


@pytest.fixture
def agent(repo):
    """Two separate hunks in a.txt: line 2 replaced, line 9 removed."""
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "two\n")
    _edit(wt.path, "a.txt", "line 9\n", "")
    return wt


def test_changes_lists_pending_hunks(repo, agent):
    [file] = changes(repo, agent)

    assert (file.path, file.kind, file.conflicts) == ("a.txt", "modified", frozenset())
    assert [(h.removed, h.added) for h in file.hunks] == [
        (("line 2",), ("two",)),
        (("line 9",), ()),
    ]


def test_uncommitted_and_untracked_agent_files_count(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 1\n", "one\n")
    _git(wt.path, "commit", "-am", "agent work")
    _edit(wt.path, "a.txt", "line 5\n", "five\n")
    (wt.path / "new.txt").write_text("fresh\n")

    files = {f.path: f for f in changes(repo, wt)}

    assert set(files) == {"a.txt", "new.txt"}
    assert len(files["a.txt"].hunks) == 2
    assert files["new.txt"].kind == "new"
    assert files["new.txt"].hunks[0].added == ("fresh",)


def test_keep_applies_one_hunk_only(repo, agent):
    [file] = changes(repo, agent)

    ok, message = keep(repo, agent, file.hunks[1])

    assert ok, message
    assert (repo / "a.txt").read_text() == LINES.replace("line 9\n", "")


def test_kept_hunk_leaves_the_list(repo, agent):
    [file] = changes(repo, agent)
    keep(repo, agent, file.hunks[1])

    [after] = changes(repo, agent)

    assert [h.added for h in after.hunks] == [("two",)]
    assert after.conflicts == frozenset()


def test_keep_in_any_order_lands_each_insertion_right(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "line 2\nA\n")
    _edit(wt.path, "a.txt", "line 8\n", "line 8\nB\n")
    [file] = changes(repo, wt)

    assert keep(repo, wt, file.hunks[1])[0]
    [file] = changes(repo, wt)
    assert keep(repo, wt, file.hunks[0])[0]

    expected = LINES.replace("line 2\n", "line 2\nA\n").replace("line 8\n", "line 8\nB\n")
    assert (repo / "a.txt").read_text() == expected
    assert changes(repo, wt) == []


def test_inserted_blank_line_is_not_mistaken_for_kept(repo):
    _written(repo / "a.txt", "a\n\nb\nc\n")
    _git(repo, "commit", "-am", "blank")
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "c\n", "c\n\n")

    [file] = changes(repo, wt)

    assert len(file.hunks) == 1 and file.conflicts == frozenset()
    assert keep(repo, wt, file.hunks[0])[0]
    assert (repo / "a.txt").read_text() == "a\n\nb\nc\n\n"
    assert changes(repo, wt) == []


def test_keep_refuses_a_conflict(repo, agent):
    _written(repo / "a.txt", LINES.replace("line 2\n", "mine\n"))
    [file] = changes(repo, agent)

    assert file.conflicts == frozenset({0})
    result = keep(repo, agent, file.hunks[0])

    assert result == (False, "you changed these lines too")
    assert (repo / "a.txt").read_text() == LINES.replace("line 2\n", "mine\n")


def test_drop_removes_the_hunk_from_the_worktree(repo, agent):
    [file] = changes(repo, agent)

    ok, message = drop(repo, agent, file.hunks[0])

    assert ok, message
    assert (agent.path / "a.txt").read_text() == LINES.replace("line 9\n", "")
    [after] = changes(repo, agent)
    assert [h.removed for h in after.hunks] == [("line 9",)]


def test_drop_of_a_deletion_puts_the_lines_back_after_an_earlier_change(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "line 2\nextra\n")
    _edit(wt.path, "a.txt", "line 9\n", "")
    [file] = changes(repo, wt)

    assert drop(repo, wt, file.hunks[1])[0]

    assert (wt.path / "a.txt").read_text() == LINES.replace("line 2\n", "line 2\nextra\n")


def test_dropped_hunk_stays_out_after_merge(repo, agent):
    [file] = changes(repo, agent)
    drop(repo, agent, file.hunks[0])

    ok, message = merge(repo, agent, "session")

    assert ok, message
    text = (repo / "a.txt").read_text()
    assert "two" not in text and "line 2" in text and "line 9" not in text


def test_no_newline_at_end_round_trips(repo):
    (repo / "n.txt").write_text("a\nb")
    _git(repo, "add", "n.txt")
    _git(repo, "commit", "-m", "n")
    wt = create(repo, "claude")
    (wt.path / "n.txt").write_text("a\nc")
    [file] = changes(repo, wt)

    ok, message = keep(repo, wt, file.hunks[0])

    assert ok, message
    assert (repo / "n.txt").read_text() == "a\nc"
    assert changes(repo, wt) == []


def test_keep_all_skips_conflicts(repo, agent):
    _written(repo / "a.txt", LINES.replace("line 2\n", "mine\n"))

    kept, conflicts = _summary(keep_all(repo, agent, changes(repo, agent)))

    assert (kept, conflicts) == (1, ["a.txt"])
    expected = LINES.replace("line 2\n", "mine\n").replace("line 9\n", "")
    assert (repo / "a.txt").read_text() == expected


def test_new_and_deleted_files(repo):
    wt = create(repo, "claude")
    (wt.path / "new.txt").write_text("fresh\n")
    (wt.path / "a.txt").unlink()
    files = {f.path: f for f in changes(repo, wt)}

    assert files["new.txt"].kind == "new" and files["a.txt"].kind == "deleted"
    assert keep(repo, wt, files["new.txt"].hunks[0])[0]
    assert keep(repo, wt, files["a.txt"].hunks[0])[0]
    assert (repo / "new.txt").read_text() == "fresh\n"
    assert not (repo / "a.txt").exists()
    assert changes(repo, wt) == []


def test_drop_of_a_new_and_a_deleted_file(repo):
    wt = create(repo, "claude")
    (wt.path / "new.txt").write_text("fresh\n")
    (wt.path / "a.txt").unlink()
    files = {f.path: f for f in changes(repo, wt)}

    assert drop(repo, wt, files["new.txt"].hunks[0])[0]
    assert drop(repo, wt, files["a.txt"].hunks[0])[0]

    assert not (wt.path / "new.txt").exists()
    assert (wt.path / "a.txt").read_text() == LINES
    assert changes(repo, wt) == []


def test_binary_file_is_one_hunkless_change(repo):
    wt = create(repo, "claude")
    (wt.path / "b.bin").write_bytes(b"\x00\x01\x02")

    [file] = changes(repo, wt)
    assert (file.path, file.kind, file.hunks) == ("b.bin", "binary", ())

    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (1, [])
    assert (repo / "b.bin").read_bytes() == b"\x00\x01\x02"
    assert changes(repo, wt) == []


def test_root_inside_a_subfolder_uses_its_own_paths(repo):
    sub = repo / "sub"
    sub.mkdir()
    _written(sub / "s.txt", "x\ny\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "sub")
    wt = create(sub, "claude")
    _edit(wt.path / "sub", "s.txt", "y\n", "z\n")
    (wt.path / "outside.txt").write_text("not in sub\n")

    [file] = changes(sub, wt)
    ok, message = keep(sub, wt, file.hunks[0])

    assert file.path == "s.txt"
    assert ok, message
    assert (sub / "s.txt").read_text() == "x\nz\n"


def _summary(result):
    """Keep all's count and the paths it left, without why."""
    return result.count, [path for path, _ in result.left]


def _commit(repo, name, data):
    (repo / name).write_bytes(data)
    _git(repo, "add", "--", name)
    _git(repo, "commit", "-m", name)


def _by_path(repo, wt):
    return {f.path: f for f in changes(repo, wt)}


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file types")


def test_hunks_number_lines_like_git(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "line 2\nx\n")
    _edit(wt.path, "a.txt", "line 7\nline 8\n", "")

    [file] = changes(repo, wt)

    insertion, deletion = file.hunks
    assert (insertion.old_start, insertion.old_count) == (2, 0)
    assert (insertion.new_start, insertion.new_count) == (3, 1)
    assert (deletion.old_start, deletion.old_count) == (7, 2)
    assert (deletion.new_start, deletion.new_count) == (7, 0)
    assert deletion.removed == ("line 7", "line 8")


def test_keep_refuses_a_line_the_user_edited_even_when_it_repeats(repo):
    base = b"def f():\n    return 0\n\ndef g():\n    return 0\n"
    _commit(repo, "c.py", base)
    wt = create(repo, "claude")
    (wt.path / "c.py").write_bytes(base.replace(b"g():\n    return 0", b"g():\n    return 1"))
    mine = base.replace(b"g():\n    return 0", b"g():\n    return 42")
    (repo / "c.py").write_bytes(mine)

    [file] = changes(repo, wt)

    assert file.conflicts == frozenset({0})
    assert keep(repo, wt, file.hunks[0]) == (False, CONFLICT)
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["c.py"])
    assert (repo / "c.py").read_bytes() == mine


def test_insertion_lands_after_its_line_when_the_user_added_lines_above(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 5\n", "line 5\nagent\n")
    _written(repo / "a.txt", "top 1\ntop 2\ntop 3\n" + LINES)
    [file] = changes(repo, wt)

    assert keep(repo, wt, file.hunks[0]) == (True, "")

    expected = "top 1\ntop 2\ntop 3\n" + LINES.replace("line 5\n", "line 5\nagent\n")
    assert (repo / "a.txt").read_text() == expected
    assert changes(repo, wt) == []


def test_keeping_one_blank_line_deletion_keeps_the_other_blank_lines(repo):
    base = b"a\n\nb\n\nc\n\nd\n"
    _commit(repo, "blank.txt", base)
    wt = create(repo, "claude")
    (wt.path / "blank.txt").write_bytes(b"a\n\nb\nc\n\nd\n")
    [file] = changes(repo, wt)

    assert keep(repo, wt, file.hunks[0]) == (True, "")
    assert changes(repo, wt) == []
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, [])
    assert (repo / "blank.txt").read_bytes() == b"a\n\nb\nc\n\nd\n"


def test_deleting_lines_the_user_edited_is_a_conflict(repo, agent):
    _written(repo / "a.txt", LINES.replace("line 9\n", "mine\n"))

    [file] = changes(repo, agent)

    assert [h.removed for h in file.hunks] == [("line 2",), ("line 9",)]
    assert file.conflicts == frozenset({1})


@posix_only
def test_agent_symlink_in_place_of_a_binary_is_never_copied(repo, tmp_path):
    secret = tmp_path / "secret"
    secret.write_bytes(b"TOP SECRET\x00")
    _commit(repo, "b.bin", b"\x00\x01")
    wt = create(repo, "claude")
    (wt.path / "b.bin").unlink()
    (wt.path / "b.bin").symlink_to(secret)

    file = _by_path(repo, wt)["b.bin"]

    assert file.kind == "unsupported" and "symlink" in file.reason
    assert keep_file(repo, wt, _seen(repo, wt, "b.bin"))[0] is False
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["b.bin"])
    assert (repo / "b.bin").read_bytes() == b"\x00\x01"


@posix_only
def test_agent_fifo_is_unsupported_and_does_not_block(repo):
    wt = create(repo, "claude")
    (wt.path / "a.txt").unlink()
    os.mkfifo(wt.path / "a.txt")

    file = _by_path(repo, wt)["a.txt"]

    assert file.kind == "unsupported"
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["a.txt"])
    assert (repo / "a.txt").read_text() == LINES


@posix_only
def test_untracked_symlink_is_unsupported_and_never_planted(repo, tmp_path):
    wt = create(repo, "claude")
    (wt.path / "link").symlink_to(tmp_path / "secret")

    file = _by_path(repo, wt)["link"]

    assert (file.kind, file.hunks) == ("unsupported", ())
    assert "symlink" in file.reason
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["link"])
    assert not os.path.lexists(repo / "link")


@posix_only
def test_mode_change_is_listed_as_unsupported(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "two\n")
    os.chmod(wt.path / "a.txt", 0o755)

    file = _by_path(repo, wt)["a.txt"]

    assert file.kind == "unsupported" and "mode" in file.reason
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["a.txt"])
    assert os.stat(repo / "a.txt").st_mode & 0o111 == 0


@posix_only
def test_a_quoted_file_name_is_kept_once(repo):
    name = 'x"y\tz.txt'
    _commit(repo, name, LINES.encode())
    wt = create(repo, "claude")
    _edit(wt.path, name, "line 3\n", "line 3\nagent\n")

    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (1, [])

    assert (repo / name).read_text() == LINES.replace("line 3\n", "line 3\nagent\n")
    assert changes(repo, wt) == []


def test_unsafe_paths_are_refused():
    assert is_plain_relative("a/b.txt")
    for path in ("", "/etc/passwd", "../x", "a/../../b", "a/.."):
        assert not is_plain_relative(path), path


@posix_only
def test_agent_folder_symlink_is_not_followed(repo, tmp_path):
    (repo / "sub").mkdir()
    _commit(repo, "sub/f.txt", b"mine\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "f.txt").write_bytes(b"elsewhere\n")
    wt = create(repo, "claude")
    (wt.path / "sub" / "f.txt").unlink()
    (wt.path / "sub").rmdir()
    (wt.path / "sub").symlink_to(outside)

    files = _by_path(repo, wt)

    assert files["sub/f.txt"].kind == "unsupported"
    kept, refused = _summary(keep_all(repo, wt, changes(repo, wt)))
    assert kept == 0 and "sub/f.txt" in refused
    assert (repo / "sub" / "f.txt").read_bytes() == b"mine\n"


def test_binary_keep_refuses_when_the_user_changed_it(repo):
    _commit(repo, "b.bin", b"\x00base")
    wt = create(repo, "claude")
    (wt.path / "b.bin").write_bytes(b"\x00agent")
    (repo / "b.bin").write_bytes(b"\x00mine")

    file = _by_path(repo, wt)["b.bin"]

    assert (file.kind, file.conflicts) == ("binary", frozenset({0}))
    assert keep_file(repo, wt, _seen(repo, wt, "b.bin")) == (False, CONFLICT)
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["b.bin"])
    assert (repo / "b.bin").read_bytes() == b"\x00mine"


def test_drop_file_restores_the_base_and_removes_a_new_one(repo):
    _commit(repo, "b.bin", b"\x00base")
    wt = create(repo, "claude")
    (wt.path / "b.bin").write_bytes(b"\x00agent")
    (wt.path / "n.bin").write_bytes(b"\x00new")

    assert drop_file(repo, wt, _seen(repo, wt, "b.bin")) == (True, "")
    assert drop_file(repo, wt, _seen(repo, wt, "n.bin")) == (True, "")

    assert (wt.path / "b.bin").read_bytes() == b"\x00base"
    assert not (wt.path / "n.bin").exists()
    assert changes(repo, wt) == []


def test_crlf_file_keeps_its_line_endings(repo):
    _commit(repo, "w.txt", b"a\r\nb\r\nc\r\n")
    wt = create(repo, "claude")
    (wt.path / "w.txt").write_bytes(b"a\r\nB\r\nc\r\nd\r\n")
    [file] = changes(repo, wt)

    assert [(h.removed, h.added) for h in file.hunks] == [(("b",), ("B",)), ((), ("d",))]
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (2, [])
    assert (repo / "w.txt").read_bytes() == b"a\r\nB\r\nc\r\nd\r\n"
    assert changes(repo, wt) == []


def test_latin1_file_keeps_its_bytes(repo):
    _commit(repo, "l.txt", b"caf\xe9\nx\n")
    wt = create(repo, "claude")
    (wt.path / "l.txt").write_bytes(b"caf\xe9\ny\xe9\n")
    [file] = changes(repo, wt)

    assert keep(repo, wt, file.hunks[0]) == (True, "")
    assert (repo / "l.txt").read_bytes() == b"caf\xe9\ny\xe9\n"
    assert changes(repo, wt) == []


def test_empty_new_file_is_listed(repo):
    wt = create(repo, "claude")
    (wt.path / "e.txt").write_bytes(b"")

    [file] = changes(repo, wt)

    assert (file.path, file.kind, len(file.hunks)) == ("e.txt", "new", 1)
    assert keep(repo, wt, file.hunks[0]) == (True, "")
    assert (repo / "e.txt").read_bytes() == b""
    assert changes(repo, wt) == []


def test_drop_refuses_when_the_agent_changed_the_file_since(repo, agent):
    [file] = changes(repo, agent)
    _edit(agent.path, "a.txt", "two\n", "TWO\n")

    ok, message = drop(repo, agent, file.hunks[0])

    assert (ok, message) == (False, "the agent changed this file since; refresh")
    assert "TWO" in (agent.path / "a.txt").read_text()


def test_too_large_file_is_unsupported(repo):
    wt = create(repo, "claude")
    (wt.path / "a.txt").write_bytes(b"x\n" * (3 * 1024 * 1024))

    file = _by_path(repo, wt)["a.txt"]

    assert file.kind == "unsupported" and "too large" in file.reason
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, ["a.txt"])
    assert (repo / "a.txt").read_text() == LINES


def test_a_kept_brace_deletion_is_not_applied_twice_after_a_user_edit(repo):
    base = b"a\na\nb\n}\n}\n}\n}\n}\na\nb\n"
    _commit(repo, "run.txt", base)
    wt = create(repo, "claude")
    agent_text = b"a\na\nb\n}\n}\n}\n}\na\nb\n"
    (wt.path / "run.txt").write_bytes(agent_text)
    mine = b"a\na\nnew\nb\n}\n}\n}\n}\na\nb\n"
    (repo / "run.txt").write_bytes(mine)

    assert changes(repo, wt) == []
    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (0, [])
    assert (repo / "run.txt").read_bytes() == mine


def test_drop_with_no_newline_at_end_round_trips(repo):
    _commit(repo, "n.txt", b"a\nb")
    wt = create(repo, "claude")
    (wt.path / "n.txt").write_bytes(b"a\nc")
    [file] = changes(repo, wt)

    assert drop(repo, wt, file.hunks[0]) == (True, "")

    assert (wt.path / "n.txt").read_bytes() == b"a\nb"
    assert changes(repo, wt) == []


def test_saving_the_agent_file_refuses_when_the_agent_changed_it_since(repo, agent):
    loaded = (agent.path / "a.txt").read_bytes()
    _edit(agent.path, "a.txt", "two\n", "TWO\n")
    after_agent = (agent.path / "a.txt").read_bytes()

    result = write_agent_file(repo, agent, "a.txt", b"mine\n", loaded)

    assert result == (False, STALE_SAVE)
    assert (agent.path / "a.txt").read_bytes() == after_agent


def test_saving_the_agent_file_writes_when_unchanged(repo, agent):
    loaded = (agent.path / "a.txt").read_bytes()

    assert write_agent_file(repo, agent, "a.txt", b"mine\n", loaded) == (True, "")
    assert (agent.path / "a.txt").read_bytes() == b"mine\n"


def _umask():
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


@posix_only
def test_a_kept_new_file_never_takes_the_agents_raw_mode(repo):
    wt = create(repo, "claude")
    (wt.path / "tool.py").write_text("run\n")
    (wt.path / "notes.txt").write_text("note\n")
    os.chmod(wt.path / "tool.py", 0o777)
    os.chmod(wt.path / "notes.txt", 0o666)

    assert _summary(keep_all(repo, wt, changes(repo, wt))) == (2, [])

    assert os.stat(repo / "tool.py").st_mode & 0o777 == 0o755 & ~_umask()
    assert os.stat(repo / "notes.txt").st_mode & 0o777 == 0o644 & ~_umask()


def test_a_change_right_next_to_a_user_edit_is_a_conflict(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 3\n", "three\n")
    _edit(repo, "a.txt", "line 2\n", "mine\n")

    [file] = changes(repo, wt)

    assert file.conflicts == {0}
    assert keep(repo, wt, file.hunks[0]) == (False, CONFLICT)
    assert (repo / "a.txt").read_text() == LINES.replace("line 2\n", "mine\n")


@posix_only
def test_keep_brings_a_change_into_a_file_the_user_made_executable(repo):
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "two\n")
    os.chmod(repo / "a.txt", 0o755)

    [file] = changes(repo, wt)

    assert file.kind == "modified"
    assert keep(repo, wt, file.hunks[0]) == (True, "")
    assert (repo / "a.txt").read_text() == LINES.replace("line 2\n", "two\n")
    assert os.stat(repo / "a.txt").st_mode & 0o777 == 0o755



@posix_only
def test_keep_never_writes_through_a_link_the_user_put_in_place_of_the_file(repo, agent, tmp_path):
    [file] = changes(repo, agent)
    outside = tmp_path / "outside.txt"
    outside.write_text(LINES)
    (repo / "a.txt").unlink()
    (repo / "a.txt").symlink_to(outside)

    ok, _ = keep(repo, agent, file.hunks[1])

    assert not ok
    assert outside.read_text() == LINES
    assert (repo / "a.txt").is_symlink()

@posix_only
def test_keep_all_says_why_each_file_was_left(repo, agent):
    _edit(repo, "a.txt", "line 2\n", "mine\n")
    (agent.path / "link").symlink_to("a.txt")

    result = keep_all(repo, agent, changes(repo, agent))

    assert result.count == 1
    assert result.left == [("a.txt", "conflict"), ("link", "unsupported")]
    assert result.written == ["a.txt"]


def test_keep_diffs_the_users_file_once(repo, agent, monkeypatch):
    from candide.agents import three_way

    calls = []
    real = three_way.edits
    monkeypatch.setattr(three_way, "edits", lambda base, other: calls.append(1) or real(base, other))
    [file] = changes(repo, agent)
    calls.clear()

    assert keep(repo, agent, file.hunks[0]) == (True, "")
    assert len(calls) == 3


@pytest.mark.parametrize("agent_ending", [b"\n", b"\r\n"])
@pytest.mark.parametrize("user_ending", [b"\n", b"\r\n"])
@pytest.mark.parametrize("folder", ["", "sub"])
def test_line_endings_git_converts_are_nobodys_change(tmp_path, folder, user_ending, agent_ending):
    """As Git for Windows does by default: "\\n" in the repository, "\\r\\n" in the files it
    writes, either one in those an editor or an agent writes. Each file keeps its own."""
    top = _repo(tmp_path)
    (top / "sub").mkdir()
    (top / "sub" / "a.txt").write_text(LINES)
    _git(top, "add", "-A")
    _git(top, "commit", "-m", "sub")
    _git(top, "config", "core.autocrlf", "true")
    root = top / folder
    wt = create(root, "claude")
    agents = wt.path / folder / "a.txt"
    assert agents.read_bytes().startswith(b"line 1\r\n")
    text = LINES.encode()
    edited = text.replace(b"line 2\n", b"two\n")
    (root / "a.txt").write_bytes(text.replace(b"\n", user_ending))
    agents.write_bytes(edited.replace(b"line 9\n", b"").replace(b"\n", agent_ending))

    [file] = changes(root, wt)
    assert [(h.removed, h.added) for h in file.hunks] == [(("line 2",), ("two",)), (("line 9",), ())]
    assert file.conflicts == frozenset()
    assert keep(root, wt, file.hunks[0]) == (True, "")
    assert (root / "a.txt").read_bytes() == edited.replace(b"\n", user_ending)
    [file] = changes(root, wt)
    assert drop(root, wt, file.hunks[0]) == (True, "")
    assert agents.read_bytes() == edited.replace(b"\n", agent_ending)
    assert changes(root, wt) == []


def test_a_whole_file_is_kept_or_dropped_at_once(repo, agent):
    assert keep_file(repo, agent, _seen(repo, agent, "a.txt")) == (True, "")
    assert (repo / "a.txt").read_text() == LINES.replace("line 2", "two").replace("line 9\n", "")
    _edit(agent.path, "a.txt", "line 4\n", "four\n")
    _edit(agent.path, "a.txt", "line 6\n", "six\n")
    assert drop_file(repo, agent, _seen(repo, agent, "a.txt")) == (True, "")
    assert (agent.path / "a.txt").read_text() == (repo / "a.txt").read_text()
    assert changes(repo, agent) == []


def test_a_notebook_is_never_left_unreadable(repo):
    """Its lines are JSON: two changes may be nothing without each other."""
    book = '{"cells": [\n1,\n2,\n3,\n4\n], "nbformat": 4}\n'
    (repo / "n.ipynb").write_text(book)
    _git(repo, "add", "n.ipynb")
    _git(repo, "commit", "-m", "a notebook")
    wt = create(repo, "claude")
    new = book.replace("[\n1", "[[\n1").replace("4\n]", "4\n]]")
    (wt.path / "n.ipynb").write_text(new)
    [file] = changes(repo, wt)
    assert len(file.hunks) == 2
    assert keep(repo, wt, file.hunks[0]) == (False, NOT_ALONE)
    assert drop(repo, wt, file.hunks[1]) == (False, NOT_ALONE)
    assert (repo / "n.ipynb").read_text() == book and (wt.path / "n.ipynb").read_text() == new
    assert keep(repo, wt, *file.hunks) == (True, "")
    assert (repo / "n.ipynb").read_text() == new


def test_what_the_agent_wrote_since_is_neither_kept_nor_dropped(repo, agent):
    (agent.path / "b.bin").write_bytes(b"\0 1")
    seen = changes(repo, agent)
    _edit(agent.path, "a.txt", "line 5\n", "never seen\n")
    (agent.path / "b.bin").write_bytes(b"\0 2")
    (agent.path / "new.txt").write_text("never seen\n")
    for file in seen:
        assert keep_file(repo, agent, file) == drop_file(repo, agent, file) == (False, AGENT_CHANGED)
    kept = keep_all(repo, agent, seen)
    assert (kept.count, kept.written) == (0, []) and {why for _, why in kept.left} == {"changed since"}
    assert (repo / "a.txt").read_text() == LINES and not (repo / "b.bin").exists() and not (repo / "new.txt").exists()


def test_a_carriage_return_alone_ends_no_line(repo):
    """The tab's lines end at line feeds: a change counted otherwise would show at another place."""
    wt = create(repo, "claude")
    _edit(wt.path, "a.txt", "line 2\n", "\r\r\rline 2\n")
    _edit(wt.path, "a.txt", "line 9\n", "nine\n")
    [file] = changes(repo, wt)
    assert [(hunk.new_start, hunk.new_count) for hunk in file.hunks] == [(2, 1), (9, 1)]


def test_a_file_that_could_not_be_reviewed_and_is_gone_since_stays(repo):
    wt = create(repo, "claude")
    (wt.path / "a.txt").unlink()
    (wt.path / "a.txt").symlink_to("elsewhere")
    seen = changes(repo, wt)
    assert [file.kind for file in seen] == ["unsupported"]
    (wt.path / "a.txt").unlink()
    assert keep_all(repo, wt, seen).left == [("a.txt", "changed since")]
    assert keep_file(repo, wt, seen[0]) == (False, AGENT_CHANGED)
    assert (repo / "a.txt").read_text() == LINES
