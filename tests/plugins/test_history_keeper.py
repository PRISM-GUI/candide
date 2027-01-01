"""What is written in the local history as files change, and what is not."""

import os
import subprocess
import time
import types

import pytest

from candide.agents.events import ToolCall
from candide.core.core import open_workspace
from candide.core.local_history import CHANGED, DELETED, FOUND, SAVED
from candide.core.trust import Trust
from candide.plugins.local_history import MOST_BYTES, HistoryKeeper

pytestmark = pytest.mark.timeout(60)


def _git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True, capture_output=True)


def _kept(core, path="a.py"):
    def read(history):
        return [(version.kind, version.by, history.data(version.id)[1].decode()) for version in history.versions(path)]

    return core.local_history.read(read).result()


def _until(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "not in time"
        time.sleep(0.05)


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        cores[-1].workspace.files()
        time.sleep(0.3)  # the watcher begins
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


@pytest.fixture
def plain(tmp_path, opened):
    (tmp_path / "a.py").write_text("one\n", newline="\n")
    return opened(tmp_path)


@pytest.fixture
def repository(tmp_path, opened):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    (root / "a.py").write_text("one\n", newline="\n")
    (root / "b.py").write_text("bee\n", newline="\n")
    (root / ".gitignore").write_text("*.log\nsecret/\n", newline="\n")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "first")
    Trust().trust(root)
    return opened(root)


def test_a_change_on_the_disk_and_what_was_before(plain):
    (plain.workspace.root / "a.py").write_text("two\n", newline="\n")
    _until(lambda: _kept(plain) == [(CHANGED, "", "two\n"), (FOUND, "", "one\n")])


def test_a_save_is_the_users(plain):
    (plain.workspace.root / "a.py").write_text("two\n", newline="\n")
    plain.local_history.saved("a.py")
    assert _kept(plain) == [(SAVED, "you", "two\n"), (FOUND, "", "one\n")]
    time.sleep(1.5)  # the watcher tells it too
    assert len(_kept(plain)) == 2


def test_a_deleted_file_can_be_read(plain):
    (plain.workspace.root / "a.py").unlink()
    _until(lambda: _kept(plain)[:1] == [(DELETED, "", "one\n")])


def test_git_says_what_a_committed_file_was(repository):
    assert _kept(repository) == []  # git has it: nothing is read as the project opens
    (repository.workspace.root / "a.py").write_text("two\n", newline="\n")
    _until(lambda: _kept(repository) == [(CHANGED, "", "two\n"), (FOUND, "git", "one\n")])
    (repository.workspace.root / "b.py").unlink()
    _until(lambda: _kept(repository, "b.py") == [(DELETED, "", "bee\n"), (FOUND, "git", "bee\n")])


def test_edits_a_checkout_throws_away_are_kept(repository):
    root = repository.workspace.root
    (root / "a.py").write_text("not committed\n", newline="\n")
    _until(lambda: len(_kept(repository)) == 2)
    _git(root, "checkout", "--", "a.py")
    _until(lambda: _kept(repository)[0][2] == "one\n")
    assert "not committed\n" in [text for _kind, _by, text in _kept(repository)]


def test_what_a_commit_checked_out_wrote_is_gits(repository):
    root = repository.workspace.root
    _git(root, "checkout", "-b", "other")
    (root / "a.py").write_text("other\n", newline="\n")
    _git(root, "commit", "-am", "second")
    _until(lambda: _kept(repository)[:1] and _kept(repository)[0][2] == "other\n")
    time.sleep(2.1)
    _git(root, "checkout", "main")
    _until(lambda: _kept(repository)[0] == (CHANGED, "git", "one\n"))


