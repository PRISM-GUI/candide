import json
import pathlib
import types

from conftest import write_program

from candide.plugins.compile_commands import FileCommands, for_header, nearest_compiled, said_features, users_of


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


def _compiler(tmp_path):
    return str(write_program(tmp_path, "arm-g++", 'import sys; sys.stdin.read(); print("#define _POSIX_THREADS 1\\n#define _GNU_SOURCE \\n#define __arm__ 1\\n#define _LP64 1")'))


def test_what_a_compiler_turns_on_by_itself(tmp_path):
    assert said_features(_compiler(tmp_path)) == ["-D_POSIX_THREADS=1", "-D_GNU_SOURCE="]
    assert said_features(str(tmp_path / "none")) == []


def test_the_commands_are_told_once_and_again_when_they_change(tmp_path):
    asked, told, users = [], [], [("a.cpp", "a.hpp")]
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
    commands = FileCommands(core, told.append, lambda: asked)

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
        asked.append(_compiler(tmp_path))
        file.write_text(json.dumps([{"directory": str(tmp_path), "file": "a.cpp", "arguments": [asked[0], "-c", "a.cpp"]}]))
        readers[0]()
        settled()
        assert {name: each["compilationCommand"][1:3] for name, each in told[-1].items()} == dict.fromkeys(
            (str(tmp_path / "a.hpp"), str(tmp_path / "a.cpp")), ["-D_POSIX_THREADS=1", "-D_GNU_SOURCE="])
        commands.closed("a.hpp")
        commands.closed("a.cpp")
        assert commands.of_open() == {}
    finally:
        commands.stop()
