"""Arduino sketches, built and loaded by a fake arduino-cli that answers as the real one. Nothing is plugged in."""

import os
import pathlib
import sys

import pytest

from candide.core.new_project import generate
from candide.core import serial_port
from candide.core.serial_port import Port
from candide.core.setup import Page, Typed
from candide.core.templates import own_templates
from candide.core.trust import Trust
from candide.plugins import arduino, arduino_sketch
from candide.plugins.arduino_sketch import ArduinoError
from conftest import write_program
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake arduino-cli is a script")

CLI = """
import json, os, pathlib, sys
here, args = pathlib.Path(__file__).parent, sys.argv[1:]
with open(here / "asked", "a") as asked:
    print(*args, file=asked)
with open(here / "from", "a") as places:
    print(os.getcwd(), file=places)
if args[:2] == ["core", "list"]:
    print(json.dumps({"platforms": [{"id": "arduino:avr", "installed_version": "1.8.8"}]}))
elif args[:2] == ["board", "listall"]:
    print(json.dumps({"boards": [{"name": "Arduino Leonardo", "fqbn": "arduino:avr:leonardo"}]}))
elif args[:2] == ["lib", "search"]:
    needs = [{"name": "DHT sensor library"}]
    print(json.dumps({"libraries": [
        {"name": "DHTNEW", "latest": {"author": "Rob", "sentence": "Another DHT library"}},
        {"name": "DHT sensor library", "latest": {"author": "Adafruit <info@adafruit.com>", "sentence": "For DHT11", "provides_includes": ["DHT.h"]}},
        {"name": "Weather", "latest": {"dependencies": needs}},
    ]}))
elif args[:2] == ["lib", "list"]:
    there = (here / "libraries").read_text().splitlines() if (here / "libraries").exists() else []
    print(json.dumps({"installed_libraries": [{"library": {"name": name}} for name in there]}))
elif args[:2] == ["lib", "install"]:
    with open(here / "libraries", "a") as libraries:
        print(args[-1], file=libraries)
elif args[:2] == ["lib", "examples"]:
    folder = here / "DHTtester"
    folder.mkdir(exist_ok=True)
    (folder / "DHTtester.ino").write_text("void setup() {}")
    print(json.dumps({"examples": [{"library": {"name": "DHT sensor library", "examples": [str(folder)]}}]}))
elif args[:2] == ["core", "install"]:
    (here / "no_platform").unlink()
elif args[0] == "compile" and (here / "no_platform").exists():
    sys.exit("Error during build: Platform 'arduino:avr' not found: platform not installed")
elif args[0] == "compile" and "DHT.h" in next(pathlib.Path(args[-1]).glob("*.ino")).read_text() and not (here / "libraries").exists():
    sys.exit(f"{next(pathlib.Path(args[-1]).glob('*.ino'))}:1:10: fatal error: DHT.h: No such file or directory")
elif args[0] == "compile":
    folder = pathlib.Path(args[-1]).resolve()
    main = folder / (folder.name + ".ino")
    if not main.is_file():
        sys.exit(f"Can't open sketch: main file missing from sketch: {main}")
    if "--library" in args:
        library = pathlib.Path(args[args.index("--library") + 1])
        for source in sorted(library.glob("src/*.cpp")):
            print(f"{source.resolve()}:3:1: warning: '{source.stem}' says one")
        print("/core/Arduino.h:3:1: warning: not yours")
    if "bad" in main.read_text():
        for _ in range(2):
            print(f"{main}:2:3: error: 'bad' was not declared in this scope")
        print("/core/Arduino.h:3:1: warning: not yours")
        sys.exit("exit status 1")
    print("Sketch uses 1612 bytes (5%) of program storage space. Maximum is 32256 bytes.")
    print("Global variables use 205 bytes (10%) of dynamic memory, leaving 1843 bytes for local variables. Maximum is 2048 bytes.")
elif args[0] == "upload" and (here / "said").exists():
    sys.exit((here / "said").read_text())
"""


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "arduino-cli", CLI)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    return bin


def made(tmp_path, board="arduino_uno", name="blink", trusted=True):
    root = tmp_path / name
    generate(own_templates()[-1], root, {"project_name": "Blink", "board": board})
    if trusted:
        Trust().trust(root)
    return root


def opened(root):
    core = new_core(root)
    core.add_teardown(arduino.activate(core) or (lambda: None))
    return core


