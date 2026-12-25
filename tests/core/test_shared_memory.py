"""The share of a process's memory that is its own, as Linux tells it."""

import mmap
import os
import subprocess
import sys

import pytest

from candide.core import shared_memory
from candide.core.shared_memory import SharedMemory

MB = 1_000_000


@pytest.fixture
def folder(tmp_path):
    def says(pid, rss, pss):
        (tmp_path / str(pid)).mkdir(exist_ok=True)
        text = f"55-7f ---p 00000000 00:00 0    [rollup]\nRss:     {rss} kB\nPss:     {pss} kB\nPss_Dirty:  1 kB\n"
        (tmp_path / str(pid) / "smaps_rollup").write_text(text)

    says.path = str(tmp_path)
    return says


def test_what_is_others_is_taken_off_and_looked_at_again_later(folder):
    folder(7, 100_000, 60_000)
    shared = SharedMemory(folder.path)
    assert shared.own(7, 1.0, 100 * MB) == 100 * MB  # not known yet
    shared.look(0.0, [(7, 1.0, 100 * MB)])
    assert shared.own(7, 1.0, 100 * MB) == 100 * MB - 40_000 * 1024
    assert shared.own(7, 2.0, 100 * MB) == 100 * MB  # another process with its number
    assert shared.own(7, 1.0, 30 * MB) == 0

    folder(7, 100_000, 90_000)
    shared.look(30.0, [(7, 1.0, 100 * MB)])
    assert shared.own(7, 1.0, 100 * MB) == 100 * MB - 40_000 * 1024
    shared.look(61.0, [(7, 1.0, 100 * MB)])
    assert shared.own(7, 1.0, 100 * MB) == 100 * MB - 10_000 * 1024


def test_a_small_process_or_one_the_system_does_not_tell_of_counts_whole(folder):
    folder(1, 1000, 10)
    shared = SharedMemory(folder.path)
    shared.look(0.0, [(1, 0.0, 1 * MB), (2, 0.0, 50 * MB)])
    assert (shared.own(1, 0.0, 1 * MB), shared.own(2, 0.0, 50 * MB)) == (1 * MB, 50 * MB)


def test_a_reading_looks_at_the_largest_first_and_leaves_the_rest_to_the_next(folder, monkeypatch):
    monkeypatch.setattr(shared_memory, "_BUDGET", 0.0)
    shared, sizes = SharedMemory(folder.path), [(pid, 0.0, pid * 30 * MB) for pid in (1, 2, 3)]
    for pid in (1, 2, 3):
        folder(pid, 20_000, 10_000)
    known = []
    for at in range(3):
        shared.look(float(at), sizes)
        known.append({pid for pid, started, size in sizes if shared.own(pid, started, size) != size})
    assert known == [{3}, {2, 3}, {1, 2, 3}]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux tells it")
def test_memory_two_real_processes_share_is_split_between_them(tmp_path):
    file = tmp_path / "shared"
    file.write_bytes(b"x" * 64 * MB)
    code = f"import mmap,time; f=open({str(file)!r}); m=mmap.mmap(f.fileno(),0,prot=mmap.PROT_READ); m[::4096]; print(1,flush=True); time.sleep(60)"
    both = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE) for _ in range(2)]
    try:
        for each in both:
            each.stdout.readline()
        size = int(open(f"/proc/{both[0].pid}/statm").read().split()[1]) * mmap.PAGESIZE
        shared = SharedMemory()
        shared.look(0.0, [(both[0].pid, 0.0, size)])
        assert size > 64 * MB and shared.own(both[0].pid, 0.0, size) < size - 30 * MB
        assert os.path.exists("/proc/self/smaps_rollup")
    finally:
        for each in both:
            each.kill()
            each.communicate()
