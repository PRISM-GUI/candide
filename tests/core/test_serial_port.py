"""The serial ports the system says it has, and a monitor on one: a pseudo-terminal is the board."""

import os
import struct
import sys
import time

import pytest

fcntl = pytest.importorskip("fcntl")  # Windows has none, nor a pseudo-terminal of this kind

from candide.core import serial_port
from candide.core.serial_port import Lines, Port, SerialMonitor, is_plugged, port_of, ports, the_port

posix = pytest.mark.skipif(not serial_port._POSIX, reason="no termios there")


def _device(sys_folder, usb, tty, vendor, product, title, interface):
    """As Linux shows it: the tty leads to its interface, inside its USB device."""
    device = sys_folder / "devices/pci" / usb
    (device / "1-1:1.0" / tty).mkdir(parents=True, exist_ok=True)
    for name, text in (("idVendor", vendor), ("idProduct", product), ("product", title)):
        (device / name).write_text(text + "\n")
    inner = device / f"1-1:1.{interface}"
    (inner / tty).mkdir(parents=True, exist_ok=True)
    (inner / "bInterfaceNumber").write_text(f"{interface:02}\n")
    for folder, target in ((sys_folder / "class/tty" / tty / "device", inner / tty), (sys_folder / "bus/usb/devices" / usb, device)):
        folder.parent.mkdir(parents=True, exist_ok=True)
        if not folder.exists():
            folder.symlink_to(target)


@pytest.fixture
def sys_folder(tmp_path):
    _device(tmp_path, "1-1", "ttyUSB0", "0403", "6010", "USB Debugger", 0)
    _device(tmp_path, "1-1", "ttyUSB1", "0403", "6010", "USB Debugger", 1)
    _device(tmp_path, "1-2", "ttyACM0", "1209", "c0ca", "DirtyJTAG", 2)
    (tmp_path / "class/tty/ttyS0").mkdir()
    return tmp_path


@posix
def test_the_ports_have_the_numbers_of_their_usb_device(sys_folder):
    there = ports("linux", sys_folder / "dev", sys_folder)
    dev = f"{sys_folder}/dev"
    assert there == [
        Port(f"{dev}/ttyACM0", "1209:c0ca", "DirtyJTAG", 2), Port(f"{dev}/ttyUSB0", "0403:6010", "USB Debugger", 0),
        Port(f"{dev}/ttyUSB1", "0403:6010", "USB Debugger", 1),
    ]
    assert port_of(("0403:6010",), there).device == f"{dev}/ttyUSB1"
    assert port_of(("0403:6015",), there) is None
    assert str(there[0]) == "ttyACM0  DirtyJTAG"


@posix
def test_whether_a_board_is_plugged_in_is_known_on_linux_only(sys_folder):
    assert is_plugged(("0403:6010",), "linux", sys_folder) is True
    assert is_plugged(("0403:6015",), "linux", sys_folder) is False
    assert is_plugged(("0403:6010",), "darwin", sys_folder) is None


def test_a_mac_says_the_names_only(tmp_path):
    for name in ("cu.usbserial-1", "cu.Bluetooth", "tty.usbserial-1"):
        (tmp_path / name).write_text("")
    there = ports("darwin", tmp_path)
    assert [port.device for port in there] == [str(tmp_path / "cu.usbserial-1")]
    assert port_of(("0403:6010",), there) == there[0]


def test_the_port_of_a_board_is_the_one_open_then_its_own_then_the_only_one(monkeypatch):
    pico, ftdi = Port("/dev/ttyACM0", "2e8a:0005", "Pico"), Port("/dev/ttyUSB0", "0403:6001", "FTDI")
    monkeypatch.setattr(serial_port, "ports", lambda: [ftdi, pico])
    assert the_port("Pico", ("2e8a:0005",), "/dev/ttyUSB7") == "/dev/ttyUSB7"  # opened in the Board panel
    assert the_port("Pico", ("2e8a:0005",)) == pico.device
    monkeypatch.setattr(serial_port, "ports", lambda: [ftdi])
    assert the_port("Pico", ("2e8a:0005",)) == ftdi.device  # the only one plugged in


@pytest.mark.parametrize(
    ("there", "why"),
    [([], "No serial port is plugged in"), ([Port("/dev/a", "1:1"), Port("/dev/b", "2:2")], "open the board's in the Board panel")],
)
def test_a_board_whose_port_is_not_found_is_said_in_words(monkeypatch, there, why):
    monkeypatch.setattr(serial_port, "ports", lambda: there)
    with pytest.raises(ValueError, match=f"where is the Pico.*{why}"):
        the_port("Pico", ("2e8a:0005",))


def test_bytes_become_lines_as_they_come():
    lines = Lines()
    assert lines.feed(b"one\r\ntw") == ["one"] and lines.unfinished == "tw"
    assert lines.feed(b"o\r\n10%\r20%\r\n\xc3") == ["two", "20%"]
    assert lines.feed(b"\xa9t\xc3\xa9\n\x1b[31mred\x07\x00> ") == ["été"]
    assert lines.unfinished == "\x1b[31mred> "


