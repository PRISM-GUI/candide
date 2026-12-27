"""The modules and the names that Python itself had, and has no more: a program that uses one runs in an older Python."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import NamedTuple

# Without those that only some systems had: their absence says nothing of the version.
_GONE = {
    (3, 12): frozenset(("asynchat", "asyncore", "distutils", "imp", "smtpd")),
    (3, 13): frozenset("""aifc audioop cgi cgitb chunk imghdr lib2to3 mailcap nntplib pipes sndhdr sunau telnetlib uu xdrlib""".split()),
}
_GONE_NAMES = {  # those that old packages use while they are built
    (3, 10): frozenset(f"collections.{name}" for name in "Callable Iterable Iterator Mapping MutableMapping MutableSequence MutableSet Sequence Set".split()),
    (3, 11): frozenset(("inspect.formatargspec", "inspect.getargspec")),
    (3, 12): frozenset(("configparser.SafeConfigParser", "pkgutil.ImpImporter", "ssl.wrap_socket")),
    (3, 14): frozenset(("ast.NameConstant", "ast.Num", "ast.Str")),
}
_NO_NAME = re.compile(r"module '(\w+)' has no attribute '(\w+)'")


class Gone(NamedTuple):
    name: str
    since: str
    last: str  # Python that has it

    def is_in(self, version: str) -> bool:
        """Whether the Python of `version`, as "3.11.18", still has it."""
        return tuple(map(int, re.findall(r"\d+", version)[:2])) <= tuple(map(int, self.last.split(".")))


def gone_module(modules: Iterable[str]) -> Gone | None:
    """The first of `modules` to go. None when Python still has them, or never had."""
    return _first([module.partition(".")[0] for module in modules], _GONE)


def gone_name(error: str) -> Gone | None:
    """What this AttributeError misses, when Python itself had it."""
    return _first([".".join(found) for found in _NO_NAME.findall(error)], _GONE_NAMES)


def _first(asked: list[str], among: dict[tuple[int, int], frozenset[str]]) -> Gone | None:
    return next((Gone(name, f"{major}.{minor}", f"{major}.{minor - 1}") for (major, minor), gone in among.items() for name in asked if name in gone), None)
