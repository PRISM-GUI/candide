import types

import pytest

from candide.core import build_limit
from candide.core.build_limit import BY_MEMORY, environment, files_at_once


def test_each_build_tool_is_told_in_its_way(monkeypatch):
    monkeypatch.setenv("GOFLAGS", "-mod=mod")
    assert environment(0) == {}
    assert environment(2) == {"CMAKE_BUILD_PARALLEL_LEVEL": "2", "CARGO_BUILD_JOBS": "2", "GOFLAGS": "-mod=mod -p=2"}


@pytest.mark.parametrize("free, files", [(0.5, 1), (4, 2), (9, 4), (500, 8)])
def test_the_free_memory_says_how_many_but_never_none_nor_more_than_the_processors(monkeypatch, free, files):
    monkeypatch.setattr(build_limit.psutil, "virtual_memory", lambda: types.SimpleNamespace(available=int(free * (1 << 30))))
    monkeypatch.setattr(build_limit.os, "cpu_count", lambda: 8)
    assert files_at_once(BY_MEMORY) == files
    assert (files_at_once(0), files_at_once(6)) == (0, 6)
