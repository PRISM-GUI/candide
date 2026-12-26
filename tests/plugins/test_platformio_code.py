"""How a PlatformIO project's files are compiled, told to clangd, by a fake pio that answers as the real one."""

import hashlib
import json
import os
import sys

import pytest

from candide.core import machine
from candide.core.serial_port import Port
from candide.core.trust import Trust, user_state
from candide.plugins import platformio
from conftest import write_program
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake pio is a script")

PIO = """
import pathlib, shutil, sys
here, args = pathlib.Path(__file__).parent, sys.argv[1:]
with open(here / "asked", "a") as asked:
    print(*args, file=asked)
if "compiledb" in args:
    given = here / "database"
    if not given.exists():
        sys.exit(1)
    shutil.copyfile(given, "compile_commands.json")
    sys.exit(0)
print("RAM:   [=         ]   9.2% (used 188 bytes from 2048 bytes)")
print("Flash: [          ]   2.9% (used 924 bytes from 32256 bytes)")
"""

INI = """[platformio]
default_envs = uno

[env:uno]
platform = atmelavr
board = uno
framework = arduino
"""

COMMANDS = (
    "/tools/avr-g++ -o .pio/build/uno/src/main.cpp.o -c -mmcu=atmega328p src/main.cpp",
    "/tools/avr-g++ -o .pio/build/uno/src/other.cpp.o -c src/other.cpp",
    "/tools/avr-gcc -o .pio/build/uno/lib.c.o -c lib.c",
)


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "pio", PIO)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    monkeypatch.setattr(machine, "processors", lambda: 4)
    return bin


def made(tmp_path, trusted=True):
    root = tmp_path / "project"
    root.mkdir()
    (root / "platformio.ini").write_text(INI)
    (root / "src").mkdir()
    (root / "src" / "main.cpp").write_text("int main() {\n  return 0;\n}\n")
    if trusted:
        Trust().trust(root)
    return root


def opened(root):
    core = new_core(root)
    core.add_teardown(platformio.activate(core) or (lambda: None))
    return core


def give(tools, root, *commands):
    """The list the fake pio writes at the root when asked for the target compiledb."""
    entries = [{"command": command, "directory": str(root), "file": "src/main.cpp"} for command in commands or COMMANDS]
    (tools / "database").write_text(json.dumps(entries))


def folder_of(root):
    """Candide's own, outside the project: a project cannot bring a list."""
    folder = user_state() / "platformio" / hashlib.sha256(os.fsencode(root)).hexdigest()[:32]
    assert not folder.is_relative_to(root)
    return folder


def kept(root):
    return folder_of(root) / "compile_commands.json"


def _asked(tools):
    path = tools / "asked"
    return path.read_text().splitlines() if path.exists() else []


def _compiledb(tools):
    return [line for line in _asked(tools) if "compiledb" in line]


def test_the_list_pio_writes_is_moved_out_of_the_root_and_told(tools, tmp_path):
    root = made(tmp_path)
    give(tools, root)
    core = opened(root)
    started = []
    core.workspace.observe_build(started.append)
    assert core.commands.run("platformio.build").exit_code == 0
    assert _compiledb(tools) == ["run --environment uno --target compiledb"]
    assert not (root / "compile_commands.json").exists()  # never left at the root
    assert kept(root).read_bytes() == (tools / "database").read_bytes()  # moved, not rewritten
    said = core.compile_commands
    assert said is not None and said.folder == folder_of(root)
    assert said.compilers == ("/tools/avr-g++", "/tools/avr-gcc")  # the sorted distinct first words
    assert started == [None]  # clangd starts again: the active build is told
    core.close()


def test_a_list_of_the_users_own_is_kept_byte_for_byte_and_pio_is_not_asked(tools, tmp_path):
    root = made(tmp_path)
    own = root / "compile_commands.json"
    own.write_text('[{"command": "gcc -c src/main.cpp", "directory": ".", "file": "src/main.cpp"}]\n')
    before = own.read_bytes()
    core = opened(root)
    assert core.commands.run("platformio.build").exit_code == 0
    assert own.read_bytes() == before
    assert _compiledb(tools) == []
    assert core.compile_commands is None  # the user's own is read where it is, not through Candide
    core.close()


