"""The files with edits that are not on the disk yet."""

from collections.abc import Callable, Iterator, MutableSet


class Unsaved(MutableSet[str]):
    """A set of paths; `changed(path)` is called when one joins or leaves it."""

    def __init__(self, changed: Callable[[str], None]):
        self._paths: set[str] = set()
        self._changed = changed

    @classmethod
    def _from_iterable(cls, paths) -> set[str]:
        return set(paths)

    def __contains__(self, path: object) -> bool:
        return path in self._paths

    def __iter__(self) -> Iterator[str]:
        return iter(self._paths)

    def __len__(self) -> int:
        return len(self._paths)

    def add(self, path: str) -> None:
        if path not in self._paths:
            self._paths.add(path)
            self._changed(path)

    def discard(self, path: str) -> None:
        if path in self._paths:
            self._paths.discard(path)
            self._changed(path)