def test_a_checkout_seen_before_git_moved_to_its_commit_is_gits_too(repository):
    """Git writes the files, then its index, and moves HEAD last: on a slow disk the files are seen well before."""
    root = repository.workspace.root
    _git(root, "checkout", "-b", "other")
    (root / "a.py").write_text("other\n", newline="\n")
    _git(root, "commit", "-am", "second")
    _until(lambda: _kept(repository)[:1] and _kept(repository)[0][2] == "other\n")
    time.sleep(2.1)
    _git(root, "read-tree", "-m", "-u", "HEAD", "main")
    time.sleep(0.8)
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    _until(lambda: _kept(repository)[0][2] == "one\n")
    assert _kept(repository)[0] == (CHANGED, "git", "one\n")


def test_a_checkout_after_a_commit_that_changed_no_file_is_gits_too(repository):
    root = repository.workspace.root
    _git(root, "checkout", "-b", "other")
    (root / "a.py").write_text("other\n", newline="\n")
    _until(lambda: _kept(repository)[:1] and _kept(repository)[0][2] == "other\n")
    time.sleep(2.1)
    _git(root, "commit", "-am", "second")
    time.sleep(0.5)
    _git(root, "read-tree", "-m", "-u", "HEAD", "main")
    time.sleep(0.8)
    _git(root, "symbolic-ref", "HEAD", "refs/heads/main")
    _until(lambda: _kept(repository)[0][2] == "one\n")
    assert _kept(repository)[0] == (CHANGED, "git", "one\n")


def test_a_git_folder_dated_in_the_future_did_not_move_lately(repository):
    root = repository.workspace.root
    for name in ("HEAD", "logs/HEAD"):
        os.utime(root / ".git" / name, (time.time() + 3600,) * 2)
    (root / "a.py").write_text("mine\n", newline="\n")
    _until(lambda: _kept(repository)[:1] and _kept(repository)[0][2] == "mine\n")
    (root / "a.py").write_text("one\n", newline="\n")
    _until(lambda: _kept(repository)[0][2] == "one\n")
    assert _kept(repository)[0] == (CHANGED, "", "one\n")


def test_what_a_checkout_writes_after_it_moved_is_gits_too(repository, monkeypatch):
    monkeypatch.setattr("candide.plugins.local_history._MOVED_SECONDS", 60.0)  # a slow computer
    root = repository.workspace.root
    _git(root, "commit", "--allow-empty", "-m", "second")
    (root / "a.py").write_text("mine\n", newline="\n")
    _until(lambda: _kept(repository)[:1] and _kept(repository)[0][1:] == ("", "mine\n"))
    _git(root, "checkout", "a.py")
    _until(lambda: _kept(repository)[0][2] == "one\n")
    assert _kept(repository)[0] == (CHANGED, "git", "one\n")


def test_nothing_is_kept_of_what_git_ignores_nor_of_binary_or_large_files(repository):
    root = repository.workspace.root
    (root / "secret").mkdir()
    refused = {"a.log": b"log", "secret/key.txt": b"key", "image.bin": b"a\0b", "latin.txt": b"\xe9", "large.txt": b"x" * (MOST_BYTES + 1)}
    for path, data in refused.items():
        (root / path).write_bytes(data)
    (root / "kept.txt").write_text("kept")
    _until(lambda: _kept(repository, "kept.txt"))
    time.sleep(0.5)
    assert [path for path in refused if _kept(repository, path)] == []


