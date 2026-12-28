import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

KEY = "diff:a.py \u2192 src/b.py"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\n")
    (tmp_path / "src/b.py").write_text("one = 1\ntwo = 3\n")
    (tmp_path / "src/a.py").write_text("one = 1\ntwo = 2\n")
    (tmp_path / "raw.bin").write_bytes(b"\xff\xfe\0")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def test_two_files_as_a_diff(window):
    window._post(lambda: window.files.__setattr__("selected", window.tree_source.id_of("a.py")))
    window._post(lambda: window._files.menu_choice("Compare with\u2026"))
    window.app.wait_until(lambda: window.quick_open.open, 20)
    assert window.quick_results.to_list()[0] == "src/a.py"  # the same name first
    window._post(lambda: window._comparison.open("a.py", "src/b.py"))
    window.app.wait_until(lambda: window.current_file.value == KEY, 20)
    assert window._git.diffs[KEY].text == "--- a/a.py\n+++ b/src/b.py\n@@ -1,2 +1,2 @@\n one = 1\n-two = 2\n+two = 3\n"


def test_what_is_not_saved_is_compared_and_two_same_files_say_so(window):
    window._post(lambda: window._open("a.py"))
    window.app.wait_until(lambda: "a.py" in window._documents, 20)
    window._post(lambda: window._comparison.open("a.py", "src/a.py"))
    window.app.wait_until(lambda: window.status.value == "a.py and src/a.py are the same", 20)
    window._post(lambda: window._changing.replace_text("a.py", "one = 1\ntwo = 4\n"))
    window._post(lambda: window._comparison.open("a.py", "src/a.py"))
    window.app.wait_until(lambda: "-two = 4\n+two = 2" in "".join(d.text for d in window._git.diffs.values()), 20)


def test_a_file_that_is_not_text(window):
    window._post(lambda: window._comparison.open("a.py", "raw.bin"))
    window.app.wait_until(lambda: window.status.value == "Not compared: raw.bin is not a text file", 20)


def test_the_clipboard_with_the_file_then_with_the_selected_lines(window):
    window._post(lambda: window._open("a.py"))
    window.app.wait_until(lambda: "a.py" in window._documents, 20)
    prism._set_clipboard_text("one = 1\r\ntwo = 5")  # without an end to its last line
    window._post(lambda: window._menu_chosen("Compare With Clipboard"))
    window.app.wait_until(lambda: "diff:the clipboard \u2192 a.py" in window._git.diffs, 20)
    assert window._git.diffs["diff:the clipboard \u2192 a.py"].text.endswith(" one = 1\n-two = 5\n+two = 2\n")

    def select_second_line():
        window._open("a.py")
        window._documents["a.py"].set_caret(1, 0)
        window._documents["a.py"].set_caret(1, 7, extend=True)
        window._editor_menu_choice("Compare With Clipboard")

    prism._set_clipboard_text("two = 2\n")
    window._post(select_second_line)
    window.app.wait_until(lambda: window.status.value == "the clipboard and a.py, line 2 are the same", 20)
    prism._set_clipboard_text("")
    window._post(select_second_line)
    window.app.wait_until(lambda: window.status.value == "There is no text on the clipboard", 20)


def test_a_line_the_selection_only_reaches_is_not_named(window):
    def select_first_line():
        window._open("a.py")
        window._documents["a.py"].set_caret(0, 0)
        window._documents["a.py"].set_caret(1, 0, extend=True)
        window._menu_chosen("Compare With Clipboard")

    prism._set_clipboard_text("one = 1")
    window._post(select_first_line)
    window.app.wait_until(lambda: window.status.value == "the clipboard and a.py, line 1 are the same", 20)
