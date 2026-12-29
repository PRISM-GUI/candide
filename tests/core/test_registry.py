import errno
import os
import pathlib
import signal
import stat
import subprocess
import sys

import pytest

from candide.core import registry
from candide.core.registry import Taken, claim, entries

_CLAIMS = """
import sys, time
from candide.core.registry import Taken, claim
try:
    held = claim(sys.argv[1])
except Taken:
    print("taken", flush=True)
else:
    print("claimed", flush=True)
    sys.stdin.read()
"""


def _claimer(folder):
    return subprocess.Popen(
        [sys.executable, "-c", _CLAIMS, str(folder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )


def test_a_folder_is_claimed_once(tmp_path):
    held = claim(tmp_path)
    with pytest.raises(Taken) as taken:
        claim(tmp_path)
    assert taken.value.entry.pid == os.getpid() and taken.value.entry.folder == tmp_path.resolve()
    assert [entry.folder for entry in entries()] == [tmp_path.resolve()]
    held.release()


def test_a_released_folder_can_be_claimed(tmp_path):
    claim(tmp_path).release()
    assert entries() == []
    claim(tmp_path).release()


def test_what_was_announced_is_read(tmp_path):
    held = claim(tmp_path)
    assert not entries()[0].background
    held.announce("/run/door", "secret")
    (entry,) = entries()
    assert entry.background and (entry.address, entry.key) == ("/run/door", "secret")
    assert "secret" not in repr(entry)
    held.release()


def test_a_killed_process_leaves_nothing(tmp_path):
    other = _claimer(tmp_path)
    assert other.stdout.readline() == "claimed\n"
    assert [entry.pid for entry in entries()] == [other.pid]
    other.send_signal(signal.SIGKILL if os.name != "nt" else signal.SIGTERM)
    other.communicate()
    assert entries() == []
    claim(tmp_path).release()


def test_two_at_once_one_wins(tmp_path):
    others = [_claimer(tmp_path) for _ in range(8)]
    said = [other.stdout.readline().strip() for other in others]
    for other in others:
        other.communicate()
    assert sorted(said) == ["claimed"] + ["taken"] * 7


def test_looking_does_not_get_in_the_way_of_claiming(tmp_path, monkeypatch):
    claim(tmp_path).release()
    looking = registry._open_lock(registry._files(tmp_path.resolve())[0])
    assert registry._lock(looking, shared=True)
    import threading

    threading.Timer(0.1, os.close, [looking]).start()
    claim(tmp_path).release()


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_the_files_are_the_users_only(tmp_path):
    held = claim(tmp_path)
    held.announce("a", "k")
    folder = registry._folder()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(file.stat().st_mode) for file in folder.iterdir()} == {0o600}
    held.release()


@pytest.mark.skipif(os.name == "nt", reason="needs symlinks")
def test_a_symlink_is_the_same_folder(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    held = claim(tmp_path / "real")
    with pytest.raises(Taken):
        claim(tmp_path / "link")
    held.release()


def test_an_unreadable_entry_is_no_reason_to_fail(tmp_path):
    held = claim(tmp_path)
    next(registry._folder().glob("*.json")).write_text("{")
    assert entries() == []
    with pytest.raises(Taken) as taken:
        claim(pathlib.Path(tmp_path))
    assert taken.value.entry is None
    held.release()


def test_a_disk_without_locks_does_not_prevent_opening(tmp_path, monkeypatch):
    def refuse(*_args, **_how):
        raise OSError(errno.ENOLCK, "no locks available")

    monkeypatch.setattr(registry, "_lock", refuse)
    claim(tmp_path).release()
    assert entries() == []


def test_a_background_project_without_its_door_yet_is_starting(tmp_path):
    held = claim(tmp_path, background=True)
    (entry,) = entries()
    assert entry.starting and not entry.background
    held.announce("/run/door", "secret")
    assert entries()[0].background and not entries()[0].starting
    held.release()
    held = claim(tmp_path)
    assert not entries()[0].starting
    held.release()


def test_a_folder_whose_file_cannot_be_written_keeps_no_lock(tmp_path, monkeypatch):
    def refuse(_claim):
        raise OSError("no space left")

    with monkeypatch.context() as patched:
        patched.setattr(registry.Claim, "_write", refuse)
        with pytest.raises(OSError):
            claim(tmp_path)
    claim(tmp_path).release()


def test_a_folder_has_the_name_the_disk_gives_it():
    disk = {"/": ["Users", "tmp"], "/Users": ["Ana", "bob"], "/Users/Ana": ["Prog", "Cafe\u0301", "lib", "Lib"]}

    def names(folder):
        # The disk's folders are written as POSIX paths; `str` of one separates with `\` on Windows.
        if folder.as_posix() not in disk:
            raise PermissionError(folder)
        return disk[folder.as_posix()]

    def named(text):
        return registry.as_on_disk(pathlib.PurePosixPath(text), names).as_posix()

    assert named("/users/ana/prog") == "/Users/Ana/Prog"
    assert named("/Users/Ana/Prog") == "/Users/Ana/Prog"
    assert named("/Users/ana/caf\u00e9") == "/Users/Ana/Cafe\u0301"
    assert (named("/Users/Ana/lib"), named("/Users/Ana/Lib")) == ("/Users/Ana/lib", "/Users/Ana/Lib")
    assert named("/users/BOB/Hidden/x") == "/Users/bob/Hidden/x"


def test_on_a_mac_two_cases_are_one_folder(tmp_path, monkeypatch):
    (tmp_path / "Prog").mkdir()
    monkeypatch.setattr(registry.sys, "platform", "darwin")
    held = claim(tmp_path / "Prog")
    with pytest.raises(Taken):
        claim(tmp_path / "prog")
    held.release()


def test_a_file_that_cannot_be_removed_does_not_keep_the_folder(tmp_path, monkeypatch):
    held = claim(tmp_path)

    def refuse(*_args, **_how):
        raise PermissionError("another process reads it")

    with monkeypatch.context() as patched:
        patched.setattr(pathlib.Path, "unlink", refuse)
        held.release()
    claim(tmp_path).release()
