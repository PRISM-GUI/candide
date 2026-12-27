"""The modules that Python itself had, and has no more: a program that imports one runs in an older Python."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

# Without those that only some systems had: their absence says nothing of the version.
_GONE = {
    (3, 12): frozenset(("asynchat", "asyncore", "distutils", "imp", "smtpd")),
    (3, 13): frozenset("""aifc audioop cgi cgitb chunk imghdr lib2to3 mailcap nntplib pipes sndhdr sunau telnetlib uu xdrlib""".split()),
}


class Gone(NamedTuple):
    module: str
    since: str
    last: str  # Python that has it


def gone_module(modules: Iterable[str]) -> Gone | None:
    """The first of `modules` to go. None when Python still has them, or never had."""
    asked = [module.partition(".")[0] for module in modules]
    return next(
        (Gone(module, f"{major}.{minor}", f"{major}.{minor - 1}") for (major, minor), gone in _GONE.items() for module in asked if module in gone),
        None,
    )
