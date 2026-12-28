"""A project of MicroPython, run and copied to its board. A fake mpremote stands in for the board, and a stand-in for the Python of
Candide's tools environment runs `micropython_board.py` with it."""

import contextlib
import os
import sys
import time
from types import SimpleNamespace

import pytest

from candide.core import serial_port, tools
from candide.core.board import Board as ProjectsBoard
from candide.core.board_names import stubs_folder
from candide.core.setup import OwnCommand
from candide.plugins import micropython as micropython_plugin
from candide.plugins.run import RunPlugin
from conftest import write_program
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in programs are scripts")

TRANSPORT = r'''
class TransportError(Exception):
    """The board does not answer, or has no such file."""
'''

# A board that keeps what it is asked, in the file CANDIDE_TEST_BOARD names, and says what a program there would print.
TRANSPORT_SERIAL = r'''
import os

from mpremote.transport import TransportError

_KEPT = os.environ.get("CANDIDE_TEST_BOARD")


def _kept(said):
    if _KEPT:
        with open(_KEPT, "a", encoding="utf-8") as log:
            print(said, file=log)


class _Serial:
    def __init__(self, port):
        self.port, self.in_waiting = port, 0

    def write(self, data):
        _kept("serial " + repr(data))

    def read(self, _count):
        return b""

    def close(self):
        _kept("close")


class SerialTransport:
    def __init__(self, port):
        if os.environ.get("CANDIDE_TEST_REFUSE"):
            raise TransportError(os.environ["CANDIDE_TEST_REFUSE"])
        self.port, self.serial = port, _Serial(port)
        _kept("open " + port)

    def enter_raw_repl(self, soft_reset=True):
        _kept("raw " + str(soft_reset))

    def exit_raw_repl(self):
        _kept("cooked")

    def mount_local(self, folder):
        _kept("mount " + folder)

    def umount_local(self):
        _kept("unmount")

    def exec(self, code):
        _kept("exec " + code)

    def exec_raw_no_follow(self, text):
        _kept("program " + text.decode("utf-8", "replace").split()[0])

    def follow(self, _timeout, show):
        show(b"hello from the board\n")
        return b"", b""

    def fs_exists(self, path):
        return False

    def fs_mkdir(self, path):
        _kept("mkdir " + path)

    def fs_writefile(self, path, data):
        _kept("write " + path + " " + str(len(data)))

    def fs_hashfile(self, path, _kind):
        raise TransportError("no such file")
'''

_CLOSED = []


@pytest.fixture(autouse=True)
def _close_cores():
    yield
    while _CLOSED:
        _CLOSED.pop().close()  # its file watcher thread would live on


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Candide's tools environment, with a Python that runs `micropython_board.py` and a fake `mpremote` for the board."""
    package = tmp_path / "fake" / "mpremote"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "transport.py").write_text(TRANSPORT)
    (package / "transport_serial.py").write_text(TRANSPORT_SERIAL)
    folder = tools.tools_dir() / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    write_program(folder, "python", "\n".join([
        "import os, sys",
        "args = [word for word in sys.argv[1:] if word not in ('-I', '-u')]",
        f"os.environ['PYTHONPATH'] = {str(package.parent)!r}",
        "os.execv(sys.executable, [sys.executable, *args])",
    ]) + "\n")
    (folder / "mpremote").write_text("")  # installed, as tools.has says
    log = tmp_path / "asked"
    monkeypatch.setenv("CANDIDE_TEST_BOARD", str(log))
    monkeypatch.setattr(serial_port, "ports", lambda: [serial_port.Port("/dev/ttyACM0", "2e8a:0005", "Pico")])
    return SimpleNamespace(log=log)


def _project(tmp_path, name="blink"):
    root = tmp_path / name
    (root / "lib").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "tests").mkdir()
    (root / "main.py").write_text("import machine\nprint('blink')\n")
    (root / "lib/sensor.py").write_text("from machine import Pin\n")
    (root / "data/values.json").write_text("{}")
    (root / "tests/test_main.py").write_text("import machine\n")
    return root