@pytest.fixture
def core(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(serial_port, "ports", lambda: [Port("/dev/ttyACM3", "2341:0043", "Arduino Uno")])
    core = opened(made(tmp_path))
    yield core
    core.close()


def _asked(tools):
    path = tools / "asked"
    return path.read_text().splitlines() if path.exists() else []


def test_a_build_says_how_full_the_chip_is(core, tools):
    board, root = core.board.now, core.workspace.root
    assert (board.title, board.build, board.load, board.speed) == ("Arduino Uno", "arduino.build", "arduino.load", 9600) and "2341:0043" in board.usb
    result = core.commands.run("arduino.build")
    assert result.exit_code == 0 and result.note == core.board.now.note == "5.0 % of the flash used, 10.0 % of the RAM"
    assert _asked(tools) == [f"compile --no-color --warnings more --jobs 0 --build-path {root / 'build' / 'arduino'} {root}"]


def test_what_does_not_compile_is_a_problem_once_and_is_not_loaded(core, tools):
    root = core.workspace.root
    (root / "blink.ino").write_text("void setup() {}\nbad\n")
    result = core.commands.run("arduino.load")
    assert (result.exit_code, result.errors, result.warnings) == (1, 1, 0) and not any("upload" in line for line in _asked(tools))
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line) == ("blink.ino", 1)


def test_a_copy_of_the_project_in_a_folder_of_another_name_is_built_too(tmp_path, tools):
    core = opened(made(tmp_path, name="agent-1"))
    assert core.commands.run("arduino.build").exit_code == 0
    main = core.workspace.root / "blink.ino"
    main.write_text("void setup() {}\nbad\n")
    assert core.commands.run("arduino.build").errors == 1
    (fact,) = core.facts.all("diagnostic")
    assert fact.location.path == "blink.ino"
    core.commands.run("arduino.build")
    assert not (core.workspace.root / "build").exists() and not pathlib.Path(_asked(tools)[-1].split()[-1]).exists()  # the copy
    core.close()


def test_what_a_link_in_the_project_leads_to_is_never_written(core, tmp_path, tools):
    root, outside = core.workspace.root, tmp_path / "outside"
    outside.mkdir()
    (outside / "sketch").mkdir()
    (outside / "sketch" / "mine").write_text("mine")
    (root / "build").symlink_to(outside)
    with pytest.raises(ArduinoError, match="build leads out of the project"):
        core.commands.run("arduino.build")
    (root / "sketch.yaml").unlink()
    (outside / "settings").write_text("mine")
    (root / "sketch.yaml").symlink_to(outside / "settings")
    with pytest.raises(ArduinoError, match="sketch.yaml is a link"):
        core.commands.run("arduino.use_board", board="arduino:avr:mega")
    assert (outside / "sketch" / "mine").read_text() == (outside / "settings").read_text() == "mine"


def test_a_file_that_cannot_be_read_is_not_written_over(core):
    path = core.workspace.root / "sketch.yaml"
    path.write_bytes(b"\xff\xfe not text")
    with pytest.raises(ArduinoError, match="sketch.yaml cannot be read"):
        core.commands.run("arduino.use_board", board="arduino:avr:mega")
    assert path.read_bytes() == b"\xff\xfe not text"


def test_arduino_cli_is_asked_from_a_folder_that_is_not_the_projects(core, tools):
    core.commands.run("arduino.boards")
    [check for each in core.tool_checks for check in each()]
    asked = zip(_asked(tools), (tools / "from").read_text().splitlines())
    assert {place for line, place in asked if not line.startswith(("compile", "upload"))} == {str(pathlib.Path.home())}


def test_load_builds_first_and_writes_to_the_boards_port(core, tools):
    root, build = core.workspace.root, core.workspace.root / "build" / "arduino"
    assert core.commands.run("arduino.load").exit_code == 0
    assert [line.split()[0] for line in _asked(tools)] == ["compile", "upload"]
    assert _asked(tools)[-1] == f"upload --no-color --port /dev/ttyACM3 --input-dir {build} {root}"
    core.serial.device = "/dev/ttyUSB7"  # opened in the Board panel
    core.commands.run("arduino.load")
    assert "--port /dev/ttyUSB7" in _asked(tools)[-1]


@pytest.mark.parametrize(
    ("there", "why"), [([], "No serial port is plugged in"), ([Port("/dev/a", "1:1"), Port("/dev/b", "2:2")], "open the board's in the Board panel")]
)
def test_a_board_that_is_not_found_is_said_before_anything_is_built(core, tools, monkeypatch, there, why):
    monkeypatch.setattr(serial_port, "ports", lambda: there)
    with pytest.raises(ArduinoError, match=f"where is the Arduino Uno.*{why}"):
        core.commands.run("arduino.load")
    assert _asked(tools) == []


def test_an_agent_asks_each_time_it_loads(core):
    info = next(info for info in core.commands.list() if info.name == "arduino.load")
    assert info.mutating and info.always_asks


def test_a_sketch_without_a_board_asks_for_one_and_keeps_it(core, tools):
    root = core.workspace.root
    (root / "sketch.yaml").unlink()
    with pytest.raises(ArduinoError, match="Build > Board"):
        core.commands.run("arduino.build")
    boards = core.commands.run("arduino.boards")
    assert boards["arduino:avr:nano"] == "Arduino Nano" and boards["arduino:avr:leonardo"] == "Arduino Leonardo"
    core.commands.run("arduino.use_board", board="arduino:avr:mega")
    assert (root / "sketch.yaml").read_text() == "default_fqbn: arduino:avr:mega\n" and core.board.now.title == "Arduino Mega 2560"


