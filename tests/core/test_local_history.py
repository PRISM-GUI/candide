import os
import stat
import time

import pytest

from candide.core import local_history
from candide.core.local_history import CHANGED, DELETED, FOUND, SAVED, LocalHistory, history_of


class _Clock:
    def __init__(self):
        self.now = 1_000_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return _Clock()


@pytest.fixture
def history(tmp_path, clock):
    history = LocalHistory(tmp_path / "p.history", clock)
    yield history
    history.close()


def _later(clock, seconds=10):
    clock.now += seconds


def _kept(history, path="a.py"):
    return [(version.kind, history.data(version.id)[1]) for version in history.versions(path)]


def test_versions_come_newest_first_with_who_wrote_them(history, clock):
    history.add("a.py", b"one", FOUND)
    _later(clock)
    assert history.add("a.py", b"two", SAVED, "you")
    _later(clock)
    history.add("a.py", b"three", CHANGED, "Claude")
    assert _kept(history) == [(CHANGED, b"three"), (SAVED, b"two"), (FOUND, b"one")]
    assert [version.by for version in history.versions("a.py")] == ["Claude", "you", ""]
    assert history.versions("b.py") == [] and history.data(999) is None


def test_a_file_written_as_it_was_is_no_version(history, clock):
    history.add("a.py", b"one\ntwo\n", FOUND)
    _later(clock)
    assert not history.add("a.py", b"one\ntwo\n", CHANGED)
    assert not history.add("a.py", b"one\r\ntwo\r\n", CHANGED)
    assert len(history.versions("a.py")) == 1


def test_two_changes_on_the_disk_are_two_however_quick(history):
    for text in (b"one", b"not committed", b"one"):
        history.add("a.py", text, CHANGED)
    assert [data for _kind, data in _kept(history)] == [b"one", b"not committed", b"one"]


def test_a_save_and_its_formatter_are_one_change(history):
    history.add("a.py", b"one", FOUND)
    history.add("a.py", b"two ", SAVED, "you")
    history.add("a.py", b"two", SAVED, "you")
    assert _kept(history) == [(SAVED, b"two"), (FOUND, b"one")]


def test_a_file_emptied_then_filled_is_one_change(history, clock):
    history.add("a.py", b"one", FOUND)
    history.add("a.py", b"", CHANGED)
    _later(clock, 1)
    history.add("a.py", b"two", CHANGED)
    assert _kept(history) == [(CHANGED, b"two"), (FOUND, b"one")]
    _later(clock, 1)
    history.add("a.py", b"three", SAVED, "you")
    assert len(history.versions("a.py")) == 3


def test_a_file_emptied_then_written_as_before_did_not_change(history, clock):
    history.add("a.py", b"one", SAVED, "you")
    _later(clock)
    history.add("a.py", b"", CHANGED)
    history.add("a.py", b"one", CHANGED)
    assert _kept(history) == [(SAVED, b"one")]


def test_a_deleted_file_keeps_its_last_text(history, clock):
    assert not history.deleted("a.py")
    history.add("a.py", b"one", SAVED, "you")
    history.deleted("a.py", "you", at=clock.now)
    assert not history.deleted("a.py")
    assert _kept(history) == [(DELETED, b"one")]
    assert [version.path for version in history.gone()] == ["a.py"] and history.there() == []
    _later(clock)
    history.add("a.py", b"one", SAVED, "you")
    assert history.gone() == [] and history.there() == ["a.py"]


def test_a_renamed_file_or_folder_keeps_its_past(history):
    for path in ("src/a.py", "src/deep/b.py", "src2/c.py", "src.py"):
        history.add(path, path.encode(), FOUND)
    history.moved("src", "lib")
    assert sorted(history.there()) == ["lib/a.py", "lib/deep/b.py", "src.py", "src2/c.py"]


def test_a_file_has_so_many_versions(history, clock, monkeypatch):
    monkeypatch.setattr(local_history, "MOST_OF_A_FILE", 3)
    for number in range(6):
        history.add("a.py", b"%d" % number, SAVED, "you")
        _later(clock)
    assert [data for _kind, data in _kept(history)] == [b"5", b"4", b"3"]


def test_the_old_go_but_for_the_last_of_a_file_that_is_there(history, clock):
    history.add("a.py", b"one", FOUND)
    history.add("a.py", b"two", CHANGED)
    history.add("b.py", b"gone", FOUND)
    history.deleted("b.py")
    _later(clock, 31 * 86_400)
    history.prune()
    assert _kept(history) == [(CHANGED, b"two")] and history.versions("b.py") == []


def test_a_project_keeps_so_many_bytes_the_newest(history, clock, monkeypatch):
    monkeypatch.setattr(local_history, "MOST_BYTES", 20_000)
    for number in range(100):
        history.add(f"{number}.bin", os.urandom(1000), FOUND)
    history.prune()
    kept = history.there()
    assert "99.bin" in kept and "0.bin" not in kept and history._size() <= 20_000


def test_a_projects_history_is_the_users_only_and_not_in_the_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    history = history_of(project)
    history.add("a.py", b"one", FOUND)
    history.close()
    again = history_of(project)
    assert again.there() == ["a.py"] and list(project.iterdir()) == []
    again.close()
    file = local_history.beside(project, local_history.SUFFIX)
    if os.name != "nt":
        assert stat.S_IMODE(file.stat().st_mode) == 0o600 and stat.S_IMODE(file.parent.stat().st_mode) == 0o700


def test_the_history_of_a_project_not_opened_for_long_goes(tmp_path):
    file = local_history.beside(tmp_path, local_history.SUFFIX)
    old, recent = file.with_name("0123.history"), file.with_name("4567.history")
    for other, days in ((old, 31), (recent, 2)):
        other.write_bytes(b"x")
        os.utime(other, (time.time() - days * 86_400,) * 2)
    history_of(tmp_path).close()
    assert not old.exists() and recent.exists()


def test_a_broken_file_is_put_aside_and_a_new_one_begins(tmp_path):
    file = tmp_path / "p.history"
    file.write_bytes(b"this is no database" * 100)
    history = LocalHistory(file)
    assert history.add("a.py", b"one", FOUND)
    history.close()
    assert len(list(tmp_path.glob("p.history.*"))) == 1


def test_changes_made_together_are_written_once_or_not_at_all(history):
    written = []
    history._db.set_trace_callback(lambda said: written.append(said) if said == "COMMIT" else None)
    with history.together():
        for number in range(50):
            history.add(f"{number}.py", b"text", FOUND)
    assert len(written) == 1 and len(history.there()) == 50
    with pytest.raises(OSError), history.together():
        history.add("late.py", b"text", FOUND)
        raise OSError
    assert "late.py" not in history.there()
    history.add("after.py", b"text", FOUND)
    assert len(written) == 2
