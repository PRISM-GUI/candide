import datetime
import json
import os
import struct

import pytest

from candide.core import crashes
from candide.core.crashes import Crash, core_kept_of, crashes_of, is_core_file, label, systemd_crashes


def _elf(kind, order=1):
    return b"\x7fELF" + bytes([2, order, 1]) + bytes(9) + struct.pack("<H" if order == 1 else ">H", kind) + bytes(20)


@pytest.fixture
def no_systemd(monkeypatch):
    monkeypatch.setattr(crashes.programs, "find", lambda _name, outside=(): None)


def test_a_core_file_is_known_by_what_it_holds(tmp_path):
    for name, data, expected in (("core", _elf(4), True), ("big", _elf(4, order=2), True), ("program", _elf(2), False), ("text", b"core", False), ("empty", b"", False)):
        (tmp_path / name).write_bytes(data)
        assert is_core_file(tmp_path / name) is expected, name
    assert not is_core_file(tmp_path) and not is_core_file(tmp_path / "none")


def test_a_mach_o_file_too_short_to_hold_its_kind_is_no_core_file(tmp_path):
    for name, data, expected in (("short", b"\xcf\xfa\xed\xfe", False), ("core", b"\xcf\xfa\xed\xfe" + bytes(8) + struct.pack("<I", 4), True)):
        (tmp_path / name).write_bytes(data)
        assert is_core_file(tmp_path / name) is expected, name


def test_those_of_the_folder_the_last_first(tmp_path, no_systemd):
    for name, when, data in (("core.12", 100, _elf(4)), ("core", 200, _elf(4)), ("core.c", 300, b"int x;"), ("score", 400, _elf(4))):
        (tmp_path / name).write_bytes(data)
        os.utime(tmp_path / name, (when, when))
    assert [crash.program for crash in crashes_of(tmp_path)] == ["core", "core.12"]


def test_those_systemd_kept_of_the_projects_programs(tmp_path):
    given = {"time": 1716533617077087, "pid": 7, "uid": 1, "gid": 1, "sig": 11, "corefile": "present", "exe": str(tmp_path / "build" / "app"), "size": 9}
    listed = [given, {**given, "corefile": "missing"}, {**given, "exe": "/usr/bin/other"}, {**given, "exe": None}, 3]
    assert systemd_crashes(json.dumps(listed), tmp_path) == [Crash("build/app", 1716533617.077087, "SIGSEGV", pid=7)]
    assert systemd_crashes("No coredumps found.", tmp_path) == [] == systemd_crashes("", tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="a shell script")
def test_systemd_writes_one_at_a_time_for_the_user_only(tmp_path, monkeypatch):
    tool = tmp_path / "coredumpctl"
    tool.write_text('#!/bin/sh\n[ "$2" = 7 ] || { echo "No match found." >&2; exit 1; }\nprintf core-of-7 > "${3#--output=}"\n')
    tool.chmod(0o755)
    monkeypatch.setattr(crashes.programs, "find", lambda _name, outside=(): str(tool))
    path = core_kept_of(7, tmp_path / "kept", tmp_path)
    assert path.read_text() == "core-of-7" and path.stat().st_mode & 0o077 == 0
    with pytest.raises(OSError, match="No match found"):
        core_kept_of(8, tmp_path / "kept", tmp_path)
    assert not path.exists()


def test_when_it_was_is_said_as_people_do():
    now = datetime.datetime(2026, 12, 26, 20, 0)
    said = lambda *day: label(Crash("app", datetime.datetime(*day).timestamp(), "SIGABRT"), now)  # noqa: E731
    assert said(2026, 12, 26, 14, 3) == "app  SIGABRT, today at 14:03" and said(2026, 12, 25, 23, 59) == "app  SIGABRT, yesterday at 23:59"
    assert said(2026, 12, 1, 8, 0) == "app  SIGABRT, 1 December 2026 at 08:00"
