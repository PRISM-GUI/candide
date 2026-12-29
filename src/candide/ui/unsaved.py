"""The files with edits that are not on the disk yet."""

import threading
from collections.abc import Callable, Iterator, MutableSet


class Unsaved(MutableSet[str]):
    """A set of paths; `changed(path)` is called when one joins or leaves it."""

    def __init__(self, changed: Callable[[str], None]):
        self._paths: set[str] = set()
        self._changed = changed
        self._lock = threading.Lock()  # a worker copies the paths while the window adds one

    @classmethod
    def _from_iterable(cls, paths) -> set[str]:
        return set(paths)

    def __contains__(self, path: object) -> bool:
        return path in self._paths

    def __iter__(self) -> Iterator[str]:
        return iter(self._copy())

    def _copy(self) -> set[str]:
        """The paths there are now: a set read while another thread adds one makes no list at all."""
        with self._lock:
            return set(self._paths)

    def __len__(self) -> int:
        return len(self._paths)

    def add(self, path: str) -> None:
        with self._lock:
            if path in self._paths:
                return
            self._paths.add(path)
        self._changed(path)

    def discard(self, path: str) -> None:
        with self._lock:
            if path not in self._paths:
                return
            self._paths.discard(path)
        self._changed(path)
