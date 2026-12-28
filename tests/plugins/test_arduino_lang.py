"""What the Arduino language server is started with, and the files it is given. Its own answers were looked at by hand."""

import sys

import pytest

from candide.core import server_choice
from candide.core.trust import Trust
from candide.plugins import arduino_lang, lsp_language
from conftest import write_program
from plugins.test_fpga import new_core

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the programs are scripts")


class Server:
    """In the place of a session: notes what it is given."""

    started = []

    def __init__(self, command, root, *_args, **_named):
        self.command, self.open_files, self.stopped = command, [], False
        self.indexing = self.settling = False
        Server.started.append(self)

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def open(self, path, _language, _text, _version):
        self.open_files.append(path)

    def close(self, path):
        self.open_files.remove(path)

    def files_changed(self, _kinds):
        pass

    def saved(self, _path):
        pass


@pytest.fixture
def programs(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    for name in ("arduino-language-server", "arduino-cli", "clangd"):
        write_program(bin, name, "")
    monkeypatch.setenv("PATH", str(bin))
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ARDUINO_CONFIG_FILE", "ARDUINO_DIRECTORIES_USER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ARDUINO_DIRECTORIES_DATA", str(tmp_path / "arduino"))
    for chips in ("arduino/hardware/avr/1.8.6", "arduino/hardware/samd/1.8.14"):
        (tmp_path / "arduino" / "packages" / chips).mkdir(parents=True)
    monkeypatch.setattr(server_choice.sys, "executable", str(tmp_path / "nowhere" / "python"))
    monkeypatch.setattr("candide.lsp.session.LspSession", Server)
    Server.started = []
    return bin


@pytest.fixture
def sketch(tmp_path):
    root = tmp_path / "blink"
    root.mkdir()
    (root / "blink.ino").write_text("void setup() {}\n")
    (root / "more.ino").write_text("int more;\n")
    (root / "sketch.yaml").write_text("default_fqbn: arduino:avr:uno\n")
    Trust().trust(root)
    return root


@pytest.fixture
def opened(sketch):
    cores = []

    def make():
        core = new_core(sketch)
        core.said = []
        core.set_status = core.said.append
        core.add_teardown(arduino_lang.activate(core))
        cores.append(core)
        return core

    yield make
    for core in cores:
        core.close()


def _options(server):
    return dict(zip(server.command[1::2], server.command[2::2]))


def _changed(core, *paths):
    for told in list(core.workspace._observers):
        told(set(paths))


def test_it_starts_for_the_board_of_the_sketch_with_all_its_files(opened, programs, tmp_path):
    core = opened()
    core.documents.open("blink.ino")
    [server] = Server.started
    options = _options(server)
    assert server.command[0] == str(programs / "arduino-language-server") and options["-fqbn"] == "arduino:avr:uno"
    assert (options["-cli"], options["-clangd"]) == (str(programs / "arduino-cli"), str(programs / "clangd"))
    assert options["-cli-config"] == str(tmp_path / "data" / "arduino-cli.yaml") and (tmp_path / "data" / "arduino-cli.yaml").read_text() == ""
    assert sorted(server.open_files) == ["blink.ino", "more.ino"]
    core.documents.close("more.ino")
    assert sorted(server.open_files) == ["blink.ino", "more.ino"]


def test_the_users_own_configuration_is_used(opened, programs, tmp_path, monkeypatch):
    own = tmp_path / "mine.yaml"
    own.write_text("board_manager: {}\n")
    monkeypatch.setenv("ARDUINO_CONFIG_FILE", str(own))
    opened().documents.open("blink.ino")
    assert _options(Server.started[0])["-cli-config"] == str(own)


def test_another_board_starts_it_again(opened, programs, sketch):
    core = opened()
    core.documents.open("blink.ino")
    (sketch / "sketch.yaml").write_text("default_fqbn: arduino:avr:uno\ndefault_port: /dev/x\n")
    _changed(core, "sketch.yaml")
    assert len(Server.started) == 1
    (sketch / "sketch.yaml").write_text("default_fqbn: arduino:avr:nano\n")
    _changed(core, "sketch.yaml")
    first, second = Server.started
    assert first.stopped and _options(second)["-fqbn"] == "arduino:avr:nano" and sorted(second.open_files) == ["blink.ino", "more.ino"]


@pytest.mark.parametrize("lacks, said", [
    ("sketch.yaml", "Board\u2026"), ("arduino-cli", "Set Up Tools"), ("clangd", "needs clangd"), ("name", "the folder of the sketch"), ("trust", "trust"),
    ("arduino-language-server", "not found"),
])  # fmt: skip
def test_what_it_lacks_is_said_once(opened, programs, sketch, monkeypatch, lacks, said):
    for folder in (sketch, programs):
        (folder / lacks).unlink(missing_ok=True)
    if lacks == "name":
        (sketch / "blink.ino").rename(sketch / "other.ino")
        (sketch / "more.ino").unlink()
    if lacks == "trust":
        monkeypatch.setattr(Trust, "trusts", lambda *_args: False)
    core = opened()
    core.documents.open("other.ino" if lacks == "name" else "blink.ino")
    assert not Server.started and len(core.said) == 1 and said in core.said[0]


def test_a_cpp_language_without_clangd_is_said_once(opened, programs, monkeypatch):
    core = opened()
    get = core.languages.get
    monkeypatch.setattr(core.languages, "get", lambda name: None if name == "cpp" else get(name))
    core.documents.open("blink.ino")
    assert not Server.started and "needs clangd" in core.said[-1]


def test_a_board_whose_compiler_is_not_there_is_said_with_what_installs_it(opened, sketch, programs, tmp_path):
    (sketch / "sketch.yaml").write_text("default_fqbn: esp32:esp32:esp32c3\n")
    core = opened()
    core.documents.open("blink.ino")
    assert not Server.started
    assert "arduino-cli core install esp32:esp32" in core.said[-1]
    _changed(core, "notes.txt")
    (tmp_path / "arduino" / "packages" / "esp32/hardware/esp32/3.3.0").mkdir(parents=True)  # typed in a terminal
    _changed(core, "notes.txt")
    assert not Server.started
    _changed(core, "blink.ino")  # saved
    assert [_options(server)["-fqbn"] for server in Server.started] == ["esp32:esp32:esp32c3"]
