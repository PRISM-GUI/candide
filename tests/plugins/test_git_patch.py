"""Part of a diff as a patch, given to the real git: what the index or the file then holds."""

import collections
import os
import random
import subprocess

import pytest

from candide.plugins.git import DISCARD, STAGE, UNSTAGE, Git
from candide.plugins.git_patch import changed_lines, folds, hunk_at, parse, partial, quoted, shown


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "core.autocrlf", "false")
    _git(tmp_path, "commit", "--allow-empty", "-m", "nothing")
    return tmp_path


def _commit(root, name, data):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_bytes(data)
    _git(root, "add", "--", name)
    _git(root, "commit", "-m", "a file")


def _staged(root, name):
    return _git(root, "show", f":{name}")


def _lines(raw, *texts):
    """The places in the diff of the changed lines that read so, sign included."""
    return {at for at, line in enumerate(raw.split(b"\n")) if line in texts and at in changed_lines(parse(raw).hunks)}


def _act(root, act, name, *texts):
    git = Git(root)
    raw = git.raw_diff(name, act == UNSTAGE)
    chosen = _lines(raw, *texts) if texts else changed_lines(parse(raw).hunks)
    ok, said = git.apply_part(act, name, raw, chosen)
    assert ok, said


def test_one_change_of_two_is_staged_then_unstaged(repo):
    before = b"".join(b"line %d\n" % n for n in range(30))
    _commit(repo, "a.txt", before)
    after = before.replace(b"line 2\n", b"LINE 2\n").replace(b"line 25\n", b"")
    (repo / "a.txt").write_bytes(after)

    _act(repo, STAGE, "a.txt", b"-line 25")
    assert _staged(repo, "a.txt") == before.replace(b"line 25\n", b"")
    assert (repo / "a.txt").read_bytes() == after

    _act(repo, STAGE, "a.txt")
    assert _staged(repo, "a.txt") == after
    _act(repo, UNSTAGE, "a.txt", b"-line 2", b"+LINE 2")
    assert _staged(repo, "a.txt") == before.replace(b"line 25\n", b"")


def test_a_line_added_or_removed_alone(repo):
    _commit(repo, "a.txt", b"one\ntwo\nthree\n")
    (repo / "a.txt").write_bytes(b"one\nTWO\nnew\nthree\n")
    _act(repo, STAGE, "a.txt", b"+new")
    assert _staged(repo, "a.txt") == b"one\ntwo\nnew\nthree\n"
    _act(repo, STAGE, "a.txt", b"-two")
    assert _staged(repo, "a.txt") == b"one\nnew\nthree\n"


def test_the_second_of_two_changed_lines_takes_the_place_of_the_second(repo):
    _commit(repo, "a.txt", b"a\nb\n")
    (repo / "a.txt").write_bytes(b"A\nB\n")
    _act(repo, STAGE, "a.txt", b"-a", b"+A")
    assert _staged(repo, "a.txt") == b"A\nb\n"


@pytest.mark.parametrize(
    "before, after, chosen, staged",
    [
        (b"a", b"a\nb\n", [b"+b"], b"a\nb\n"),
        (b"a", b"b", [b"+b"], b"a\nb"),
        (b"a\nb", b"a\nb\nc", [b"+c"], b"a\nb\nc"),
        (b"a\nb\n", b"a\nb", [b"-b", b"+b"], b"a\nb"),
        (b"a\nb", b"a", [b"-b"], b"a\n"),
        (b"a\nb", b"a\nb\nc\n", [b"+c"], b"a\nb\nc\n"),
    ],
)
def test_a_last_line_without_a_newline(repo, before, after, chosen, staged):
    _commit(repo, "a.txt", before)
    (repo / "a.txt").write_bytes(after)
    _act(repo, STAGE, "a.txt", *chosen)
    assert _staged(repo, "a.txt") == staged


def test_the_ends_of_lines_and_bytes_that_are_no_text_are_kept(repo):
    _commit(repo, "a.txt", b"one\r\n\xe9t\xe9\r\nthree\r\n")
    after = b"one\r\n\xe9t\xe9\r\nfou\xff\r\nthree\r\nfive\n"
    (repo / "a.txt").write_bytes(after)
    _act(repo, STAGE, "a.txt", b"+fou\xff\r")
    assert _staged(repo, "a.txt") == b"one\r\n\xe9t\xe9\r\nfou\xff\r\nthree\r\n"
    _act(repo, DISCARD, "a.txt")
    assert (repo / "a.txt").read_bytes() == b"one\r\n\xe9t\xe9\r\nfou\xff\r\nthree\r\n"