def test_a_link_out_of_the_project_is_not_read(tmp_path, plain, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"
    outside.write_text("secret")
    try:
        (tmp_path / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("no links here")
    (tmp_path / "kept.txt").write_text("kept")
    _until(lambda: _kept(plain, "kept.txt"))
    assert _kept(plain, "link.txt") == []


def test_no_history_in_a_repository_not_trusted(tmp_path, opened):
    _git(tmp_path, "init")
    core = opened(tmp_path)
    assert core.local_history is None and "history.versions" not in {info.name for info in core.commands.list()}


def test_a_file_that_went_while_candide_was_closed_can_be_taken_back(tmp_path):
    (tmp_path / "a.py").write_text("one\n", newline="\n")
    core = open_workspace(tmp_path)
    _kept(core)
    core.close()
    (tmp_path / "a.py").unlink()
    core = open_workspace(tmp_path)
    assert _kept(core)[0] == (DELETED, "", "one\n")
    core.close()


def test_a_renamed_file_is_not_a_deleted_one(plain):
    root = plain.workspace.root
    (root / "a.py").rename(root / "b.py")
    plain.local_history.moved("a.py", "b.py")
    time.sleep(1.5)
    assert _kept(plain, "b.py") == [(FOUND, "", "one\n")]
    assert plain.local_history.read(lambda history: history.gone()).result() == []


class _Agents:
    def __init__(self, busy=False):
        self.busy = busy

    def observe(self, callback):
        self.tell = callback
        return lambda: None

    def running(self):
        return [types.SimpleNamespace(id=1, place="folder", root=None, busy=self.busy, spec=types.SimpleNamespace(title="Claude"))]


def test_the_agent_that_wrote_a_file_is_named(tmp_path):
    from candide.plugins.local_history import _Writers

    agents = _Agents()
    writers = _Writers(types.SimpleNamespace(workspace=types.SimpleNamespace(root=tmp_path), agents=agents))
    agents.tell(1, ToolCall("1", "Edit", "edit", "completed", (str(tmp_path / "src" / "a.py"),), ()))
    agents.tell(1, ToolCall("2", "Read", "read", "completed", (str(tmp_path / "b.py"),), ()))
    agents.tell(2, ToolCall("3", "Edit", "edit", "completed", (str(tmp_path / "c.py"),), ()))  # in a worktree
    assert [writers.of(path) for path in ("src/a.py", "b.py", "c.py")] == ["Claude", "", ""]
    agents.busy = True  # a shell command says no file
    assert writers.of("b.py") == "while Claude worked"


def test_agents_list_and_read_versions_and_cannot_write_them(plain):
    (plain.workspace.root / "a.py").write_text("two\n", newline="\n")
    plain.local_history.saved("a.py")
    newest, first = plain.commands.run("history.versions", path="a.py")
    assert set(newest) == {"id", "path", "time", "kind", "by"} and newest["kind"] == SAVED
    assert plain.commands.run("history.text", version=first["id"]) == "one\n"
    with pytest.raises(ValueError, match="no version"):
        plain.commands.run("history.text", version=999)
    assert plain.commands.run("history.versions")[0]["path"] == "a.py"
    history = [info for info in plain.commands.list() if info.name.startswith("history.")]
    assert {info.name for info in history} == {"history.versions", "history.text"} and not any(info.mutating for info in history)


def test_candide_closes_while_it_first_looks_at_many_files(tmp_path, monkeypatch):
    for number in range(400):
        (tmp_path / f"f{number:03}.txt").write_text(f"{number}\n")
    read = HistoryKeeper._read
    monkeypatch.setattr(HistoryKeeper, "_read", lambda self, path: time.sleep(0.02) or read(self, path))  # a slow disk: 8 seconds in all
    core = open_workspace(tmp_path)
    time.sleep(0.5)
    started = time.monotonic()
    core.close()
    assert time.monotonic() - started < 4
    monkeypatch.setattr(HistoryKeeper, "_read", read)
    core = open_workspace(tmp_path)
    try:
        assert len(core.local_history.read(lambda history: history.there()).result(20)) == 400  # it went on
    finally:
        core.close()


def test_candide_closes_while_it_looks_at_many_files_that_changed(tmp_path, monkeypatch):
    core = open_workspace(tmp_path)
    core.commands.run("history.versions")  # after the first look
    read = HistoryKeeper._read
    monkeypatch.setattr(HistoryKeeper, "_read", lambda self, path: time.sleep(0.05) or read(self, path))  # 20 seconds in all
    for number in range(400):
        (tmp_path / f"f{number:03}.txt").write_text(f"{number}\n")
    time.sleep(1.5)
    started = time.monotonic()
    core.close()
    assert time.monotonic() - started < 4
