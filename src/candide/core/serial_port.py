"""The serial ports of this computer, and a monitor on one of them: what a board writes there, line by line. With the standard library
alone on Linux and macOS; Windows is in `serial_windows`."""

from __future__ import annotations

import codecs
import contextlib
import os
import pathlib
import platform
import re
import select
import struct
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass

try:
    import fcntl
    import grp
    import termios
except ImportError:  # Windows
    termios = None

_POSIX = termios is not None
SPEEDS = (9600, 19200, 38400, 57600, 115200, 230400, 250000, 460800, 921600)
FASTEST = 10_000_000
_ANY_SPEED = 0x542B  # Linux's TCSETS2, for a speed that has no name, as the 74880 of an ESP8266; with the size of what it is given, below
_NAMED_SPEEDS, _SPEED_AS_SAID = 0o010017, 0o010000  # CBAUD | CBAUDEX, and BOTHER
_SPEED_OF_A_MAC = 0x80045402  # IOSSIOSPEED, as pyserial has it
# What follows a line that is sent, by its name in the settings: how it is shown, and the bytes. A terminal sends a carriage return.
ENDINGS = {"return": ("CR", b"\r"), "newline": ("LF", b"\n"), "both": ("CR LF", b"\r\n"), "none": ("No ending", b"")}
KEPT_LINES = 5000
_SYS, _DEVICES = pathlib.Path("/sys"), pathlib.Path("/dev")
_AGAIN = 0.5  # seconds between two tries to open a port
_BLOCK = 4096
_LONGEST = 10_000  # characters without the end of a line: what is no text has none
_NOT_TEXT = re.compile(r"[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f]")  # but tab, and escape, which colours start with


@dataclass(frozen=True)
class Port:
    device: str
    usb: str = ""  # vendor:product
    product: str = ""
    interface: int = 0  # among those of its USB device

    def __str__(self) -> str:
        return f"{pathlib.PurePath(self.device).name}  {self.product}".strip()


def ports(system: str = sys.platform, devices: pathlib.Path = _DEVICES, sys_folder: pathlib.Path = _SYS) -> list[Port]:
    """Those on USB. macOS says no more than their names."""
    if system == "win32":
        from candide.core import serial_windows

        return serial_windows.ports()
    if system == "darwin":
        return [Port(str(path)) for path in sorted(devices.glob("cu.usb*"))]
    if not system.startswith("linux"):
        return []
    names = sorted(path.name for kind in ("ttyUSB*", "ttyACM*") for path in (sys_folder / "class/tty").glob(kind))
    return [_port(devices / name, (sys_folder / "class/tty" / name / "device").resolve()) for name in names]


def _port(device: pathlib.Path, there: pathlib.Path) -> Port:
    above = [there, *there.parents]
    usb = next((folder for folder in above if (folder / "idVendor").is_file()), None)
    if usb is None:
        return Port(str(device))
    interface = next((word for folder in above if (word := _word(folder / "bInterfaceNumber"))), "0")
    return Port(str(device), _usb_of(usb), _NOT_TEXT.sub("", _word(usb / "product")), int(interface, 16))


def is_plugged(usb: tuple[str, ...], system: str = sys.platform, sys_folder: pathlib.Path = _SYS) -> bool | None:
    """None where the system does not say without a program: Windows shows only the boards that have a serial port."""
    if system == "win32":
        return True if any(port.usb in usb for port in ports(system)) else None
    if not system.startswith("linux") or not usb:
        return None
    return any(_usb_of(folder) in usb for folder in (sys_folder / "bus/usb/devices").glob("*") if (folder / "idVendor").is_file())


def port_of(usb: tuple[str, ...], there: list[Port]) -> Port | None:
    """The board's. A chip that has several gives the first to the programmer and the last to the serial line; one that is alone may be
    any board's."""
    own = [port for port in there if port.usb in usb]
    return max(own, key=lambda port: port.interface, default=there[0] if len(there) == 1 and not there[0].usb else None)


def the_port(title: str, usb: tuple[str, ...], open_one: str = "") -> str:
    """The port of the board a plugin loads: `open_one`, the one open in the Board panel; else the board's own; else the only one
    plugged in. ValueError, in words, when there is none."""
    if open_one:
        return open_one
    there = ports()
    found = port_of(usb, there) or (there[0] if len(there) == 1 else None)
    if found is None:
        why = "no serial port is plugged in" if not there else "several serial ports are plugged in: open the board's in the Board panel"
        raise ValueError(f"where is the {title}? {why[0].upper()}{why[1:]}")
    return found.device