def test_a_file_git_writes_with_crlf_is_discarded_as_it_was(repo):
    _git(repo, "config", "core.autocrlf", "true")
    _commit(repo, "a.txt", b"one\r\ntwo\r\n")
    (repo / "a.txt").write_bytes(b"one\r\nTWO\r\nthree\r\n")
    _act(repo, DISCARD, "a.txt", b"+three")
    assert (repo / "a.txt").read_bytes() == b"one\r\nTWO\r\n"


@pytest.mark.parametrize(
    "name",
    [
        "new.txt",
        "sub/with space.txt",
        "-n.txt",
        "caf\u00e9 \u6f22.txt",
        pytest.param('a"b\\c.txt', marks=pytest.mark.skipif(os.name == "nt", reason='no file on Windows is named a"b\\c.txt')),
    ],
)
def test_a_new_file_is_staged_and_unstaged_by_parts(repo, name):
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).write_bytes(b"one\ntwo\n")
    _act(repo, STAGE, name, b"+two")
    assert _staged(repo, name) == b"two\n"
    _act(repo, STAGE, name)
    assert _staged(repo, name) == b"one\ntwo\n"
    _act(repo, UNSTAGE, name, b"+one")
    assert _staged(repo, name) == b"two\n"
    _act(repo, UNSTAGE, name)
    assert Git(repo).untracked() == [name]
    assert (repo / name).read_bytes() == b"one\ntwo\n"


@pytest.mark.skipif(os.name == "nt", reason="git records no program bit on Windows: every file is 100644")
def test_a_new_program_stays_one(repo):
    (repo / "run.sh").write_bytes(b"one\ntwo\n")
    (repo / "run.sh").chmod(0o755)
    _act(repo, STAGE, "run.sh", b"+one")
    assert _git(repo, "ls-files", "-s").startswith(b"100755")


def test_a_deleted_file_goes_and_comes_back_by_parts(repo):
    _commit(repo, "a.txt", b"one\ntwo\n")
    (repo / "a.txt").unlink()
    _act(repo, STAGE, "a.txt", b"-one")
    assert _staged(repo, "a.txt") == b"two\n"
    _act(repo, DISCARD, "a.txt")
    assert (repo / "a.txt").read_bytes() == b"two\n"
    (repo / "a.txt").unlink()
    _act(repo, STAGE, "a.txt")
    assert _git(repo, "ls-files") == b""
    _act(repo, UNSTAGE, "a.txt", b"-two")
    assert _staged(repo, "a.txt") == b"two\n"


def test_from_a_folder_inside_the_repository(repo):
    _commit(repo, "sub/a.txt", b"one\n")
    (repo / "sub/a.txt").write_bytes(b"one\ntwo\n")
    _act(repo / "sub", STAGE, "a.txt")
    assert _staged(repo, "sub/a.txt") == b"one\ntwo\n"


def test_the_users_settings_for_diffs_change_nothing(repo):
    for name, value in (
        ("diff.noprefix", "true"), ("diff.context", "0"), ("color.ui", "always"), ("diff.suppressBlankEmpty", "true"),
        ("apply.whitespace", "fix"), ("diff.mnemonicPrefix", "true"),
    ):
        _git(repo, "config", name, value)
    _commit(repo, "a.txt", b"one\n\nthree\n")
    (repo / "a.txt").write_bytes(b"one\n\nthree \nfour\n")
    _act(repo, STAGE, "a.txt", b"-three", b"+three ")
    assert _staged(repo, "a.txt") == b"one\n\nthree \n"


def test_a_file_that_changed_since_is_left_alone(repo):
    _commit(repo, "a.txt", b"one\n")
    (repo / "a.txt").write_bytes(b"one\ntwo\n")
    git = Git(repo)
    raw = git.raw_diff("a.txt", False)
    (repo / "a.txt").write_bytes(b"one\nother\n")
    ok, said = git.apply_part(DISCARD, "a.txt", raw, changed_lines(parse(raw).hunks))
    assert not ok and "changed meanwhile" in said
    assert (repo / "a.txt").read_bytes() == b"one\nother\n"