def test_nothing_runs_in_a_folder_that_is_not_trusted(tmp_path, tools):
    core = opened(made(tmp_path, trusted=False))
    for command, arguments in (("arduino.build", {}), ("arduino.load", {}), ("arduino.use_board", {"board": "arduino:avr:mega"})):
        with pytest.raises(ArduinoError, match="trust this folder first"):
            core.commands.run(command, **arguments)
    assert len(core.commands.run("arduino.boards")) == 6  # the usual ones: arduino-cli is not asked
    assert [check.title for each in core.tool_checks for check in each()] == ["arduino-cli"]
    assert _asked(tools) == [] and "uno" in (core.workspace.root / "sketch.yaml").read_text()
    core.close()


def test_what_is_missing_is_said_with_how_to_get_it(core, tools):
    assert [(check.title, check.missing) for each in core.tool_checks for check in each()] == [("arduino-cli", False), ("Arduino Uno compiler", False)]
    core.commands.run("arduino.use_board", board="arduino:renesas_uno:minima")
    (check,) = [check for each in core.tool_checks for check in each() if check.missing]
    assert check.title == "Arduino Uno R4 Minima compiler" and check.fix == Typed("arduino-cli core install arduino:renesas_uno")


def test_without_arduino_cli_the_build_says_how_to_get_it(core, monkeypatch):
    monkeypatch.setattr(arduino_sketch, "find", lambda *_args, **_more: None)
    with pytest.raises(ArduinoError, match="arduino-cli is not installed: File > Set Up Tools"):
        core.commands.run("arduino.build")
    (check,) = [check for each in core.tool_checks for check in each()]
    assert check.missing and check.needed and isinstance(check.fix, (Typed, Page))


def test_a_library_that_the_sketch_lacks_is_found_and_installed(core, tools):
    sketch = core.workspace.root / "blink.ino"
    sketch.write_text("#include <DHT.h>\n" + sketch.read_text())
    run = core.commands.run
    assert run("arduino.lacking").header == "" and run("arduino.build").exit_code != 0
    lack = run("arduino.lacking")
    assert lack.sure and str(lack.libraries[0]) == "DHT sensor library, by Adafruit: For DHT11"
    assert run("arduino.install_library", name="DHT sensor library").exit_code == 0
    assert [library.name for library in run("arduino.libraries") if library.installed] == ["DHT sensor library"]
    assert run("arduino.build").exit_code == 0 and run("arduino.lacking").header == ""
    assert [(each.library, each.name) for each in run("arduino.examples")] == [("DHT sensor library", "DHTtester")]


@pytest.mark.parametrize("name", ["--git-url", "nobody's", "DHT sensor library@1.0", ""])
def test_only_a_library_of_the_catalogue_is_installed(core, tools, name):
    with pytest.raises(ArduinoError):
        core.commands.run("arduino.install_library", name=name)
    assert not [line for line in _asked(tools) if line.startswith("lib install")]


def test_the_compiler_a_board_lacks_is_installed(core, tools):
    (tools / "no_platform").touch()
    run = core.commands.run
    assert run("arduino.build").exit_code != 0 and run("arduino.lacking").platform == "arduino:avr"
    assert run("arduino.install_compiler").exit_code == 0 and run("arduino.build").exit_code == 0
    assert "core install --no-color arduino:avr" in _asked(tools)


def test_the_boards_plugged_in_are_told_first(core):
    boards = core.commands.run("arduino.boards")
    assert next(iter(boards.items())) == ("arduino:avr:uno", "Arduino Uno  (plugged in)") and boards["arduino:avr:mega"] == "Arduino Mega 2560"


def test_a_board_that_does_not_answer_is_helped(core, tools):
    (tools / "said").write_text("avrdude: ser_open(): can't open device \"/dev/ttyACM3\": Permission denied")
    shown = {}
    core.output.write = lambda run, lines, write=core.output.write: (shown.setdefault(run, []).extend(lines), write(run, lines))
    assert core.commands.run("arduino.load").exit_code == 1
    last = shown[max(shown)]
    assert "Permission denied" in last[0] and "Is the Arduino Uno plugged in?" in last and any("usermod" in line for line in last)
    core.commands.run("arduino.use_board", board="arduino:avr:nano")
    (tools / "said").write_text("avrdude: stk500_getsync() attempt 10 of 10: not in sync: resp=0x00")
    core.commands.run("arduino.load")
    assert "old bootloader" in shown[max(shown)][-1]


def test_other_projects_are_left_alone(tmp_path):
    (tmp_path / "a.ino").write_text("")
    (tmp_path / "platformio.ini").write_text("")
    assert arduino.activate(new_core(tmp_path)) is None
    (tmp_path / "platformio.ini").unlink()
    (tmp_path / "a.ino").unlink()
    assert arduino.activate(new_core(tmp_path)) is None
