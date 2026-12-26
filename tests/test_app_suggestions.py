"""What the user's model server would write next, in the real editor, from a fake server."""

import http.server
import json
import threading

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.settings import user_only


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
