"""Snippets of one's own, in the real editor."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.snippets import Snippet


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.txt").write_text("")
    (tmp_path / "b.py").write_text("def f(x):\n    if x:\n        return {'a': x}\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _open(window, path):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: window.current_path == path, 20)
    return window._documents[path]


def _choose(window):
    window._post(lambda: window._edit_chosen("Insert Snippet\u2026"))


def test_selected_code_is_kept_and_comes_back_in_another_place(window):
    wait = window.app.wait_until
    document = _open(window, "b.py")
    window._post(lambda: (document.set_caret(1, 0), document.set_caret(2, 23, extend=True)))
    wait(lambda: document.selection[0] != document.selection[1], 20)
    _choose(window)
    wait(lambda: window.sn_popup.open and window.sn_text.value == "if x:\n\treturn {'a': x\\}", 20)
    assert window.sn_language.value == "Python" and not window.sn_ready.value
    window.sn_name.value = "if a"
    wait(lambda: window.sn_note.value.startswith("A name is one word") and not window.sn_ready.value, 20)
    window.sn_name.value = "ifa"
    window.sn_text.value = "if ${1:x}:\n\treturn {'a': ${1:x}\\}$0"
    wait(lambda: window.sn_ready.value, 20)
    window.sn_save.value += 1
    wait(lambda: not window.sn_popup.open and window.status.value == "Kept: type ifa to have it", 20)

    window._post(lambda: (document.set_caret(0, 9), document.focus()))
    wait(lambda: document.caret == (0, 9), 20)
    _choose(window)
    wait(lambda: window.quick_results.to_list() == ["ifa \u2014 if ${1:x}: \u2026", "New Snippet\u2026"], 20)
    window._post(window._quick.accept)
    wait(lambda: document.text.startswith("def f(x):if x:\n    return {'a': x}\n    if x:"), 20)
    window.app.type_text("y")
    wait(lambda: document.text.startswith("def f(x):if y:\n    return {'a': y}\n"), 20)


def test_one_is_offered_while_its_name_is_typed_where_no_server_answers(window):
    wait = window.app.wait_until
    window.core.snippets.keep(":dear", Snippet("Dear ${1:you},$0"))
    window.core.snippets.keep("python:deer", Snippet("deer", "python"))
    document = _open(window, "a.txt")
    window._post(document.focus)
    assert window._offered("a.txt", 0, 0) == [("dear", "Dear ${1:you},$0", "your snippet", True, None, False)]
    window.app.wait_until(lambda: window.app.type_text("de") or True, 5)
    wait(lambda: document.text == "de", 20)
    window.app.press_keys(["Enter"])
    wait(lambda: document.text == "Dear you,", 20)


def test_one_is_changed_or_removed_with_a_right_click(window):
    wait, kept = window.app.wait_until, window.core.snippets
    kept.keep(":a", Snippet("one"))
    kept.keep(":b", Snippet("two"))
    _open(window, "a.txt")
    _choose(window)
    wait(lambda: len(window.quick_results.to_list()) == 3, 20)
    window._post(lambda: (window._quick._right_clicked(), window._quick._menu_choice("Change\u2026")))
    wait(lambda: window.sn_popup.open and window.sn_text.value == "one", 20)
    window.sn_name.value = "b"
    wait(lambda: window.sn_note.value == "There is a snippet b already", 20)
    window.sn_name.value = "c"
    wait(lambda: window.sn_ready.value, 20)
    window.sn_save.value += 1
    wait(lambda: list(kept.all()) == [":c", ":b"], 20)
    window._post(lambda: window._snippets.remove(":c"))
    wait(lambda: list(kept.all()) == [":b"], 20)
