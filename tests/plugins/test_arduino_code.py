"""The C++ files beside a sketch, as clangd is told they are compiled, by a fake arduino-cli that answers as the real one."""

import json
import os
import pathlib
import sys
import time

import pytest

from candide.core.workspace import CompileCommands
from candide.core.trust import Trust
from candide.plugins import arduino
from candide.plugins.arduino_code import own_commands
from candide.plugins.cpp_lang import _arguments
from conftest import write_program
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake arduino-cli is a script")

CLI = """
import json, pathlib, shutil, sys
args = sys.argv[1:]
with open(pathlib.Path(__file__).parent / "asked", "a") as asked:
    print(*args, file=asked)
if args[0] != "compile":
    sys.exit(0)
sketch, build = pathlib.Path(args[-1]), pathlib.Path(args[args.index("--build-path") + 1])
if not (sketch / (sketch.name + ".ino")).is_file():
    sys.exit("main file missing from sketch")
shutil.copytree(sketch, build / "sketch", dirs_exist_ok=True)
(build / "sketch" / (sketch.name + ".ino.cpp")).write_text("")
files = [*sorted((build / "sketch").rglob("*.cpp")), pathlib.Path("/core/wiring.c")]
says = [{"directory": str(sketch), "arguments": ["/tools/avr-g++", "-mmcu=atmega328p", "-I/core", str(file), "-o", f"{file}.o"], "file": str(file)} for file in files]
(build / "compile_commands.json").write_text(json.dumps(says))
print("Sketch uses 1612 bytes (5%) of program storage space. Maximum is 32256 bytes.")
"""

PROFILES = "profiles:\n  uno:\n    fqbn: arduino:avr:uno\n    platforms:\n      - platform: arduino:avr (1.8.8)\ndefault_profile: uno\n"


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "arduino-cli", CLI)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    return bin


def sketch(tmp_path, name="blink", trusted=True, said="default_fqbn: arduino:avr:uno\n"):
    root = tmp_path / name
    (root / "src/deep").mkdir(parents=True)
    (root / "blink.ino").write_text('#include "lamp.h"\n')
    (root / "lamp.h").write_text("")
    (root / "lamp.cpp").write_text("")
    (root / "src/deep/deep.cpp").write_text("")
    (root / "sketch.yaml").write_text(said)
    if trusted:
        Trust().trust(root)
    return root


@pytest.fixture
def opened():
    stops = []

    def open(root):
        core = new_core(root)
        stops.append(arduino.activate(core))
        return core

    yield open
    for stop in stops:
        stop()


def _wait(what):
    end = time.monotonic() + 10
    while not (found := what()) and time.monotonic() < end:
        time.sleep(0.01)
    return found


def _asked(tools):
    return [line for line in (tools / "asked").read_text().splitlines() if "--only-compilation-database" in line] if (tools / "asked").exists() else []


def _told(core):
    folder = core.compile_commands.folder
    return {pathlib.Path(each["file"]): each for each in json.loads((folder / "compile_commands.json").read_text())}


def test_clangd_is_told_how_the_files_themselves_are_compiled_not_their_copies(tmp_path, tools, opened):
    root = sketch(tmp_path)
    core = opened(root)
    assert _wait(lambda: core.compile_commands)
    told = _told(core)
    assert set(told) == {root / "lamp.cpp", root / "src/deep/deep.cpp"}
    assert told[root / "lamp.cpp"] == {
        "directory": str(root), "file": str(root / "lamp.cpp"), "arguments": ["/tools/avr-g++", "-mmcu=atmega328p", "-I/core", str(root / "lamp.cpp")],
    }
    folder = core.compile_commands.folder
    assert _arguments(core, None) == [f"--compile-commands-dir={folder}", "--query-driver=/tools/avr-g++"]
    core.compile_commands = CompileCommands(folder, ("/tools/avr-g++", "/tmp/*", "/a,/b"))
    assert _arguments(core, None) == [f"--compile-commands-dir={folder}", "--query-driver=/tools/avr-g++"]  # it reads them as patterns
    assert not folder.is_relative_to(root) and not (root / "build").exists()


def test_a_sketch_in_a_folder_of_another_name_too(tmp_path, tools, opened):
    root = sketch(tmp_path, name="copy")
    core = opened(root)
    assert _wait(lambda: core.compile_commands)
    assert root / "lamp.cpp" in _told(core)


def test_clangd_starts_again_the_first_time_only(tmp_path, tools, opened):
    """After that it sees by itself that the file changed."""
    root = sketch(tmp_path)
    core = opened(root)
    started = []
    core.workspace.observe_build(started.append)
    assert _wait(lambda: core.compile_commands and started)
    (root / "more.cpp").write_text("")
    for told in list(core.workspace._observers):
        told({"more.cpp"})
    assert _wait(lambda: root / "more.cpp" in _told(core)) and len(started) == 1
    for told in list(core.workspace._observers):
        told({"notes.md", "build/arduino/sketch/lamp.cpp"})
    assert len(_asked(tools)) == 2


@pytest.mark.parametrize("why", ["not trusted", "no board", "no such file"])
def test_nothing_is_asked_when_it_may_not_or_need_not(tmp_path, tools, opened, why):
    root = sketch(tmp_path, trusted=why != "not trusted", **({"said": ""} if why == "no board" else {}))
    if why == "no such file":
        for path in ("lamp.h", "lamp.cpp", "src/deep/deep.cpp"):
            (root / path).unlink()
    core = opened(root)
    time.sleep(0.3)
    assert not _asked(tools) and core.compile_commands is None and _arguments(core, None) == []


@pytest.mark.parametrize("said", [PROFILES, PROFILES.replace("profiles", '"pro\\x66iles"'), "default_fqbn: arduino:avr:uno\nnew_in_arduino: 1\n"])
def test_what_may_download_a_compiler_waits_for_a_build_of_the_same_file(tmp_path, tools, opened, said):
    """arduino-cli fetches what a profile names, even when the board is given beside it."""
    root = sketch(tmp_path, said=said)
    core = opened(root)
    time.sleep(0.3)
    assert not _asked(tools) and core.compile_commands is None
    core.commands.run("arduino.build")
    assert _wait(lambda: core.compile_commands) and len(_asked(tools)) == 1
    (root / "sketch.yaml").write_text(said.replace("1.8.8", "1.8.6") + "# another\n")
    for told in list(core.workspace._observers):
        told({"sketch.yaml"})
    time.sleep(0.3)
    assert len(_asked(tools)) == 1


def test_what_is_not_the_projects_is_left_out(tmp_path):
    root, copied = tmp_path / "blink", tmp_path / "made"
    root.mkdir()
    (root / "lamp.cpp").write_text("")
    (tmp_path / "other.cpp").write_text("")
    (root / "link.cpp").symlink_to(tmp_path / "other.cpp")
    entries = [{"file": str(copied / name), "directory": "/", "arguments": ["g++", str(copied / name)]} for name in ("lamp.cpp", "link.cpp", "gone.cpp", "../other.cpp")]
    assert [each["file"] for each in own_commands(json.dumps(entries), copied, root, root)] == [str(root / "lamp.cpp")]
    for wrong in ("", "{}", "[1]", '[{"file": 3}]', '[{"file": "a", "arguments": "b"}]', "[" * 100_000):
        assert own_commands(wrong, copied, root, root) == []