def test_not_asked_again_when_nothing_changed(tools, tmp_path):
    root = made(tmp_path)
    give(tools, root)
    core = opened(root)
    core.commands.run("platformio.build")
    core.commands.run("platformio.build")
    assert len(_compiledb(tools)) == 1
    (root / "src" / "other.cpp").write_text("")  # the list of the C/C++ files changed
    core.commands.run("platformio.build")
    assert len(_compiledb(tools)) == 2
    (root / "platformio.ini").write_text(INI + "\n[env:nano]\nboard = nano\n")
    core.commands.run("platformio.build")
    assert len(_compiledb(tools)) == 3
    core.close()


def test_a_failed_ask_changes_nothing_and_the_next_build_tries_again(tools, tmp_path):
    root = made(tmp_path)
    core = opened(root)
    assert core.commands.run("platformio.build").exit_code == 0
    assert _compiledb(tools) == ["run --environment uno --target compiledb"]  # no list given: the ask fails
    assert core.compile_commands is None and not (root / ".pio").exists()
    give(tools, root)
    core.commands.run("platformio.build")
    assert len(_compiledb(tools)) == 2 and core.compile_commands is not None
    core.close()


def test_a_broken_list_pio_writes_is_moved_but_not_told(tools, tmp_path):
    root = made(tmp_path)
    (tools / "database").write_text("not json")
    core = opened(root)
    assert core.commands.run("platformio.build").exit_code == 0
    assert not (root / "compile_commands.json").exists()
    assert kept(root).read_text() == "not json"  # moved all the same
    assert core.compile_commands is None
    core.close()


def test_loading_does_not_ask(tools, tmp_path, monkeypatch):
    monkeypatch.setattr(platformio, "ports", lambda: [Port("/dev/ttyACM3")])
    root = made(tmp_path)
    give(tools, root)
    core = opened(root)
    assert core.commands.run("platformio.load").exit_code == 0
    assert _compiledb(tools) == []
    core.close()


def test_the_kept_list_is_used_at_once_when_the_project_is_opened_again(tools, tmp_path):
    root = made(tmp_path)
    give(tools, root)
    core = opened(root)
    core.commands.run("platformio.build")
    core.close()
    again = opened(root)
    said = again.compile_commands
    assert said is not None and said.folder == folder_of(root)
    assert said.compilers == ("/tools/avr-g++", "/tools/avr-gcc")
    assert len(_compiledb(tools)) == 1  # opening asks pio nothing
    again.close()


def test_the_kept_list_is_not_used_in_a_folder_that_is_not_trusted(tools, tmp_path):
    root = made(tmp_path, trusted=False)
    folder = folder_of(root)
    folder.mkdir(parents=True)
    (folder / "compile_commands.json").write_text(
        json.dumps([{"command": "/tools/avr-g++ -c src/main.cpp", "directory": str(root), "file": "src/main.cpp"}])
    )
    core = opened(root)
    assert core.compile_commands is None
    core.close()


@pytest.mark.parametrize("text", ["not json", "{}", "[1]", '[{"command": 3}]', "[" * 1000])
def test_a_broken_kept_list_is_ignored(tools, tmp_path, text):
    root = made(tmp_path)
    folder = folder_of(root)
    folder.mkdir(parents=True)
    (folder / "compile_commands.json").write_text(text)
    core = opened(root)
    assert core.compile_commands is None
    core.close()


def test_a_compiler_is_named_only_when_its_path_is_absolute(tools, tmp_path):
    root = made(tmp_path)
    folder = folder_of(root)
    folder.mkdir(parents=True)
    (folder / "compile_commands.json").write_text(
        json.dumps([
            {"command": "/tools/avr-g++ -c src/main.cpp", "directory": str(root), "file": "src/main.cpp"},
            {"command": "avr-gcc -c lib.c", "directory": str(root), "file": "lib.c"},
        ])
    )
    core = opened(root)
    said = core.compile_commands
    assert said is not None and said.compilers == ("/tools/avr-g++",)
    core.close()
