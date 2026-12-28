"""What the user's model server would write next, in the real editor, from a fake server."""

import http.server
import json
import subprocess
import threading
import time

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.settings import user_only
from candide.core.trust import Trust


class _Fake(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.asked.append(asked["prompt"])
        self._say(self.server.status, {"choices": [{"text": self.server.answer}]} if self.server.status == 200 else {"error": "busy"})

    def do_GET(self):
        self._say(404, {})

    def _say(self, status, answer):
        body = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def server():
    fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
    fake.asked, fake.answer, fake.status = [], "a + b\nprint(total)", 200
    fake.named = {"url": f"http://127.0.0.1:{fake.server_port}/v1", "model": "a-model"}
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    yield fake
    fake.shutdown()
    fake.server_close()


@pytest.fixture
def make(tmp_path):
    windows = []
    (tmp_path / "a.txt").write_text("total =")
    (tmp_path / ".env").write_text("KEY=")

    def made():
        window = build_window(open_workspace(tmp_path))
        running = prism.headless(window, timeout=40)
        window.app = running.__enter__()
        windows.append((window, running))
        return window

    yield made
    for window, running in windows:
        running.__exit__(None, None, None)
        window.close()


def _type(window, path, text):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: window.current_path == path, 20)
    document = window._documents[path]
    window._post(lambda: (document.set_caret(0, len(document.text)), document.focus()))
    window.app.wait_until(lambda: document.caret == (0, len(document.text)), 20)
    window.app.type_text(text)
    return document


def test_what_comes_next_is_suggested_once_the_typing_rests_and_tab_takes_it(make, server):
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    window = make()
    document = _type(window, "a.txt", " ")
    window.app.wait_until(lambda: document.suggestion == (0, 8, "a + b\nprint(total)"), 20)
    assert server.asked == ["total = "]
    server.answer = ""
    window.app.press_keys(["Tab"])
    window.app.wait_until(lambda: document.text == "total = a + b\nprint(total)" and document.suggestion is None, 20)
    window.app.wait_until(lambda: len(server.asked) == 2, 20)  # what follows it


def test_nothing_is_sent_of_a_file_with_passwords_and_an_error_is_said_once(make, server):
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    window = make()
    server.status = 503
    _type(window, ".env", "a")
    _type(window, "a.txt", " ")
    window.app.wait_until(lambda: "answered 503" in window.status.value and "busy" in window.status.value, 20)
    assert server.asked == ["total = "]
    window._post(lambda: setattr(window.status, "value", ""))
    window.app.type_text("b")
    window.app.wait_until(lambda: len(server.asked) == 2, 20)
    server.status = 200
    window.app.type_text("c")
    window.app.wait_until(lambda: window._documents["a.txt"].suggestion is not None, 20)
    assert "503" not in window.status.value


