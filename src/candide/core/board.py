"""The board a project is made for, whatever its kind: the plugin that builds for it says it in `core.board`, and the Build menu
and the Board panel show it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Board:
    title: str
    usb: tuple[str, ...] = ()  # vendor:product, as "0403:6010": what its own USB socket may show as
    # The commands of its plugin; "" for what it does not have. `load` is the everyday one. `flash` takes the place of what the
    # board starts with, when that is another thing: the window asks before it.
    build: str = ""
    load: str = ""
    flash: str = ""
    debug: str = ""  # the command that debugs its program there
    note: str = ""  # of the last build: how full the chip is
    speed: int = 115200  # of its serial port


class ProjectBoard:
    """Any thread; `now` is None in a project without a board. Its observers are called on the thread that changes it."""

    def __init__(self) -> None:
        self._now: Board | None = None
        self._observers: list[Callable[[], None]] = []

    @property
    def now(self) -> Board | None:
        return self._now

    def show(self, board: Board | None) -> None:
        if board == self._now:
            return
        self._now = board
        for observer in list(self._observers):
            observer()

    def observe(self, changed: Callable[[], None]) -> Callable[[], None]:
        self._observers.append(changed)
        return lambda: self._observers.remove(changed) if changed in self._observers else None
