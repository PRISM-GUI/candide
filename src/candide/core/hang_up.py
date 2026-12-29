"""Ending a connection that another thread waits on."""

from __future__ import annotations

import contextlib
import os
import socket


def hang_up(line: socket.socket | None) -> None:
    """The thread that waits for an answer there gets an error at once."""
    if line is None:
        return
    with contextlib.suppress(OSError):  # it ended by itself
        line.shutdown(socket.SHUT_RDWR)
    if os.name == "nt":  # there only a closed one wakes who waits, and `line.close()` would itself wait for that reader
        with contextlib.suppress(OSError):
            socket.close(line.detach())
