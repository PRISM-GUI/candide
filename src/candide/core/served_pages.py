"""The address of this computer that a program names as it prints where it answers, ready to open in the browser, and what the
user is told of it. Pure: no window, no thread."""

import re
from urllib.parse import urlsplit

from candide.core.ansi import strip_ansi

LOOKED_AT_MOST = 2_000  # characters of a line, colours left out: what a program prints can be very long
_WITH_COLOURS = 2 * LOOKED_AT_MOST
_SENTENCE_ENDS = ").,;\"'>"
# What a browser opens in place of the host the program listens on: 0.0.0.0 and [::] are every interface of the machine.
_OPENED_AS = {"localhost": "localhost", "127.0.0.1": "127.0.0.1", "0.0.0.0": "localhost", "[::1]": "[::1]", "[::]": "localhost"}
# One pass, nothing tried twice: the text is a program's, and a long line must cost no more than a short one.
_ADDRESS = re.compile(
    r"(?<![\w@])(?P<scheme>https?)://(?P<host>localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(?P<port>\d{1,5})(?!\d)"
    r"(?P<rest>[/?#][!-~]*)?(?![\w@])",
    re.IGNORECASE | re.ASCII,
)


def address_in(line: str) -> str | None:
    """The first address of this computer that `line` names, as a browser opens it, or None."""
    if "://" not in line[:_WITH_COLOURS]:
        return None
    for found in _ADDRESS.finditer(_beginning(line)):
        address = _openable(found)
        if address is not None:
            return address
    return None


def shown(address: str) -> str:
    """Where the user goes: the host and the port, never the path nor the query, which may hold a secret."""
    return urlsplit(address).netloc


def _beginning(line: str) -> str:
    """Without its last word when the line goes on: half an address is another one."""
    said = strip_ansi(line[:_WITH_COLOURS])
    whole = len(line) <= _WITH_COLOURS and len(said) <= LOOKED_AT_MOST
    return said if whole else said[:LOOKED_AT_MOST].rpartition(" ")[0]


def _openable(found: re.Match) -> str | None:
    port = int(found["port"])
    if not 1 <= port <= 65535:
        return None
    rest = (found["rest"] or "").rstrip(_SENTENCE_ENDS)
    return f"{found['scheme'].lower()}://{_OPENED_AS[found['host'].lower()]}:{port}{rest}"