def _usb_of(folder: pathlib.Path) -> str:
    return f"{_word(folder / 'idVendor')}:{_word(folder / 'idProduct')}"


def _word(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


class Lines:
    """Bytes as they come, to whole lines; `unfinished` is what came of the next one, such as a prompt."""

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._rest = ""

    @property
    def unfinished(self) -> str:
        return _line(self._rest)

    def feed(self, data: bytes) -> list[str]:
        *whole, self._rest = (self._rest + self._decoder.decode(data)).split("\n")
        if len(self._rest) > _LONGEST:
            whole, self._rest = [*whole, self._rest], ""
        return [_line(line) for line in whole]


def _line(raw: str) -> str:
    """A carriage return alone writes the line again from its start."""
    return _NOT_TEXT.sub("", raw.rstrip("\r").rpartition("\r")[2])


def as_it_came(lines: list[str]) -> list[str]:
    return lines


class SerialMonitor:
    """`core.serial`: one port, read by a thread of its own while it is wanted, and opened again when the board comes back. Its
    observers are called on that thread, or on the one that opens and closes it."""

    def __init__(self) -> None:
        self._observers: list[Callable[[list[str]], None]] = []
        self._changing = threading.RLock()
        self._reader: Reader | None = None
        self._lent = 0
        self.device, self.speed = "", 0  # of the port that is wanted, "" for none
        self.lines: deque[str] = deque(maxlen=KEPT_LINES)
        self.explained: Callable[[list[str]], list[str]] = as_it_came  # the project's plugin adds what some of them mean

    @property
    def state(self) -> str:
        """"" when the port is open, or closed because none is wanted; else why nothing comes."""
        if self.device and self._lent:
            return "the board is being written"
        reader = self._reader
        return "" if reader is None else reader.problem

    @property
    def unfinished(self) -> str:
        reader = self._reader
        return "" if reader is None else reader.text.unfinished

    def observe(self, told: Callable[[list[str]], None]) -> Callable[[], None]:
        """With the new lines; none when only the state or the unfinished line changed."""
        self._observers.append(told)
        return lambda: self._observers.remove(told) if told in self._observers else None

    def open(self, device: str, speed: int) -> None:
        with self._changing:
            self._stop()
            self.device, self.speed = device, speed
            self._start()
        self._tell([])

    def close(self) -> None:
        with self._changing:
            self._stop()
            self.device = ""
        self._tell([])

    def clear(self) -> None:
        self.lines.clear()

    def send(self, line: str, ending: str = "return") -> None:
        """`ending`: one of ENDINGS. OSError when it cannot be written."""
        reader = self._reader
        if reader is None:
            raise OSError("no serial port is open")
        reader.write(line.encode() + ENDINGS[ending][1])

    @contextlib.contextmanager
    def lent(self) -> Iterator[None]:
        """While a program writes to the board, by the same port maybe."""
        with self._changing:
            self._lent += 1
            self._stop()
        self._tell([])
        try:
            yield
        finally:
            with self._changing:
                self._lent -= 1
                self._start()
            self._tell([])

    def _start(self) -> None:
        if self.device and not self._lent and self._reader is None:
            self._reader = _reader(self.device, self.speed, self._came)

    def _stop(self) -> None:
        if self._reader is not None:
            self._reader.stop()
            self._reader = None

    def _came(self, lines: list[str]) -> None:
        lines = self.explained(lines)
        self.lines.extend(lines)
        self._tell(lines)

    def _tell(self, lines: list[str]) -> None:
        for told in list(self._observers):
            told(lines)


def _reader(device: str, speed: int, came: Callable[[list[str]], None]) -> Reader:
    if _POSIX:
        return PosixReader(device, speed, came)
    from candide.core.serial_windows import SerialReader

    return SerialReader(device, speed, came)


class Reader:
    """Opens a port, reads it until it is told to stop, and opens it again when it went away. How is said by the class of the system."""

    def __init__(self, device: str, speed: int, came: Callable[[list[str]], None]):
        self._device, self._speed, self._came = device, speed, came
        self.text = Lines()
        self.problem = "opening"
        self._stopped = threading.Event()
        self._port = None
        self._using = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="candide-serial", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._thread.join()

    def _open(self):
        """The port, or OSError."""
        raise NotImplementedError

    def _bytes(self, port) -> bytes | None:
        """What came, after a wait; None once the port is gone. `stop` ends the wait, or it is short."""
        raise NotImplementedError

    def _write(self, port, data: bytes) -> None:
        raise NotImplementedError

    def _close(self, port) -> None:
        raise NotImplementedError

    def _why(self, error: OSError) -> str:
        raise NotImplementedError

    def write(self, data: bytes) -> None:
        with self._using:
            if self._port is None:
                raise OSError(self.problem or "the port is closed")
            self._write(self._port, data)

    def _run(self) -> None:
        while not self._stopped.is_set():
            try:
                port = self._open()
            except OSError as error:
                self._say(self._why(error))
                self._stopped.wait(_AGAIN)
                continue
            self._use(port)
            self._say("")
            try:
                self._read(port)
            except OSError:
                pass  # the board went away
            finally:
                self._use(None)
                self._close(port)

    def _use(self, port) -> None:
        with self._using:
            self._port = port

    def _read(self, port) -> None:
        while not self._stopped.is_set() and (data := self._bytes(port)) is not None:
            if data:
                self._came(self.text.feed(data))

    def _say(self, problem: str) -> None:
        if problem != self.problem:
            self.problem = problem
            if not self._stopped.is_set():
                self._came([])


class PosixReader(Reader):
    def __init__(self, device: str, speed: int, came: Callable[[list[str]], None]):
        self._wake, self._waker = os.pipe()
        super().__init__(device, speed, came)

    def stop(self) -> None:
        self._stopped.set()
        os.write(self._waker, b"x")
        super().stop()
        os.close(self._wake)
        os.close(self._waker)

    def _open(self) -> int:
        return open_port(self._device, self._speed)

    def _bytes(self, port: int) -> bytes | None:
        ready, _, _ = select.select([port, self._wake], [], [])
        if port not in ready:
            return b""
        return os.read(port, _BLOCK) or None

    def _write(self, port: int, data: bytes) -> None:
        os.write(port, data)

    def _close(self, port: int) -> None:
        close_port(port)

    def _why(self, error: OSError) -> str:
        return _reason(self._device, error)


def open_port(device: str, speed: int) -> int:
    """Raw, 8 bits, and for one program at a time. Closing it does not start the board again (HUPCL)."""
    port = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        code = getattr(termios, f"B{speed}", None)
        *_modes, control = termios.tcgetattr(port)
        flags = termios.CS8 | termios.CREAD | termios.CLOCAL
        control[termios.VMIN], control[termios.VTIME] = 1, 0
        named = termios.B38400 if code is None else code
        termios.tcsetattr(port, termios.TCSANOW, [0, 0, flags, 0, named, named, control])
        if code is None:
            _set_speed(port, speed)
        with contextlib.suppress(OSError):  # a terminal made for a test may refuse
            fcntl.ioctl(port, termios.TIOCEXCL)
    except termios.error as error:
        os.close(port)
        raise OSError(*error.args) from error
    except OSError:
        os.close(port)
        raise
    return port


def _set_speed(port: int, speed: int) -> None:
    """One that termios has no name for. simplify: on the processors whose Linux has the usual numbers, not on MIPS or PowerPC."""
    if sys.platform == "darwin":
        fcntl.ioctl(port, _SPEED_OF_A_MAC, struct.pack("I", speed))
        return
    if not sys.platform.startswith("linux") or platform.machine().startswith(("mips", "ppc", "sparc", "alpha", "parisc")):
        raise OSError(f"this system does not know the speed {speed}")
    shape = "4IB19s2I"
    size = struct.calcsize(shape) << 16
    *modes, _in, _out = struct.unpack(shape, fcntl.ioctl(port, 0x80000000 | size | 0x542A, bytes(struct.calcsize(shape))))
    modes[2] = modes[2] & ~_NAMED_SPEEDS | _SPEED_AS_SAID
    fcntl.ioctl(port, 0x40000000 | size | _ANY_SPEED, struct.pack(shape, *modes, speed, speed))


def close_port(port: int) -> None:
    with contextlib.suppress(OSError):  # the board is gone
        fcntl.ioctl(port, termios.TIOCNXCL)  # else it stays closed to others while any program has it open
    os.close(port)


def _reason(device: str, error: OSError) -> str:
    if isinstance(error, PermissionError):
        return f"you may not open {device}{_whose(device)}"
    if isinstance(error, FileNotFoundError):
        return f"{device} is not there: waiting for it"
    return f"{device}: {error.strerror or error}"


def _whose(device: str) -> str:
    try:
        group = grp.getgrgid(os.stat(device).st_gid).gr_name
    except (OSError, KeyError):
        return ""
    return f": the group {group} may (sudo usermod -aG {group} $USER, then log in again)"