def _opened(root, watching=False):
    core = new_core(root)
    core.programs = RunPlugin(core)
    core.add_teardown(micropython_plugin.activate(core))
    if watching:
        core.workspace.watch()
    _CLOSED.append(core)
    return core


def _capture(core):
    events = []
    core.output.observe(events.append)
    return events


def _shown(events, channel="run"):
    return [line for event in events if event.channel == channel for line in event.lines]


def _summaries(events):
    return [event.summary for event in events if event.kind == "finish"]


def _asked(board):
    return board.log.read_text().splitlines() if board.log.exists() else []


def _written_until(path, text, condition):
    """Written again and again: the watcher begins on a thread of its own."""
    for count in range(20):
        path.write_text(text + "\n" * count)
        with contextlib.suppress(AssertionError):
            _wait_for(condition, 0.5)
            return
    raise AssertionError("it never happened")


def _wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.01)


def _stubs(kind="rp2", folder=None):
    """What `pip install --target` puts there."""
    found = folder if folder is not None else stubs_folder(kind)
    (found / "stdlib").mkdir(parents=True, exist_ok=True)
    (found / "machine.pyi").write_text("")
    (found / "stdlib" / "VERSIONS").write_text("")
    return found


def test_a_file_that_imports_machine_brings_the_board(tmp_path, board):
    core = _opened(_project(tmp_path))
    shown = core.board.now
    assert (shown.title, shown.load, shown.usb) == ("MicroPython", "micropython.load", micropython_plugin.USB)


def test_run_file_starts_the_program_on_the_board_and_shows_what_it_prints(tmp_path, board):
    core = _opened(_project(tmp_path))
    events = _capture(core)
    assert core.commands.run("run.file", path="main.py") == "exited with code 0"
    asked = _asked(board)
    assert asked[0] == "open /dev/ttyACM0" and f"mount {core.workspace.root}" in asked
    assert [line for line in asked if line.startswith("program")] == ["program import"]
    assert "hello from the board" in _shown(events) and _summaries(events) == ["exited with code 0"]
    assert asked[asked.index("program import") + 1 :][:2] == ["unmount", "cooked"], "the board is at its prompt again"


def test_run_again_starts_it_on_the_board_again(tmp_path, board):
    core = _opened(_project(tmp_path))
    assert core.commands.run("run.file", path="main.py") == "exited with code 0"
    assert core.commands.run("run.again") == "exited with code 0"
    assert len([line for line in _asked(board) if line.startswith("program")]) == 2


def test_a_python_file_that_is_not_for_the_board_runs_as_it_did_before(tmp_path, board):
    root = _project(tmp_path)
    (root / "notes.py").write_text("import argparse\nprint('on this computer')\n")
    core = _opened(root)
    events = _capture(core)
    assert core.commands.run("run.file", path="notes.py") == "exited with code 0"
    assert core.commands.run("run.again") == "exited with code 0"
    assert _shown(events) == ["on this computer", "on this computer"] and _asked(board) == []


def test_the_port_of_the_board_is_lent_while_the_program_runs(tmp_path, board):
    end, line = os.openpty()
    core = _opened(_project(tmp_path))
    core.serial.open(os.ttyname(line), 115200)
    _wait_for(lambda: not core.serial.state)
    said = []
    core.serial.observe(lambda _lines: said.append(core.serial.state))
    core.commands.run("run.file", path="main.py")
    assert "the board is being written" in said, "the program has the port"
    _wait_for(lambda: not core.serial.state)  # and gives it back
    os.close(end)
    os.close(line)


def test_an_agent_may_not_start_a_program_on_the_board(tmp_path, board, as_agent):
    core = _opened(_project(tmp_path))
    with pytest.raises(ValueError, match="^main.py is for the board that is plugged in, and only the user starts programs there$"):
        as_agent(core, "run.file", path="main.py")
    assert _asked(board) == []


