import pytest

from candide.core import build_limit
from candide.core.build_limit import BY_MEMORY, environment, fewer, files_at_once, ran_out


def _computer(monkeypatch, free, processors):
    monkeypatch.setattr(build_limit.machine, "memory", lambda: (1 << 40, int(free * (1 << 30))))
    monkeypatch.setattr(build_limit.machine, "processors", lambda: processors)


def test_each_build_tool_is_told_in_its_way(monkeypatch):
    monkeypatch.setenv("GOFLAGS", "-mod=mod")
    assert environment(0) == {}
    assert environment(2) == {"CMAKE_BUILD_PARALLEL_LEVEL": "2", "CARGO_BUILD_JOBS": "2", "GOFLAGS": "-mod=mod -p=2"}


@pytest.mark.parametrize("free, files", [(0.5, 1), (4, 2), (9, 4), (500, 8)])
def test_the_free_memory_says_how_many_but_never_none_nor_more_than_the_processors(monkeypatch, free, files):
    _computer(monkeypatch, free, 8)
    assert files_at_once(BY_MEMORY) == files
    assert (files_at_once(0), files_at_once(6)) == (0, 6)


@pytest.mark.parametrize("line", [
    "c++: fatal error: Killed signal terminated program cc1plus",
    "clang++: error: unable to execute command: Killed",
    "collect2: fatal error: ld terminated with signal 9 [Killed]",
    "  process didn't exit successfully: `/usr/bin/rustc --crate-name x` (signal: 9, SIGKILL: kill)",
    "cc1plus: out of memory allocating 65536 bytes after a total of 1 bytes",
])
def test_what_ran_out_of_memory_is_known(line):
    assert ran_out(["[1/2] Compiling", line])


def test_other_failures_are_not_for_lack_of_memory():
    assert not ran_out(["a.cpp:1:1: error: no", "process didn't exit successfully: `target/debug/deps/x` (signal: 9, SIGKILL: kill)"])


def test_a_build_that_ran_out_of_memory_is_tried_with_less(monkeypatch):
    _computer(monkeypatch, 9, 8)
    assert fewer(0) == fewer(6) == BY_MEMORY  # 4
    assert (fewer(BY_MEMORY), fewer(4), fewer(3)) == (2, 2, 1)
    assert fewer(1) is None
    _computer(monkeypatch, 500, 8)
    assert fewer(0) == 4
