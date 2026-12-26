"""Go > Go to Implementation and Go to Type Definition."""

import concurrent.futures

import prism
import pytest

from tests.test_app import _TWO_FILES, _FakeServer, _span, _window_with_server


class _Server(_FakeServer):
    def __init__(self, **kin):
        super().__init__()
        self._kin = kin

    def kin_async(self, loc, kin):
        return self._pool.submit(lambda: self._kin.get(kin))


@pytest.fixture
def shown(tmp_path, monkeypatch):
    opened = []

    def show(server):
        window = _window_with_server(tmp_path, monkeypatch, server, _TWO_FILES)
        opened.append(window)
        return window

    yield show
    for window in opened:
        window.close()


def _ask(app, window, label):
    window.open_file("a.py")
    app.wait_until(lambda: window.current_path == "a.py", 5)
    window._post(lambda: (window._documents["a.py"].set_caret(0, 4), window._go_chosen(label)))


def test_the_only_one_is_shown_and_back_returns(shown):
    window = shown(_Server(implementation=[_span("b.py", 1, 2, 3)]))
    with prism.headless(window, timeout=10) as app:
        _ask(app, window, "Go to Implementation")
        app.wait_until(lambda: window.current_path == "b.py" and window._documents["b.py"].caret == (1, 3), 5)
        window._post(lambda: window._go_chosen("Back"))
        app.wait_until(lambda: window.current_path == "a.py", 5)


def test_several_are_a_list(shown):
    window = shown(_Server(implementation=[_span("b.py", 0, 4, 5), _span("b.py", 1, 2, 3)]))
    with prism.headless(window, timeout=10) as app:
        _ask(app, window, "Go to Implementation")
        app.wait_until(lambda: window.quick_open.open and len(window.quick_results.to_list()) == 2, 5)
        assert window.quick_hint.value == "Implementations of f"
        window._post(lambda: window._quick.open_row(1))
        app.wait_until(lambda: window.current_path == "b.py", 5)


def test_the_one_the_caret_is_on_is_not_a_place_to_go_to(shown):
    window = shown(_Server(implementation=[_span("a.py", 0, 4, 5), _span("b.py", 1, 2, 3), _span("b.py", 0, 0, 1)]))
    with prism.headless(window, timeout=10) as app:
        _ask(app, window, "Go to Implementation")
        app.wait_until(lambda: window.quick_open.open and len(window.quick_results.to_list()) == 2, 5)


@pytest.mark.parametrize(
    ("answer", "label", "said"),
    [
        ({"implementation": []}, "Go to Implementation", "No implementation of f"),
        ({"type_definition": []}, "Go to Type Definition", "The type of f is not defined in a file"),
        ({}, "Go to Type Definition", "Go to Type Definition: this language's server does not know it"),
    ],
)
def test_none_is_said(shown, answer, label, said):
    window = shown(_Server(**answer))
    with prism.headless(window, timeout=10) as app:
        _ask(app, window, label)
        app.wait_until(lambda: window.status.value == said, 5)


def test_a_server_that_fails_is_said(shown):
    server = _Server()
    failed = concurrent.futures.Future()
    failed.set_exception(RuntimeError("still indexing"))
    server.kin_async = lambda loc, kin: failed
    window = shown(server)
    with prism.headless(window, timeout=10) as app:
        _ask(app, window, "Go to Implementation")
        app.wait_until(lambda: window.status.value == "Go to Implementation failed: still indexing", 5)