def test_load_copies_what_a_program_there_reads(tmp_path, board):
    core = _opened(_project(tmp_path))
    events = _capture(core)
    assert core.commands.run("micropython.load").exit_code == 0
    copied = [line.split()[1] for line in _asked(board) if line.startswith("write")]
    assert copied == ["data/values.json", "lib/sensor.py", "main.py"]
    assert _shown(events, "build") == copied


def test_an_agent_asks_each_time_it_copies_to_the_board(tmp_path, board):
    core = _opened(_project(tmp_path))
    info = next(info for info in core.commands.list() if info.name == "micropython.load")
    assert info.mutating and info.always_asks


def test_a_project_without_such_a_file_has_no_board(tmp_path, board):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "main.py").write_text("import os\nprint(os.getcwd())\n")
    core = _opened(root)
    assert core.board.now is None and "python" not in core.makers


def test_a_file_that_says_machine_later_brings_the_board(tmp_path, board):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "main.py").write_text("import os\n")
    core = _opened(root, watching=True)
    assert core.board.now is None
    _written_until(root / "main.py", "import machine\n", lambda: core.board.now is not None)
    assert core.board.now.load == "micropython.load"
    _written_until(root / "main.py", "import os\n", lambda: core.board.now is None)


def test_a_few_files_for_a_board_among_others_run_there_but_the_project_has_none(tmp_path, board):
    root = tmp_path / "library"
    (root / "examples").mkdir(parents=True)
    for name in ("a", "b", "c"):
        (root / f"{name}.py").write_text("import os\n")
    (root / "examples/pins.py").write_text("import machine\n")
    core = _opened(root)
    assert core.board.now is None and [check.needed for check in core.tool_checks[0]()] == [False]
    assert core.programs.file("examples/pins.py") == "exited with code 0" and _asked(board)


def test_a_project_that_another_builds_keeps_its_own_board(tmp_path, board):
    root = _project(tmp_path)
    (root / "platformio.ini").write_text("[env:uno]\n")
    core = _opened(root)
    assert core.board.now is None and "micropython.load" not in {info.name for info in core.commands.list()}


def test_the_board_of_another_plugin_stays(tmp_path, board):
    core = new_core(_project(tmp_path))
    core.board.show(ProjectsBoard("Arduino Uno", ("2341:0043",), build="arduino.build", load="arduino.load"))
    core.add_teardown(micropython_plugin.activate(core))
    _CLOSED.append(core)
    assert core.board.now.title == "Arduino Uno" and "python" not in core.makers


def test_without_mpremote_the_board_is_not_reached(tmp_path, board, monkeypatch):
    core = _opened(_project(tmp_path))
    monkeypatch.setattr(tools, "has", lambda _name: False)
    with pytest.raises(ValueError, match="MicroPython boards are reached with mpremote: File > Set Up Tools installs it"):
        core.commands.run("run.file", path="main.py")
    with pytest.raises(ValueError, match="MicroPython boards are reached with mpremote"):
        core.commands.run("micropython.load")


def test_what_installs_mpremote_is_offered_once_the_project_is_for_a_board(tmp_path, board):
    core = _opened(_project(tmp_path))
    (check,) = [check for each in core.tool_checks for check in each()]
    assert (check.title, check.needed, check.fix) == ("mpremote", True, OwnCommand("micropython.install"))
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "main.py").write_text("print(1)\n")
    assert [check for each in _opened(plain).tool_checks for check in each()] == []


def test_a_project_whose_files_all_stay_on_this_computer_says_so(tmp_path, board):
    root = tmp_path / "stays"
    (root / "tests").mkdir(parents=True)
    (root / "manifest.py").write_text("import machine\n")
    core = _opened(root)
    assert core.board.now is not None
    with pytest.raises(ValueError, match="No file of this project goes on a board"):
        core.commands.run("micropython.load")
    assert _asked(board) == []


