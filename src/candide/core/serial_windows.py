"""The serial ports of Windows, by pyserial: what `serial_port` does elsewhere with the standard library."""

from __future__ import annotations

import contextlib
import errno

from candide.core.serial_port import Port, Reader

_MOST_SECONDS = 0.2  # before a read looks whether it is to stop


def ports() -> list[Port]:
    """Those on USB."""
    from serial.tools import list_ports

    return [Port(port.device, f"{port.vid:04x}:{port.pid:04x}", _title(port)) for port in sorted(list_ports.comports()) if port.vid is not None]


def _title(port) -> str:
    """Windows ends its own with the port: "Arduino Uno (COM3)"."""
    return (port.product or port.description or "").replace(f"({port.device})", "").strip()


class SerialReader(Reader):
    def _open(self):
        import serial

        return serial.Serial(self._device, self._speed, timeout=_MOST_SECONDS, write_timeout=2)

    def _bytes(self, port) -> bytes | None:
        return port.read(port.in_waiting or 1)

    def _write(self, port, data: bytes) -> None:
        port.write(data)

    def _close(self, port) -> None:
        with contextlib.suppress(OSError):  # the board is gone
            port.close()

    def _why(self, error: OSError) -> str:
        """On Windows pyserial keeps the system's error as text alone."""
        if error.errno == errno.ENOENT or "FileNotFoundError" in str(error):
            return f"{self._device} is not there: waiting for it"
        if error.errno in (errno.EACCES, errno.EBUSY) or "PermissionError" in str(error):
            return f"another program has {self._device} open, such as the Arduino IDE: waiting for it"
        return str(error)
