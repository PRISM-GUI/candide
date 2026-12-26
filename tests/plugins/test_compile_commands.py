import pathlib
import types

from candide.plugins.compile_commands import HeaderCommands, for_header, nearest_compiled, users_of


def test_the_nearest_compiled_file_that_includes_a_header_is_found():
    entries = {"a/x.cpp": {}, "b/far.cpp": {}, "a/other.cpp": {}}
    users = users_of([("a/other.cpp", "a/x.hpp"), ("a/x.cpp", "a/x.hpp"), ("a/x.hpp", "in.hpp"), ("mid.hpp", "deep.hpp"), ("deep.hpp", "mid.hpp"), ("b/far.cpp", "mid.hpp")])
    assert nearest_compiled("a/x.hpp", entries, users) == "a/x.cpp"  # the one of the same name first
    assert nearest_compiled("deep.hpp", entries, users) == "b/far.cpp"
    assert nearest_compiled("alone.hpp", entries, users) is None


def test_a_header_is_compiled_as_the_file_that_includes_it(tmp_path):
    entry = {"directory": str(tmp_path / "b"), "file": "../a.cpp", "command": "ccache c++ -DX=1 -I../inc -MD -MF a.d -o a.o -c ../a.cpp"}
    made = for_header(tmp_path, "inc/a.hpp", entry)
    assert made == {"workingDirectory": str(tmp_path / "b"), "compilationCommand": ["c++", "-DX=1", "-I../inc", "-x", "c++-header", str(tmp_path / "inc/a.hpp")]}
    c = for_header(tmp_path, "a.h", {"directory": str(tmp_path), "file": "a.c", "arguments": ["cc", "-c", "a.c"]})
    assert c["compilationCommand"] == ["cc", "-x", "c-header", str(tmp_path / "a.h")]
    assert for_header(tmp_path, "part.cpp", entry)["compilationCommand"][-3:-1] == ["-x", "c++"]
    assert for_header(tmp_path, "a.h", {"directory": str(tmp_path), "file": "a.cpp", "arguments": ["cl.exe", "/DX", "a.cpp"]})["compilationCommand"][-2] == "/TP"


def test_the_commands_are_told_once_and_again_when_they_change(tmp_path):
    told, users = [], [("a.cpp", "a.hpp")]
    file = tmp_path / "compile_commands.json"

    def write(flag):
        file.write_text(f'[{{"directory": "{tmp_path.as_posix()}", "file": "a.cpp", "command": "c++ {flag} -c a.cpp"}}]')

    write("-DA")
    readers = []
    keep = lambda read: readers.append(read) or (lambda: None)  # noqa: E731
    core = types.SimpleNamespace(
        host=None, module_map=types.SimpleNamespace(observe=keep, uses=lambda: users),
        workspace=types.SimpleNamespace(active_build=None, root=tmp_path, observe_model=keep),
        runner=types.SimpleNamespace(read_text=pathlib.Path.read_text),
    )
    commands = HeaderCommands(core, told.append)

    def settled():
        commands._worker.submit(lambda: None).result()
        return [next(iter(each.values()))["compilationCommand"][1] for each in told]

    try:
        commands.opened("a.hpp")
        commands.opened("a.cpp")  # it has its own
        assert settled() == ["-DA"] and list(told[0]) == [str(tmp_path / "a.hpp")]
        readers[0]()
        assert settled() == ["-DA"]
        write("-DB")
        readers[0]()
        assert settled() == ["-DA", "-DB"]
        assert len(commands.of_open()) == 1
        commands.closed("a.hpp")
        assert commands.of_open() == {}
    finally:
        commands.stop()
