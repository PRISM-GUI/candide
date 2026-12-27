"""The address a program names as it prints, ready to open in the browser, and what the user is shown of it."""

import time

import pytest

from candide.core.served_pages import LOOKED_AT_MOST, address_in, shown

# Lines copied from the programs that print them, and the address of this computer each one names.
LINES = [
    ("Serving HTTP on 0.0.0.0 port 18771 (http://0.0.0.0:18771/) ...", "http://localhost:18771/"),
    ("  Local:            http://localhost:18772", "http://localhost:18772"),
    ("  On Your Network:  http://10.244.9.95:18772", None),
    (
        "  \x1b[32m\u279c\x1b[39m  \x1b[1mLocal\x1b[22m:   \x1b[36mhttp://localhost:\x1b[1m18773\x1b[22m/\x1b[39m",
        "http://localhost:18773/",
    ),
    ("INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)", "http://127.0.0.1:8000"),
    (" * Running on http://127.0.0.1:5000", "http://127.0.0.1:5000"),
    ("Starting development server at http://127.0.0.1:8000/.", "http://127.0.0.1:8000/"),
    ("http://localhost:8888/lab?token=abc", "http://localhost:8888/lab?token=abc"),
    ("Listening on http://[::1]:8000", "http://[::1]:8000"),
    ("Listening on http://[::]:8000/", "http://localhost:8000/"),
    ("Open http://LOCALHOST:5173/", "http://localhost:5173/"),
    # another computer, or a name that only begins alike
    ("  On Your Network:  http://192.168.1.4:5173", None),
    ("http://localhost.evil.com:8000/", None),
    ("http://127.0.0.1.evil.com:8000/", None),
    ("http://user@localhost:8000/", None),
    ("http://localhost:8000@evil.com/", None),
    ("a file: file://localhost:5173/x", None),
    # a port there must be, and one a browser opens
    (" * Running on http://127.0.0.1", None),
    ("Serving HTTP on http://localhost/", None),
    ("http://localhost:0/", None),
    ("http://localhost:70000/", None),
    ("http://localhost:123456/", None),
    # the sentence around it ends where the address does
    ("See (http://localhost:5173/).", "http://localhost:5173/"),
    ("<http://localhost:5173/x>", "http://localhost:5173/x"),
    ("http://localho\u017ft:5173/", None),
    ("nothing to see here", None),
]


@pytest.mark.parametrize("line, address", LINES)
def test_the_address_of_this_computer_that_a_line_names(line, address):
    assert address_in(line) == address


@pytest.mark.parametrize(
    "address, told",
    [
        ("http://localhost:8888/lab?token=abc", "localhost:8888"),
        ("http://127.0.0.1:8000/", "127.0.0.1:8000"),
        ("http://localhost:5173", "localhost:5173"),
    ],
)
def test_what_the_user_is_told_is_the_host_and_the_port_only(address, told):
    """The path may hold a token: it is a secret, and it is not shown."""
    assert shown(address) == told


def test_a_line_of_a_million_letters_is_read_at_once():
    started = time.monotonic()
    assert address_in("x" * 1_000_000) is None
    assert time.monotonic() - started < 0.5


def test_an_address_cut_in_its_middle_is_not_another_one():
    said = "http://localhost:5173/"
    for kept in range(1, len(said)):
        assert address_in(" " * (LOOKED_AT_MOST - kept) + said + " and more") is None


def test_the_colours_of_a_line_do_not_count():
    assert address_in("\x1b[32m" * 300 + "\x1b[39m http://localhost:5173/") == "http://localhost:5173/"


def test_the_address_after_the_first_two_thousand_characters_is_not_seen():
    assert address_in("x" * 3_000 + " http://localhost:5173/") is None
