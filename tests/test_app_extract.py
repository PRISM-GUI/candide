"""Edit > Extract Variable, Extract Function and Inline Variable."""

import dataclasses

import prism
import pytest

from tests.test_app import _TWO_FILES, _FakeServer, _actions, _window_with_server


@pytest.fixture
def shown(tmp_path, monkeypatch):
    windows = []

    def show(files, server=None):
        window = _window_with_server(tmp_path, monkeypatch, server or _FakeServer(), files)
        windows.append(window)
        return window

    yield show
    for window in windows:
        window.close()


def _select(window, app, path, start, end):
    window.open_file(path)
    app.wait_until(lambda: window.current_path == path, 5)
    window._post(lambda: (window._documents[path].set_caret(*start), window._documents[path].set_caret(*end, extend=True)))
    app.wait_until(lambda: tuple(window._documents[path].selection) == (start, end), 5)


def test_the_new_name_is_typed_where_it_is_made_and_used(shown):
    window = shown({"a.py": "print(1 + 2)\n"})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.py", (0, 6), (0, 11))
        window._post(lambda: window._edit_chosen("Extract Variable"))
        app.wait_until(lambda: window._documents["a.py"].text == "value = 1 + 2\nprint(value)\n", 5)
        app.type_text("three")
        app.wait_until(lambda: window._documents["a.py"].text == "three = 1 + 2\nprint(three)\n", 5)


def test_statements_become_a_function_and_one_undo_takes_it_back(shown):
    text = "def f(a):\n    b = a + 1\n    print(b)\n"
    window = shown({"a.py": text})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.py", (1, 4), (2, 12))
        app.press_keys(["Ctrl+Alt+M"])
        app.wait_until(lambda: window._documents["a.py"].text.startswith("def extracted(a):\n"), 5)
        window._post(lambda: window._edit_chosen("Undo"))
        app.wait_until(lambda: window._documents["a.py"].text == text, 5)


def test_why_it_cannot_be_is_said(shown):
    window = shown({"a.py": "print(1 + 2)\n"})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.py", (0, 6), (0, 9))
        window._post(lambda: window._edit_chosen("Extract Variable"))
        app.wait_until(lambda: window.status.value == "Select an expression that is whole", 5)


def test_quick_fix_lists_what_the_selection_allows(shown):
    window = shown({"a.py": "print(1 + 2)\n"})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.py", (0, 6), (0, 11))
        app.press_keys(["Ctrl+."])
        app.wait_until(lambda: window.quick_open.open, 5)
        assert window.quick_results.to_list() == ["Extract Variable"]


def test_another_language_asks_its_server(shown):
    first, second = _actions()
    server = _FakeServer(actions=[first, dataclasses.replace(second, title="Extract subexpression to variable", kind="refactor")])
    files = {name.replace(".py", ".cpp"): text for name, text in _TWO_FILES.items()}
    window = shown(files, server)
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.cpp")
        app.wait_until(lambda: window.current_path == "a.cpp", 5)
        made = []
        window._changing.apply_fix = lambda path, action: made.append((path, action.title))
        window._extract._answered("Extract Variable", "a.cpp", server.code_actions_async(None))
        assert made == [("a.cpp", "Extract subexpression to variable")]


def test_a_variable_is_inlined_from_quick_fix(shown):
    window = shown({"a.py": "a = 1\nb = a + 1\nprint(b * 2)\n"})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.py", (2, 7), (2, 7))
        app.press_keys(["Ctrl+."])
        app.wait_until(lambda: window.quick_open.open, 5)
        assert window.quick_results.to_list() == ["Inline Variable"]
        app.press_keys(["Down", "Enter"])
        app.wait_until(lambda: window._documents["a.py"].text == "a = 1\nprint((a + 1) * 2)\n", 5)
        app.wait_until(lambda: window._documents["a.py"].caret == (1, 6) and window.status.value == "Inlined", 5)


def test_a_function_is_documented_in_the_way_of_its_neighbours(shown):
    window = shown({"a.py": "def f(side: int):\n    return side\n", "b.py": 'def g(a):\n    """It.\n\n    Args:\n        a: b\n    """\n'})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.py", (1, 4), (1, 4))
        window._post(lambda: window._edit_chosen("Document the Function"))
        document = window._documents["a.py"]
        app.wait_until(lambda: "Args:" in document.text, 5)
        app.type_text("Doubles.")
        app.press_keys(["Tab"])
        app.type_text("the side")
        app.wait_until(lambda: "the side" in document.text, 5)
        assert document.text == (
            'def f(side: int):\n    """Doubles.\n\n    Args:\n        side (int): the side\n\n    Returns:\n        ...\n    """\n    return side\n'
        )
        window._post(lambda: window._edit_chosen("Document the Function"))
        app.wait_until(lambda: "documented already" in window.status.value, 5)


def test_the_quick_fixes_offer_to_document(shown):
    window = shown({"a.cpp": "int area(int side) {\n"})
    with prism.headless(window, timeout=20) as app:
        _select(window, app, "a.cpp", (0, 5), (0, 5))
        app.press_keys(["Ctrl+."])
        app.wait_until(lambda: "Document the Function" in window.quick_results.to_list(), 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: window._documents["a.cpp"].text == "/**\n * What it does.\n * @param side ...\n * @return ...\n */\nint area(int side) {\n", 5)
