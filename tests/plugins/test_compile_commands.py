import json
import pathlib
import threading
import types

from conftest import write_program

from candide.plugins.compile_commands import FileCommands, commands_file, for_header, nearest_compiled, said_features, users_of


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
        host=None, commands_left=None, compile_commands=None, module_map=types.SimpleNamespace(observe=keep, uses=lambda: users),
        workspace=types.SimpleNamespace(active_build=None, root=tmp_path, observe_model=keep, files=lambda: ["a.cpp", "a.hpp"]),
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


def test_a_command_read_before_another_is_never_told_after_it(tmp_path):
    told, readers, published = [], [], threading.Event()
    keep = lambda read: readers.append(read) or (lambda: None)  # noqa: E731
    file = tmp_path / "compile_commands.json"

    def write(flag):
        file.write_text(json.dumps([{"directory": str(tmp_path), "file": "a.cpp", "command": f"c++ {flag} -c a.cpp"}]))

    def tell(news):
        told.append(news)
        published.set()

    write("-DA")
    core = types.SimpleNamespace(
        host=None, commands_left=None, compile_commands=None, module_map=types.SimpleNamespace(observe=keep, uses=lambda: [("a.cpp", "a.hpp")]),
        workspace=types.SimpleNamespace(active_build=None, root=tmp_path, observe_model=keep, files=lambda: ["a.cpp", "a.hpp"]),
        runner=types.SimpleNamespace(read_text=pathlib.Path.read_text),
    )
    commands = FileCommands(core, tell, tuple)
    read = commands._commands

    def read_then_wait_for_the_worker():
        now = read()
        if not threading.current_thread().name.startswith("candide-headers"):  # the worker's own read must not wait
            published.wait(2)
        return now

    try:
        commands.opened("a.hpp")
        commands._worker.submit(lambda: None).result()
        assert [next(iter(each.values()))["compilationCommand"][1] for each in told] == ["-DA"]
        write("-DB")
        published.clear()
        commands._commands = read_then_wait_for_the_worker
        opener = threading.Thread(target=lambda: commands.opened("a.hpp"))
        opener.start()
        readers[0]()  # the model changed: the worker reads -DB meanwhile
        commands._worker.submit(lambda: None).result()
        published.set()
        opener.join(5)
        assert [next(iter(each.values()))["compilationCommand"][1] for each in told][-1] == "-DB"
    finally:
        commands.stop()


def test_a_library_of_headers_is_read_with_its_own_include_folder_until_a_build_compiles_it(tmp_path):
    (tmp_path / "include/lib").mkdir(parents=True)
    told, readers = [], []
    keep = lambda read: readers.append(read) or (lambda: None)  # noqa: E731
    core = types.SimpleNamespace(
        host=None, commands_left=None, compile_commands=None, module_map=types.SimpleNamespace(observe=keep, uses=list),
        workspace=types.SimpleNamespace(active_build=None, root=tmp_path, observe_model=keep, files=lambda: ["include/lib/a.hpp", "test/a.cpp"]),
        runner=types.SimpleNamespace(read_text=lambda path: path.read_text() if path.exists() else None),
    )
    commands = FileCommands(core, told.append)
    try:
        commands.opened("include/lib/a.hpp")
        commands.opened("test/a.cpp")
        commands._worker.submit(lambda: None).result()
        assert {name: each["compilationCommand"][1:4] for some in told for name, each in some.items()} == {
            str(tmp_path / "include/lib/a.hpp"): [f"-I{tmp_path / 'include'}", "-x", "c++-header"],
            str(tmp_path / "test/a.cpp"): [f"-I{tmp_path / 'include'}", "-x", "c++"],
        }
        (tmp_path / "compile_commands.json").write_text(json.dumps([{"directory": str(tmp_path), "file": "test/a.cpp", "arguments": ["g++", "-DX", "test/a.cpp"]}]))
        readers[0]()
        commands._worker.submit(lambda: None).result()
        assert told[-1] == {str(tmp_path / "test/a.cpp"): {"workingDirectory": str(tmp_path), "compilationCommand": ["g++", "-DX", "test/a.cpp"]}}
    finally:
        commands.stop()


def test_a_list_left_by_a_script_is_looked_for_away_from_the_window(tmp_path, monkeypatch):
    left = tmp_path / "fw" / "build" / "compile_commands.json"
    left.parent.mkdir(parents=True)
    left.write_text("[]")
    who, relisted, keep = [], [], lambda read: lambda: None
    core = types.SimpleNamespace(
        host=None, commands_left=None, compile_commands=None, module_map=types.SimpleNamespace(observe=keep, uses=lambda: []),
        workspace=types.SimpleNamespace(
            active_build=None, root=tmp_path, observe_model=keep, files=lambda: who.append(threading.current_thread().name) or ["fw/main.c"]),
        runner=types.SimpleNamespace(read_text=pathlib.Path.read_text),
    )
    commands = FileCommands(core, lambda _told: None, relisted=lambda: relisted.append(commands_file(core)))
    try:
        commands.opened("fw/main.c")
        commands.look_again()
        commands._worker.submit(lambda: None).result()
        assert relisted == [left] and who and all(name.startswith("candide-headers") for name in who)
    finally:
        commands.stop()