def test_nothing_to_choose_in_a_binary_file(repo):
    _commit(repo, "a.bin", b"\0one")
    (repo / "a.bin").write_bytes(b"\0two")
    assert parse(Git(repo).raw_diff("a.bin", False)) is None


def test_a_removed_line_that_looks_like_a_head_is_only_a_line():
    raw = b"--- a/a\n+++ b/a\n@@ -1,2 +1 @@\n one\n-@@ -1 +1 @@\n"
    (hunk,) = parse(raw).hunks
    assert [(line.sign, line.text) for line in hunk.lines] == [(b" ", b"one"), (b"-", b"@@ -1 +1 @@")]


def test_the_text_shown_has_the_diffs_lines():
    raw = b"@@ -1 +1,2 @@\n one\r\n+t\rw\xffo\r\n"
    assert shown(raw) == "@@ -1 +1,2 @@\n one\n+t\u240dw\ufffdo\n"


def test_what_the_document_hides_is_gits_own_lines_and_each_changes_head():
    """A line's place stays what it is: what is staged by line still finds it."""
    raw = b"diff --git a/a b/a\nindex 1..2 100644\n--- a/a\n+++ b/a\n@@ -1,2 +1,2 @@\n one\n-two\n+TWO\n"
    assert folds(raw) == [(0, 4, ""), (4, 1, "@@ -1,2 +1,2 @@")]
    assert shown(raw).split("\n")[4] == "@@ -1,2 +1,2 @@" and len(shown(raw).split("\n")) == len(raw.split(b"\n"))
    assert folds(b"Binary files a/a and b/a differ\n") == []  # nothing to choose in it


def test_the_hunk_of_a_line_and_nothing_chosen():
    diff = parse(b"--- a/a\n+++ b/a\n@@ -1 +1 @@\n-a\n+b\n@@ -9 +9 @@\n-c\n+d\n")
    assert [hunk_at(diff, line).at for line in (0, 3, 5, 99)] == [2, 2, 5, 5]
    assert partial(diff, b"a", {0, 2}) is None


def test_a_name_with_a_newline_is_quoted():
    assert quoted(b"a/b.py") == b"a/b.py"
    assert quoted(b"a\nb") == b'"a\\012b"'


def _some_text(rng):
    body = b"\n".join(rng.choice([b"a", b"b", b"c", b"", b"-x", b"+y", b" z", b"@@", b"\\ no"]) for _ in range(rng.randrange(1, 25)))
    return body + rng.choice([b"\n", b""])


def _count(data):
    return collections.Counter(data.split(b"\n")[: None if data[-1:] != b"\n" else -1] if data else [])


@pytest.mark.parametrize("seed", range(40))
def test_any_lines_of_any_change(repo, seed):
    """Exactly the lines chosen arrive or go, and the rest can follow."""
    rng = random.Random(seed)
    before, after = _some_text(rng), _some_text(rng)
    _commit(repo, "a.txt", before)
    (repo / "a.txt").write_bytes(after)
    git = Git(repo)
    raw = git.raw_diff("a.txt", False)
    if not raw:
        return
    signs = {line.at: line for hunk in parse(raw).hunks for line in hunk.lines if line.sign != b" "}
    chosen = {at for at in signs if rng.random() < 0.5} or {next(iter(signs))}
    added = collections.Counter(signs[at].text for at in chosen if signs[at].sign == b"+")
    removed = collections.Counter(signs[at].text for at in chosen if signs[at].sign == b"-")

    act = rng.choice([STAGE, DISCARD])
    ok, said = git.apply_part(act, "a.txt", raw, chosen)
    assert ok, said
    if act == STAGE:
        assert _count(_staged(repo, "a.txt")) == _count(before) + added - removed
        assert (repo / "a.txt").read_bytes() == after
        if git.raw_diff("a.txt", False):
            _act(repo, STAGE, "a.txt")
        assert _staged(repo, "a.txt") == after
    else:
        assert _staged(repo, "a.txt") == before
        now = (repo / "a.txt").read_bytes() if (repo / "a.txt").exists() else b""
        assert _count(now) == _count(after) - added + removed