def test_a_file_git_ignores_is_not_sent(make, server, tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("mine.txt\n")
    (tmp_path / "mine.txt").write_text("key =")
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    Trust().trust(tmp_path)
    window = make()
    window.app.wait_until(lambda: window._git.git is not None, 20)
    _type(window, "mine.txt", " ")
    window.app.wait_until(lambda: window._documents["mine.txt"].text == "key = ", 20)
    time.sleep(0.6)
    document = _type(window, "a.txt", " ")
    window.app.wait_until(lambda: document.suggestion is not None, 20)
    assert server.asked == ["total = "]


def test_nothing_is_sent_of_a_repository_whose_git_is_not_asked(make, server, tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    window = make()
    _type(window, "a.txt", " ")
    window.app.wait_until(lambda: "folder you do not trust" in window.status.value, 20)
    assert not server.asked


def test_a_cell_is_suggested_what_follows_from_those_above(make, server, tmp_path):
    cells = [{"cell_type": "code", "id": str(at), "metadata": {}, "outputs": [], "execution_count": None, "source": text} for at, text in enumerate(("a = 1", "b =", "c = 3"))]
    (tmp_path / "n.ipynb").write_text(json.dumps({"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": 5}))
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    window = make()
    window._post(lambda: window._open("n.ipynb"))
    window.app.wait_until(lambda: window._notebooks.shown() is not None and window._notebooks.shown().book is not None and window._notebooks.shown().views, 20)
    tab = window._notebooks.shown()
    code = tab.in_order()[1].code
    window._post(lambda: (code.set_caret(0, 3), code.focus()))
    window.app.wait_until(lambda: code.caret == (0, 3), 20)
    window.app.type_text(" ")
    window.app.wait_until(lambda: code.suggestion == (0, 4, "a + b\nprint(total)"), 20)
    assert server.asked == ["a = 1\n\nb = "]
    window.app.press_keys(["Tab"])
    window.app.wait_until(lambda: code.text == "b = a + b\nprint(total)", 20)


def test_a_line_to_try_is_suggested_what_follows_from_its_script(make, server, tmp_path):
    (tmp_path / "s.py").write_text("# %%\nspeed = 1\n")
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    window = make()
    window._post(lambda: window._open("s.py"))
    window.app.wait_until(lambda: "s.py" in window._documents, 20)
    line = window._scripts._script("s.py").line
    window._post(lambda: (line.replace((0, 0), (0, 0), "x ="), line.set_caret(0, 3)))
    window.app.wait_until(lambda: line.suggestion == (0, 3, "a + b\nprint(total)"), 20)
    assert server.asked == ["# %%\nspeed = 1\n\nx ="]


def _rename(app, window, path, name):
    window.files.selected = window.tree_source.id_of(path)
    app.wait_until(lambda: window.files.selected == window.tree_source.id_of(path), 5)
    window._files.menu_choice("Rename")
    app.wait_until(lambda: window.file_name_popup.open, 5)
    window._files.name_submitted(name)
    app.wait_until(lambda: window.status.value.startswith(("Renamed to", "Could not")), 15)


def test_a_script_renamed_is_still_what_its_line_to_try_follows_from(make, server, tmp_path):
    (tmp_path / "s.py").write_text("# %%\nspeed = 1\n")
    user_only().set("suggestion_server", server.named)
    user_only().set("suggestions", True)
    window = make()
    window._post(lambda: window._open("s.py"))
    window.app.wait_until(lambda: "s.py" in window._documents, 20)
    line = window._scripts._script("s.py").line
    _rename(window.app, window, "s.py", "t.py")
    window._post(lambda: (line.replace((0, 0), (0, 0), "x ="), line.set_caret(0, 3)))
    window.app.wait_until(lambda: line.suggestion == (0, 3, "a + b\nprint(total)"), 20)
    assert server.asked == ["# %%\nspeed = 1\n\nx ="]


def test_a_server_is_named_and_tried_in_the_settings(make, server):
    window = make()
    window._post(lambda: window.core.commands.run("window.suggestions"))  # none yet: the settings ask for one
    window.app.wait_until(lambda: window.st_popup.open and window.st_page.value == 2, 20)
    window.st_suggestions.value = True
    window.app.wait_until(lambda: window.st_ai_said.value == "Name a model server first", 20)
    window.st_ai_url.value = server.named["url"]
    window.st_ai_model.value = "a-model"
    window.st_ai_try.value += 1
    window.app.wait_until(lambda: window.st_ai_said.value.startswith("It answers in") and window.st_ai_said.value.endswith("return a + b"), 20)
    kept = user_only().current
    assert kept.suggestions and kept.suggestion_server == server.named
    window._post(lambda: setattr(window.st_popup, "open", False))
    document = _type(window, "a.txt", " ")
    window.app.wait_until(lambda: document.suggestion is not None, 20)
    window._post(lambda: window.core.commands.run("window.suggestions"))
    window.app.wait_until(lambda: document.suggestion is None and window.status.value == "No text is suggested", 20)
    assert not user_only().current.suggestions


def test_a_project_names_no_server(tmp_path, server):
    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / "settings.toml").write_text(f'suggestions = true\n[suggestion_server]\nurl = "{server.named["url"]}"\n')
    current = open_workspace(tmp_path).settings.current
    assert (current.suggestions, current.suggestion_server) == (False, {})
