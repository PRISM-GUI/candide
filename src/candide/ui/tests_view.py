"""The Tests panel's tree: files, classes, tests and their parameters, each with its result."""

from __future__ import annotations

import pathlib
from collections.abc import Callable, Collection, Iterable, Mapping

from prism import icons

from candide.plugins.pytest_model import Test, Tests, counts, parts

RUN = icons.play
SUITE = "suite:"  # begins the key of a group of a build's tests
# A result's icon and tone; a group shows its worst.
_LOOKS = {
    "FAIL": (icons.error, "error"),
    "ERROR": (icons.error, "error"),
    "": (icons.circle_large, "muted"),
    "OK": (icons.pass_, "added"),
    "EXPECTEDFAIL": (icons.pass_, "added"),
    "SKIP": (icons.circle_slash, "muted"),
}
_WORST = tuple(_LOOKS)


def _first_line(text: str) -> str:
    return text.strip().partition("\n")[0]


def _seconds(value: float) -> str:
    return f"{value:.1f} s" if value >= 0.1 else ""


class TestsTree:
    """A PRISM TreeSource. A row keeps its id while results come, so what is folded stays folded."""

    __test__ = False

    def __init__(self) -> None:
        self.run: Callable[[str], None] = lambda key: None
        self.open: Callable[[Test], None] = lambda test: None
        self._tests: Tests = {}
        self._children: dict[str, list[str]] = {"": []}  # "" holds the files
        self._above: dict[str, str] = {}
        self._under: dict[str, list[Test]] = {}  # key -> the tests below it, itself too
        self._ids: dict[str, int] = {}
        self._keys: list[str] = []
        self._levels: Callable[[str], list[str]] = parts
        self._flat: Collection[str] = ()  # the keys that are shown as they are
        self._names: dict[str, list[str]] = {}  # the tests of a suite, by its key

    def show(self, tests: Tests, failed_only: bool = False, *, flat: Collection[str] = (), suites: Mapping[str, str] | None = None) -> None:
        """`flat`: those that are one row, whatever their name (Meson's), under their suite if they have one."""
        suites = suites or {}
        self._levels = lambda id: ([SUITE + suites[id], id] if id in suites else [id]) if id in flat else parts(id)
        self._flat = {*flat, *(SUITE + suite for suite in suites.values())}
        self._names = {}
        for id, suite in suites.items():
            self._names.setdefault(SUITE + suite, []).append(id)
        shown = {id: test for id, test in tests.items() if test.bad or not failed_only}
        self._tests, self._children, self._under, self._above = shown, {"": []}, {}, {}
        for test in sorted(shown.values(), key=lambda test: (test.id not in flat, test.id not in suites, self._levels(test.id)[0], test.line)):
            above = ""
            for key in self._levels(test.id):
                if key not in self._under:
                    self._under[key] = []
                    self._children[key] = []
                    self._children[above].append(key)
                    self._above[key] = above
                self._under[key].append(test)
                above = key

    def failed_groups(self) -> list[int]:
        """The rows to unfold for every failure to show."""
        return [self._id(key) for key, tests in self._under.items() if self._children[key] and any(t.bad for t in tests)]

    def key_of(self, node: int) -> str:
        return self._keys[node]

    def names_of(self, key: str) -> list[str]:
        """What to ask the build for, to run the row `key`: a suite is all its tests, shown or not."""
        return self._names.get(key, [key])

    def test_of(self, node: int) -> Test | None:
        """The row's test, or the first one of a group."""
        return next(iter(self._under.get(self._keys[node], ())), None)

    def is_file(self, node: int) -> bool:
        return self._keys[node] in self._children[""]

    def message_of(self, node: int) -> str:
        """Everything that went wrong in the row's tests, for the clipboard."""
        bad = [test for test in self._under.get(self._keys[node], ()) if test.bad]
        return "\n\n".join(f"{test.id}\n{test.message}" for test in bad)

    def _id(self, key: str) -> int:
        if key not in self._ids:
            self._ids[key] = len(self._keys)
            self._keys.append(key)
        return self._ids[key]

    # What PRISM's tree asks for

    def root_count(self) -> int:
        return len(self._children[""])

    def root_at(self, index: int) -> int:
        return self._id(self._children[""][index])

    def child_count(self, node: int) -> int:
        return len(self._children.get(self._keys[node], ()))

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._children[self._keys[node]][index])

    def has_children(self, node: int) -> bool:
        return self.child_count(node) > 0

    def parent(self, node: int) -> int | None:
        above = self._above.get(self._keys[node])
        return self._id(above) if above else None

    def label(self, node: int) -> str:
        levels = self._levels(self._keys[node])
        if self._keys[node] in self._flat:
            return levels[-1].removeprefix(SUITE)
        if len(levels) == 1:
            return levels[0] if levels[0].endswith(")") else pathlib.PurePosixPath(levels[0]).name  # "prove fifo (rtl/fifo.vhd)" is no path
        return levels[-1].removeprefix(levels[-2]).removeprefix("::")

    def note(self, node: int) -> str:
        key = self._keys[node]
        tests = self._under.get(key, ())
        if not self._children.get(key):
            (test,) = tests or (None,)
            return "" if test is None else _first_line(test.message) or _seconds(test.seconds)
        folder = str(pathlib.PurePosixPath(key).parent) if self.is_file(node) and key not in self._flat else "."
        said = [counts(tests) if any(test.bad for test in tests) else "", "" if folder == "." else folder]
        return "  ".join(filter(None, said))

    def _worst(self, node: int) -> str:
        results = {test.result for test in self._under.get(self._keys[node], ())}
        return next((result for result in _WORST if result in results), "")

    def icon(self, node: int) -> str:
        return _LOOKS[self._worst(node)][0]

    def tone(self, node: int) -> str:
        return _LOOKS[self._worst(node)][1]

    def actions(self, node: int) -> list[str]:
        return [RUN]

    def run_action(self, node: int, _index: int) -> None:
        self.run(self._keys[node])

    def activate(self, node: int) -> None:
        if not self.has_children(node) and (test := self.test_of(node)) is not None:
            self.open(test)


def summary(tests: Iterable[Test], doing: str) -> str:
    """`doing`: "Running", "Looking for tests", or "" when nothing is under way."""
    said = counts(tests)
    if doing:
        return f"{doing}\u2026 {said}".rstrip()
    return said or "Find the project's tests, or run them."
