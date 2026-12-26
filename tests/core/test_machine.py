import types

import pytest

from candide.core import machine

GB = 1 << 30


@pytest.fixture
def groups(tmp_path, monkeypatch):
    """The whole machine: 64 GB, 40 of them free, 72 processors."""
    monkeypatch.setattr(machine, "_GROUPS", tmp_path / "cgroup")
    monkeypatch.setattr(machine, "_OWN_GROUP", tmp_path / "own")
    monkeypatch.setattr(machine.psutil, "virtual_memory", lambda: types.SimpleNamespace(total=64 * GB, available=40 * GB))
    monkeypatch.setattr(machine.os, "sched_getaffinity", lambda _process: range(72), raising=False)

    def write(name, **files):
        (tmp_path / "own").write_text("12:cpu:/old\n0::/a/b\n")
        folder = tmp_path / "cgroup" / name
        folder.mkdir(parents=True, exist_ok=True)
        for file, text in files.items():
            (folder / file.replace("_", ".")).write_text(f"{text}\n")

    return write


def test_without_a_limit_it_is_the_whole_machine(groups):
    assert machine.memory() == (64 * GB, 40 * GB) and machine.processors() == 72
    groups("a/b", memory_max="max", memory_current="5", cpu_max="max 100000")
    assert machine.memory() == (64 * GB, 40 * GB) and machine.processors() == 72


def test_a_container_has_what_it_is_given(groups):
    groups("a/b", memory_max=32 * GB, memory_current=10 * GB, memory_stat=f"anon 5\ninactive_file {4 * GB}\n", cpu_max="150000 100000")
    assert machine.memory() == (32 * GB, 26 * GB) and machine.processors() == 2


def test_the_groups_above_limit_too(groups):
    groups("a/b", memory_max="max", cpu_max="400000 100000")
    groups("a", memory_max=8 * GB, memory_current=9 * GB, cpu_max="300000 100000")
    assert machine.memory() == (8 * GB, 0) and machine.processors() == 3


def test_what_is_not_understood_limits_nothing(groups):
    groups("a/b", memory_max="lots", memory_current="", cpu_max="1 0")
    assert machine.memory() == (64 * GB, 40 * GB) and machine.processors() == 72
