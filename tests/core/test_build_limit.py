from candide.core.build_limit import environment


def test_each_build_tool_is_told_in_its_way(monkeypatch):
    monkeypatch.setenv("GOFLAGS", "-mod=mod")
    assert environment(0) == {}
    assert environment(2) == {"CMAKE_BUILD_PARALLEL_LEVEL": "2", "CARGO_BUILD_JOBS": "2", "GOFLAGS": "-mod=mod -p=2"}
