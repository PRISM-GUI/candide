"""A program that prints where it answers: the line above the files, and its button opening the browser."""

import http.server
import socket
import socketserver
import threading
import time
import webbrowser

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.images import Port, container_name_of, said_of
from candide.plugins.pytest_tests import CHANNEL as TESTS_CHANNEL
from candide.plugins.run import RUN_CHANNEL
from candide.ui import served_offer


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            yield window, app
    finally:
        window.close()


@pytest.fixture
def served():
    """A program that answers on a port of its own, as a run of one would: its port. No HTTPServer, which asks the
    network for this computer's name: up to 30 s on a Mac."""
    server = socketserver.TCPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _free_port() -> int:
    """A port of this computer where nothing listens."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _prints(window, line: str, channel: str = RUN_CHANNEL, title: str = "python -m http.server") -> int:
    """A run that printed `line`, and its number."""
    output = window.core.output
    run = output.start(title, channel)
    output.write(run, [line])
    return run


def _offered(window) -> str:
    """What the line above the files says, or nothing."""
    return window.of_text.value if window.of_there.value else ""


def _nothing_to_answer(monkeypatch) -> None:
    """A look that gives up at once: nothing listens, and the test does not wait ten times."""
    monkeypatch.setattr(served_offer, "TRIES", 2)
    monkeypatch.setattr(served_offer, "BETWEEN_SECONDS", 0.01)


def test_the_address_the_program_answers_at_is_offered(window, served):
    window, app = window
    _prints(window, f" * Running on http://127.0.0.1:{served}")
    app.wait_until(lambda: _offered(window) == f"Your program answers at 127.0.0.1:{served}", 20)
    assert window.of_yes.text == "Open in the Browser"


def test_of_an_image_only_the_port_opened_on_this_computer_counts(window, served, monkeypatch):
    """What its program prints is where it answers inside the container; another program may answer there on this computer."""
    window, app = window
    monkeypatch.setattr(served_offer, "BETWEEN_SECONDS", 0.01)
    title = f"podman run --rm --name {container_name_of('web')} -p 127.0.0.1:{served}:80 --pull=never web"
    run = _prints(window, f"Listening on http://0.0.0.0:{served}", title=title)
    window.core.output.write(run, [f"Port 80 of the image answers at http://127.0.0.1:{served}/a/page"])  # the image may say anything
    time.sleep(0.5)
    assert _offered(window) == ""
    window.core.output.write(run, [said_of(Port(80), served)])
    app.wait_until(lambda: _offered(window) == f"Your program answers at 127.0.0.1:{served}", 20)


def test_the_button_opens_it_in_the_browser(window, served, monkeypatch):
    window, app = window
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    _prints(window, f" * Running on http://127.0.0.1:{served}")
    app.wait_until(lambda: window.of_there.value, 20)
    window.of_yes.value += 1
    app.wait_until(lambda: opened == [f"http://127.0.0.1:{served}"], 20)


def test_it_goes_when_the_program_ends(window, served):
    window, app = window
    run = _prints(window, f" * Running on http://127.0.0.1:{served}")
    app.wait_until(lambda: window.of_there.value, 20)
    window.core.output.finish(run, "done")
    app.wait_until(lambda: not window.of_there.value, 20)


def test_an_address_where_nothing_listens_is_not_offered(window, monkeypatch):
    window, _app = window
    _nothing_to_answer(monkeypatch)
    _prints(window, f"connecting to http://127.0.0.1:{_free_port()}")
    time.sleep(0.5)  # its two looks are over: nothing answers, so nothing is offered
    assert "Your program answers at" not in _offered(window)


@pytest.mark.parametrize("channel", ("build", TESTS_CHANNEL))
def test_a_line_of_a_build_or_of_the_tests_offers_nothing(window, served, channel):
    window, _app = window
    _prints(window, f" * Running on http://127.0.0.1:{served}", channel)
    time.sleep(0.5)  # the address answers, but this is not the Run panel's own run
    assert "Your program answers at" not in _offered(window)


def test_two_addresses_of_one_run_make_one_offer(window, served, monkeypatch):
    """The one that answers: a client that says where it connects to serves nothing."""
    window, app = window
    _nothing_to_answer(monkeypatch)
    run = _prints(window, f"connecting to http://127.0.0.1:{_free_port()}")
    window.core.output.write(run, [f" * Running on http://127.0.0.1:{served}"])
    app.wait_until(lambda: _offered(window) == f"Your program answers at 127.0.0.1:{served}", 20)
    time.sleep(0.5)
    assert _offered(window) == f"Your program answers at 127.0.0.1:{served}"


def test_once_opened_nothing_more_is_offered_for_that_run(window, served, monkeypatch):
    window, app = window
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    run = _prints(window, f" * Running on http://127.0.0.1:{served}")
    app.wait_until(lambda: window.of_there.value, 20)
    window.of_yes.value += 1
    app.wait_until(lambda: opened, 20)
    window.core.output.write(run, [f"see http://localhost:{served}/other"])
    time.sleep(0.5)
    assert "Your program answers at" not in _offered(window)


def test_a_program_that_names_thousands_of_addresses_is_asked_about_a_few(window, monkeypatch):
    window, _app = window
    monkeypatch.setattr(served_offer, "BETWEEN_SECONDS", 0.01)
    asked = []
    monkeypatch.setattr(served_offer.socket, "create_connection", lambda place, timeout: asked.append(place) or _refused())
    run = _prints(window, "it begins")
    window.core.output.write(run, [f"GET http://localhost:{port}/{page}" for port in range(9000, 9100) for page in range(30)])
    time.sleep(1)
    assert len(set(asked)) == served_offer.MOST_PLACES


def _refused():
    raise ConnectionRefusedError


def test_what_else_runs_meanwhile_leaves_the_offer_there(window, served):
    """A commit refused by a hook, a program that is timed or debugged: they print in the same panel."""
    window, app = window
    server = _prints(window, f" * Running on http://127.0.0.1:{served}")
    app.wait_until(lambda: window.of_there.value, 20)
    other = _prints(window, "ruff....Failed")
    window.core.output.finish(other, "refused", "error")
    window.core.output.write(server, ["GET / 200"])
    time.sleep(0.3)
    assert _offered(window) == f"Your program answers at 127.0.0.1:{served}"
    window.core.output.finish(server, "done")
    app.wait_until(lambda: not window.of_there.value, 20)


def test_a_server_that_says_it_after_another_run_began_is_offered(window, served):
    window, app = window
    server = _prints(window, "it begins")
    _prints(window, "another")
    window.core.output.write(server, [f" * Running on http://127.0.0.1:{served}"])
    app.wait_until(lambda: _offered(window) == f"Your program answers at 127.0.0.1:{served}", 20)