def test_the_tests_and_examples_of_a_library_do_not_make_it_a_board_s(tmp_path, board):
    root = tmp_path / "library"
    (root / "examples").mkdir(parents=True)
    (root / "examples/main.py").write_text("import machine\n")
    (root / "tool.py").write_text("import os\n")
    assert _opened(root).board.now is None


def test_a_board_comes_with_the_module_its_first_file_imports(tmp_path, board):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "main.py").write_text("import helper\n")
    core = _opened(root, watching=True)
    assert core.board.now is None
    _written_until(root / "helper.py", "import machine\n", lambda: core.board.now is not None)


def test_a_link_that_leads_out_of_the_project_is_not_sent(tmp_path, board):
    root = _project(tmp_path)
    (tmp_path / "secret.py").write_text("print('mine')\n")
    (root / "link.py").symlink_to(tmp_path / "secret.py")
    _opened(root).commands.run("run.file", path="link.py")
    assert _asked(board) == []


def test_what_another_plugin_makes_of_python_stays(tmp_path, board):
    root = tmp_path / "plain"
    root.mkdir()
    core = _opened(root)
    core.makers["python"] = made = lambda path: "made"
    _CLOSED.remove(core)
    core.close()
    assert core.makers["python"] is made


def test_what_is_too_many_files_is_said_before_anything_is_written(tmp_path, board):
    root = tmp_path / "many"
    root.mkdir()
    (root / "main.py").write_text("import machine\n")
    for number in range(500):
        (root / f"data{number}.json").write_text("{}")
    core = _opened(root)
    with pytest.raises(ValueError, match="501 files is more than a board takes at once"):
        core.commands.run("micropython.load")
    assert _asked(board) == []


def test_a_board_that_cannot_be_opened_says_how_to_allow_the_port(tmp_path, board, monkeypatch):
    monkeypatch.setenv("CANDIDE_TEST_REFUSE", "failed to access /dev/ttyACM0")
    core = _opened(_project(tmp_path))
    events = _capture(core)
    assert core.commands.run("micropython.load").exit_code == 1
    said = _shown(events, "build")
    assert "failed to access /dev/ttyACM0" in said and any("usermod" in line for line in said)


# The names of the board's modules, which the editor reads with the language server

def test_the_names_of_the_board_are_said_once_their_stubs_are_there(tmp_path, board):
    plain = _opened(_project(tmp_path))
    assert plain.board_names.there and plain.board_names.stubs is None
    assert plain.micropython.wants_names, "nothing to read the board's modules with"
    folder = _stubs("rp2")
    root = tmp_path / "with-stubs"
    (root / "lib").mkdir(parents=True)
    (root / "main.py").write_text("import machine\nprint('blink')\n")
    core = _opened(root)
    assert core.board_names.stubs == folder and core.board_names.there
    assert not core.micropython.wants_names


@pytest.mark.parametrize("own", ["typings", "pyrightconfig.json", "pyproject.toml"])
def test_a_project_that_brings_its_own_names_says_nothing_of_stubs(tmp_path, board, own):
    root = _project(tmp_path)
    _stubs("rp2")
    if own == "typings":
        (root / "typings").mkdir()
    elif own == "pyrightconfig.json":
        (root / "pyrightconfig.json").write_text('{"typeshedPath": "typings"}')
    else:
        (root / "pyproject.toml").write_text("[tool.basedpyright]\nstubPath = 'typings'\n")

    core = _opened(root)

    assert core.board_names.there and core.board_names.stubs is None
    assert not core.micropython.wants_names


def test_a_section_of_pyright_that_names_no_stubs_is_no_reason_to_say_nothing(tmp_path, board):
    root = _project(tmp_path)
    (root / "pyproject.toml").write_text("[tool.pyright]\nreportAny = true\n")
    folder = _stubs("rp2")

    assert _opened(root).board_names.stubs == folder


