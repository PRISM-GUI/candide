"""The exception breakpoint filters of the debug adapter ("raised", "uncaught"…) and which of them
the user wants. The adapter offers them; the user's choices are kept per project, by filter id, and
apply to whichever of them an adapter offers. Observers hear every change; any thread."""

import json
import logging
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.files import read_json, write_atomic

_LOGGER = logging.getLogger(__name__)

_MAX_FILE_BYTES = 100_000
_MAX_CHOICES = 100
_MAX_ID = 200


@dataclass(frozen=True)
class ExceptionFilter:
    id: str
    label: str
    default: bool = False


class ExceptionFilters:
    def __init__(self) -> None:
        self._offered: list[ExceptionFilter] = []
        self._chosen: dict[str, bool] = {}
        self._observers: list[Callable[[], None]] = []
        self._lock = threading.Lock()

    def offered(self) -> list[ExceptionFilter]:
        with self._lock:
            return list(self._offered)

    def is_on(self, filter_id: str) -> bool:
        with self._lock:
            return self._is_on(filter_id)

    def enabled(self) -> list[str]:
        """The ids of the offered filters that are on, in the adapter's order."""
        with self._lock:
            return [each.id for each in self._offered if self._is_on(each.id)]

    def offer(self, filters: list[ExceptionFilter]) -> None:
        """What the adapter offers now; none when no session says anything."""
        with self._lock:
            self._offered = list(filters)
        self._notify()

    def toggle(self, filter_id: str) -> bool | None:
        """Flips an offered filter; its state now, None when the adapter does not offer it."""
        with self._lock:
            if filter_id not in {each.id for each in self._offered}:
                return None
            now = not self._is_on(filter_id)
            self._chosen[filter_id] = now
        self._notify()
        return now

    def to_data(self) -> dict[str, bool]:
        """What is worth saving: the user's choices."""
        with self._lock:
            return dict(self._chosen)

    def restore(self, data: dict[str, bool]) -> None:
        with self._lock:
            self._chosen = dict(data)
        self._notify()

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _is_on(self, filter_id: str) -> bool:
        default = next((each.default for each in self._offered if each.id == filter_id), False)
        return self._chosen.get(filter_id, default)

    def _notify(self) -> None:
        for callback in list(self._observers):
            try:
                callback()
            except Exception:
                _LOGGER.exception("exception filter observer failed")


def read_saved(file: pathlib.Path) -> dict[str, bool]:
    """The saved choices: the first hundred whose id is short text and whose value is a boolean;
    nothing when the file is missing, broken, nested too deep, over 100 KB or not an object."""
    data = read_json(file, _MAX_FILE_BYTES, allow_symlink=False)
    if not isinstance(data, dict):
        return {}
    first = list(data.items())[:_MAX_CHOICES]
    return {key: value for key, value in first if len(key) <= _MAX_ID and type(value) is bool}


def write_saved(file: pathlib.Path, data: dict[str, bool]) -> None:
    if file.is_symlink():
        raise OSError(f"{file} is a symlink: not writing through it")
    write_atomic(file, json.dumps(data, indent=1) + "\n")
