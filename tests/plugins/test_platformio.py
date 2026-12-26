"""PlatformIO projects, built and loaded by a fake pio that answers as the real one. Nothing is plugged in."""

import json
import os
import sys

import pytest

from candide.core import machine
from candide.core.serial_port import Port
from candide.core.setup import Typed
from candide.core.trust import Trust
from candide.plugins import platformio
from candide.plugins.platformio import PlatformioError
from conftest import write_program
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake pio is a script")

PIO = """
import os, pathlib, sys
here, args = pathlib.Path(__file__).parent, sys.argv[1:]
with open(here / "asked", "a") as asked:
    print(*args, file=asked)
with open(here / "from", "a") as places:
    print(os.getcwd(), file=places)
with open(here / "environment", "a") as environment:
    print(os.environ.get("PLATFORMIO_NO_ANSI", ""), file=environment)
said = here / "said"
if said.exists():
    text = said.read_text()
    print(text, end="")
    sys.exit(1 if "error:" in text else 0)
print("RAM:   [=         ]   9.2% (used 188 bytes from 2048 bytes)")
print("Flash: [          ]   2.9% (used 924 bytes from 32256 bytes)")
"""

INI = """[platformio]
default_envs = uno

[env:uno]
platform = atmelavr
board = uno
framework = arduino

[env:nano]
platform = atmelavr
board = nano
framework = arduino
monitor_speed = 115200
"""


@pytest.fixture
def tools(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "pio", PIO)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    monkeypatch.setattr(machine, "processors", lambda: 4)
    return bin


def made(tmp_path, text=INI, trusted=True):
    root = tmp_path / "project"
    root.mkdir()
    (root / "platformio.ini").write_text(text)
    (root / "src").mkdir()
    (root / "src" / "main.cpp").write_text("int main() {\n  bad\n  return 0;\n}\n")
    if trusted:
        Trust().trust(root)
    return root


def opened(root, kept=None):
    core = new_core(root)
    if kept is not None:
        kept.mkdir(exist_ok=True)
        core.persist_dir = kept
    core.add_teardown(platformio.activate(core) or (lambda: None))
    return core


@pytest.fixture
def core(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(platformio, "ports", lambda: [Port("/dev/ttyACM3", "2341:0043", "Arduino Uno")])
    core = opened(made(tmp_path))
    yield core
    core.close()


def _asked(tools):
    path = tools / "asked"
    return path.read_text().splitlines() if path.exists() else []


def test_a_build_says_how_full_the_chip_is(core, tools):
    board, root = core.board.now, core.workspace.root
    assert (board.title, board.build, board.load, board.speed) == ("uno  (atmelavr, uno)", "platformio.build", "platformio.load", 9600)
    result = core.commands.run("platformio.build")
    note = "flash 2.9% (924 of 32256 bytes), RAM 9.2% (188 of 2048 bytes)"
    assert result.exit_code == 0 and result.note == core.board.now.note == note
    assert _asked(tools) == ["run --environment uno --jobs 4 --target buildprog", "run --environment uno --target compiledb"]
    assert (tools / "from").read_text().splitlines() == [str(root), str(root)]  # in the project's folder
    assert (tools / "environment").read_text().splitlines() == ["true", ""]  # no ANSI codes to read; the compiledb ask is not shown


def test_what_does_not_compile_is_a_problem(core, tools):
    (tools / "said").write_text("src/main.cpp:2:3: error: 'bad' was not declared in this scope\n")
    result = core.commands.run("platformio.build")
    assert (result.exit_code, result.errors, result.warnings) == (1, 1, 0)
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line) == ("src/main.cpp", 1)


def test_a_librarys_warning_is_left_out_but_not_its_errors(core, tools):
    (tools / "said").write_text(
        ".pio/libdeps/uno/DHT/DHT.cpp:1:2: warning: not yours\n"
        "src/main.cpp:2:3: warning: yours\n"
        ".pio/libdeps/uno/DHT/DHT.cpp:3:4: error: libraries fail too\n"
    )
    result = core.commands.run("platformio.build")
    assert (result.exit_code, result.errors, result.warnings) == (1, 1, 1)
    found = {(fact.location.path, fact.data["severity"]) for fact in core.facts.all("diagnostic")}
    assert found == {("src/main.cpp", "warning"), (".pio/libdeps/uno/DHT/DHT.cpp", "error")}