def test_the_stubs_are_of_the_kind_of_board_the_files_import(tmp_path, board):
    root = _project(tmp_path)
    (root / "main.py").write_text("import esp32\nprint('blink')\n")
    folder = _stubs("esp32")

    assert _opened(root).board_names.stubs == folder


def test_without_a_module_that_tells_the_port_says_the_kind_of_board(tmp_path, board, monkeypatch):
    folder = _stubs("esp32")
    monkeypatch.setattr(serial_port, "ports", lambda: [serial_port.Port("/dev/ttyACM0", "303a:1001", "ESP32")])

    assert _opened(_project(tmp_path)).board_names.stubs == folder


def test_install_names_gets_the_stubs_of_the_kind_and_says_them(tmp_path, board, monkeypatch):
    core = _opened(_project(tmp_path))
    asked = []

    def install(folder, requirement):
        asked.append((folder, requirement))
        _stubs(folder=folder)

    monkeypatch.setattr(tools, "install_into", install)

    assert core.commands.run("micropython.install_names") == "The editor knows the names of the board now"
    assert asked == [(stubs_folder("rp2"), "micropython-rp2-stubs")]
    assert core.board_names.stubs == stubs_folder("rp2") and not core.micropython.wants_names


def test_install_names_changes_the_files_of_candide_s_own(tmp_path, board):
    core = _opened(_project(tmp_path))

    info = next(info for info in core.commands.list() if info.name == "micropython.install_names")

    assert info.mutating


def test_install_names_of_a_project_for_no_board_is_refused(tmp_path, board):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "main.py").write_text("import os\nprint(os.getcwd())\n")
    core = _opened(root)

    with pytest.raises(ValueError, match="This project is for no board: there are no names to get"):
        core.commands.run("micropython.install_names")


def test_the_editor_reads_the_board_s_names_in_the_files_the_program_copies(tmp_path, board):
    root = _project(tmp_path)
    (root / "hello.py").write_text("print('hi')\n")
    (root / "upload.py").write_text("import serial.tools\n")
    names = _opened(root).board_names

    assert names.is_for_board("main.py") and names.is_for_board("hello.py")
    assert not names.is_for_board("upload.py")


def test_the_names_are_given_back_once_the_plugin_is_stopped(tmp_path, board):
    core = new_core(_project(tmp_path))
    stop = micropython_plugin.activate(core)
    assert core.micropython is not None and core.board_names.there
    stop()
    assert core.micropython is None and not core.board_names.there


def test_a_project_that_another_plugin_builds_for_has_no_micropython_plugin(tmp_path):
    root = tmp_path / "sketch"
    root.mkdir()
    (root / "sketch.ino").write_text("void setup() {}\n")
    (root / "main.py").write_text("import machine\n")
    core = new_core(root)

    stop = micropython_plugin.activate(core)

    assert core.micropython is None
    stop()


def test_a_plugin_that_did_not_activate_keeps_the_names_of_another_plugins_board(tmp_path):
    root = tmp_path / "sketch"
    root.mkdir()
    (root / "sketch.ino").write_text("void setup() {}\n")
    core = new_core(root)
    core.board_names.say(lambda path: True, None, [root], has_its_own=True)

    stop = micropython_plugin.activate(core)
    stop()

    assert core.board_names.there


def test_the_folders_of_the_project_that_the_board_searches_are_said(tmp_path, board):
    root = _project(tmp_path)
    (root / "lib").mkdir(exist_ok=True)
    (root / "lib" / "sensor.py").write_text("LEVEL = 1\n")

    assert _opened(root).board_names.folders == (root / "lib",)


def test_the_projects_own_settings_are_followed_when_they_change(tmp_path, board):
    root = _project(tmp_path)
    core = _opened(root)
    assert core.micropython.wants_names

    (root / "pyrightconfig.json").write_text('{"stubPath": "mine"}')
    core.micropython._files_changed({"pyrightconfig.json"})

    assert not core.micropython.wants_names and core.board_names.are_known