def test_what_is_no_text_does_not_grow_without_end():
    lines = Lines()
    assert sum(map(len, lines.feed(b"\xff" * 50_000))) == 50_000 and lines.unfinished == ""


class _Board:
    """The other end of a serial line, at a name that can go away and come back."""

    def __init__(self, path):
        self.path = path
        self.plug()

    def plug(self):
        self.end, self._port = os.openpty()
        self.path.symlink_to(os.ttyname(self._port))

    def unplug(self):
        self.path.unlink()
        os.close(self._port)
        os.close(self.end)


def _wait_for(condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.fixture
def board(tmp_path):
    return _Board(tmp_path / "ttyUSB1")


@pytest.fixture(params=["posix", "windows"])
def monitor(request, monkeypatch):
    """Windows' reader works here too."""
    if request.param == "windows":
        pytest.importorskip("serial")
        from candide.core.serial_windows import SerialReader

        monkeypatch.setattr(serial_port, "_reader", SerialReader)
    monitor = SerialMonitor()
    yield monitor
    monitor.close()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads the speed as Linux keeps it")
@pytest.mark.parametrize("speed", [115200, 250000, 74880])
def test_a_port_opens_at_the_speed_that_is_asked(board, speed):
    port = serial_port.open_port(str(board.path), speed)
    kept = struct.unpack("4IB19s2I", fcntl.ioctl(port, 0x802C542A, bytes(44)))
    serial_port.close_port(port)
    assert kept[-2:] == (speed, speed)


@posix
def test_what_the_board_says_is_kept_and_a_line_is_sent(board, monitor):
    told = []
    monitor.observe(told.extend)
    monitor.open(str(board.path), 115200)
    _wait_for(lambda: monitor.state == "")
    os.write(board.end, b"hello\r\nlitex> ")
    _wait_for(lambda: monitor.unfinished == "litex> ")
    assert told == ["hello"] == list(monitor.lines)
    monitor.send("help")
    assert os.read(board.end, 100) == b"help\r"


@posix
def test_a_port_that_goes_away_is_opened_when_it_comes_back(board, monitor):
    monitor.open(str(board.path), 115200)
    _wait_for(lambda: monitor.state == "")
    board.unplug()
    _wait_for(lambda: "is not there: waiting for it" in monitor.state)
    with pytest.raises(OSError, match="is not there"):
        monitor.send("x")
    board.plug()
    _wait_for(lambda: monitor.state == "")
    os.write(board.end, b"back\n")
    _wait_for(lambda: list(monitor.lines) == ["back"])


@posix
def test_the_port_is_given_up_while_the_board_is_written(board, monitor):
    monitor.open(str(board.path), 115200)
    _wait_for(lambda: monitor.state == "")
    with monitor.lent():
        assert monitor.state == "the board is being written"
        os.write(board.end, b"for the other program\n")
    _wait_for(lambda: monitor.state == "")
    monitor.close()
    with monitor.lent():
        pass
    assert (monitor.state, monitor.device) == ("", "")
    with pytest.raises(OSError, match="no serial port is open"):
        monitor.send("x")


@posix
def test_a_port_that_may_not_be_opened_says_who_may(monkeypatch, board):
    def refuse(*_args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(serial_port, "open_port", refuse)
    monitor = SerialMonitor()
    monitor.open(str(board.path), 115200)
    try:
        _wait_for(lambda: "you may not open" in monitor.state)
        assert "sudo usermod -aG" in monitor.state
    finally:
        monitor.close()


def test_on_windows_the_ports_and_what_is_plugged_in_come_from_pyserial(monkeypatch):
    list_ports = pytest.importorskip("serial.tools.list_ports")
    from serial.tools.list_ports_common import ListPortInfo

    def port(device, vid=None, pid=None, description="n/a"):
        info = ListPortInfo(device)
        info.vid, info.pid, info.description = vid, pid, description
        return info

    monkeypatch.setattr(list_ports, "comports", lambda: [port("COM10", 0x0403, 0x6010, "USB Serial Port (COM10)"), port("COM1"), port("COM3", 0x2341, 0x43, "Arduino Uno (COM3)")])
    there = ports("win32")
    assert there == [Port("COM3", "2341:0043", "Arduino Uno"), Port("COM10", "0403:6010", "USB Serial Port")]
    assert is_plugged(("2341:0043",), "win32") is True and is_plugged(("1234:0001",), "win32") is None


@pytest.mark.parametrize("said, shown", [
    ("could not open port 'COM3': PermissionError(13, 'Access is denied.', None, 5)", "another program has COM3 open"),
    ("could not open port 'COM3': FileNotFoundError(2, 'The system cannot find the file specified.', None, 2)", "COM3 is not there: waiting for it"),
])  # fmt: skip
def test_why_a_port_of_windows_does_not_open(monkeypatch, said, shown):
    serial = pytest.importorskip("serial")
    from candide.core.serial_windows import SerialReader

    def refuse(*_args, **_named):
        raise serial.SerialException(said)

    monkeypatch.setattr(serial, "Serial", refuse)
    reader = SerialReader("COM3", 9600, lambda _lines: None)
    try:
        _wait_for(lambda: reader.problem.startswith(shown))
    finally:
        reader.stop()