def test_the_chosen_environment_is_used_and_kept(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(platformio, "ports", lambda: [Port("/dev/ttyACM3")])
    root, kept = made(tmp_path), tmp_path / "kept"
    core = opened(root, kept)
    assert core.commands.run("platformio.boards") == {"uno": "atmelavr, uno", "nano": "atmelavr, nano"}
    assert core.commands.run("platformio.use_board", board="nano") == "nano  (atmelavr, nano)"
    assert json.loads((kept / "platformio.json").read_text()) == {"environment": "nano"}
    assert (root / "platformio.ini").read_text() == INI  # the choice is not written into the project's file
    assert core.commands.run("platformio.build").exit_code == 0
    assert _asked(tools) == ["run --environment nano --jobs 4 --target buildprog", "run --environment nano --target compiledb"]
    assert (core.board.now.title, core.board.now.speed) == ("nano  (atmelavr, nano)", 115200)
    core.close()
    again = opened(root, kept)  # the choice survives a restart
    assert again.commands.run("platformio.build").exit_code == 0
    assert _asked(tools)[-2:] == ["run --environment nano --jobs 4 --target buildprog", "run --environment nano --target compiledb"]
    again.close()


def test_a_choice_that_no_longer_exists_falls_back_to_the_default(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(platformio, "ports", lambda: [Port("/dev/ttyACM3")])
    root, kept = made(tmp_path), tmp_path / "kept"
    core = opened(root, kept)
    core.commands.run("platformio.use_board", board="nano")
    (root / "platformio.ini").write_text("[env:uno]\nplatform = atmelavr\nboard = uno\n")
    assert core.commands.run("platformio.build").exit_code == 0
    assert _asked(tools) == ["run --environment uno --jobs 4 --target buildprog", "run --environment uno --target compiledb"]
    core.close()


@pytest.mark.parametrize("name", ["-uno", "my env", "../uno", ""])
def test_a_bad_name_is_refused(core, tools, name):
    with pytest.raises(PlatformioError):
        core.commands.run("platformio.use_board", board=name)
    assert _asked(tools) == []


def test_an_unknown_environment_is_refused(core, tools):
    with pytest.raises(PlatformioError, match="no environment named"):
        core.commands.run("platformio.use_board", board="ghost")
    assert _asked(tools) == []


def test_an_environment_whose_name_cannot_be_passed_to_pio_is_refused(tmp_path, tools, monkeypatch):
    monkeypatch.setattr(platformio, "ports", lambda: [Port("/dev/ttyACM3")])
    core = opened(made(tmp_path, text="[env:my env]\nboard = uno\n"))
    with pytest.raises(PlatformioError):
        core.commands.run("platformio.build")
    assert _asked(tools) == []
    core.close()


def test_nothing_runs_in_a_folder_that_is_not_trusted(tmp_path, tools):
    core = opened(made(tmp_path, trusted=False))
    for command, arguments in (
        ("platformio.build", {}),
        ("platformio.load", {}),
        ("platformio.use_board", {"board": "nano"}),
    ):
        with pytest.raises(PlatformioError, match="trust this folder first"):
            core.commands.run(command, **arguments)
    assert list(core.commands.run("platformio.boards")) == ["uno", "nano"]  # reading the file runs nothing
    assert _asked(tools) == []
    core.close()


def test_without_pio_the_build_says_how_to_get_it(core, monkeypatch):
    monkeypatch.setattr(platformio, "find", lambda *_args, **_more: None)
    with pytest.raises(PlatformioError, match="PlatformIO is not installed: File > Set Up Tools"):
        core.commands.run("platformio.build")
    (check,) = [check for each in core.tool_checks for check in each()]
    assert check.missing and check.needed and check.fix == Typed("uv tool install platformio")


def test_load_writes_to_the_boards_port(core, tools):
    assert core.commands.run("platformio.load").exit_code == 0
    assert _asked(tools)[-1] == "run --environment uno --jobs 4 --target upload --upload-port /dev/ttyACM3"
    core.serial.device = "/dev/ttyUSB7"  # opened in the Board panel
    core.commands.run("platformio.load")
    assert "--upload-port /dev/ttyUSB7" in _asked(tools)[-1]


@pytest.mark.parametrize(
    ("there", "why"),
    [([], "No serial port is plugged in"), ([Port("/dev/a", "1:1"), Port("/dev/b", "2:2")], "open the board's in the Board panel")],
)
def test_load_without_a_port_says_why_before_anything_is_run(core, tools, monkeypatch, there, why):
    monkeypatch.setattr(platformio, "ports", lambda: there)
    with pytest.raises(PlatformioError, match=why):
        core.commands.run("platformio.load")
    assert _asked(tools) == []


def test_an_agent_asks_each_time_it_loads(core):
    info = next(info for info in core.commands.list() if info.name == "platformio.load")
    assert info.mutating and info.always_asks


def test_the_model_is_the_project_itself(core):
    model = core.commands.run("platformio.model")
    assert model.folder == core.workspace.root and model.targets == () and model.tests == ()


def test_a_folder_without_platformio_ini_is_left_alone(tmp_path):
    assert platformio.activate(new_core(tmp_path)) is None


def test_who_builds_a_project_that_has_another_build_file_too(tmp_path, tools):
    root = made(tmp_path)
    (root / "CMakeLists.txt").write_text("project(library)\n")
    assert platformio.activate(new_core(root)) is None
    (root / "CMakeLists.txt").write_text("include($ENV{IDF_PATH}/tools/cmake/project.cmake)\nproject(it)\n")
    stop = platformio.activate(new_core(root))
    assert stop is not None
    stop()


def test_a_build_never_loads_whatever_the_file_names_as_its_target(tmp_path, tools):
    core = opened(made(tmp_path, INI.replace("board = uno", "board = uno\ntargets = upload")))
    core.commands.run("platformio.build")
    assert _asked(tools)[0].endswith("--target buildprog")
    core.close()


def test_a_program_for_this_computer_only_builds_too(tmp_path, tools):
    core = opened(made(tmp_path, "[base]\nplatform = native\ntargets = upload\n\n[env:pc]\nextends = base\n"))
    core.commands.run("platformio.build")
    assert _asked(tools)[0] == "run --environment pc --jobs 4 --target checkprogsize"
    core.close()
