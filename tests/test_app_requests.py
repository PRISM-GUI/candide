"""A `.http` file in a window: the words above each request send it, and the answer shows beside the code."""

import functools
import json
import time

import pytest

prism = pytest.importorskip("prism")

from candide.app import build_window
from candide.core.core import open_workspace
from candide.plugins import http_requests
from fake_requests import Web

FILE = """\
@host = {url}

### List the missions
GET {{{{host}}}}/missions
Accept: application/json

### Add a mission
POST {{{{host}}}}/echo
Content-Type: application/json

{{"name": "one"}}
"""


class Shown:
    """The window and its file of requests."""

    def __init__(self, tmp_path, text, name="api.http", seconds=20):
        self._seconds, self.name = seconds, name
        self.file = tmp_path / name
        self.file.write_text(text)
        core = open_workspace(tmp_path)
        if core.http is None:  # the entry points of the package installed here may be older than this tree
            http_requests.activate(core)
        self.window = build_window(core, self.file)

    def __enter__(self):
        self._running = prism.headless(self.window, timeout=self._seconds)
        self.app = self._running.__enter__()
        self.until(lambda: self.window._path == self.name)
        return self

    def __exit__(self, *error):
        try:
            self._running.__exit__(*error)
        finally:
            self.window.close()

    @property
    def side(self):
        return self.window._http

    @property
    def look(self):
        """Once something was sent."""
        self.until(lambda: self.name in self.side._looks)
        return self.side._looks[self.name]

    def until(self, reached):
        self.app.wait_until(reached, 10)

    def send(self, label="Send Request"):
        self.window._post(lambda: self.window._menu_bar._choose("run_menu", label))


def test_the_menu_sends_the_request_of_the_caret_and_shows_its_answer(tmp_path):
    with Web() as web, Shown(tmp_path, FILE.format(url=web.url)) as shown:
        assert "Send Request" in shown.window._editor_menu_items()
        coloured = lambda: any(style == "keyword" for _line, _begin, _end, style in shown.window._documents["api.http"].semantic_spans)
        shown.until(coloured)
        time.sleep(1.5)  # as long as a language server would take to say that it has none
        assert coloured()
        shown.send()

        shown.until(lambda: shown.look.answer is not None)
        assert shown.look.said.value.startswith("200 OK, ")
        assert shown.look.said.value.endswith(f": GET {web.url}/missions")
        assert shown.look.shown.value and not shown.look.waiting.value
        assert shown.look.document.language == "json" and '"name": "a"' in shown.look.document.text
        assert web.last().path == "/missions"


def test_the_word_above_a_request_sends_that_one(tmp_path):
    with Web() as web, Shown(tmp_path, FILE.format(url=web.url)) as shown:
        shown.window._post(lambda: shown.side._word_clicked("api.http", 1, "Send"))

        shown.until(lambda: shown.look.answer is not None)
        assert (web.last().method, web.last().path) == ("POST", "/echo")
        assert f": POST {web.url}/echo" in shown.look.said.value
        assert web.last().body == b'{"name": "one"}'


def test_the_words_say_which_environment_is_chosen(tmp_path, monkeypatch):
    text = "@path = /missions\n\n### List\nGET {{base}}{{path}}\n"
    with Web() as first, Web() as second:
        (tmp_path / "http-client.env.json").write_text(json.dumps({"dev": {"base": first.url}, "prod": {"base": second.url}}))
        with Shown(tmp_path, text) as shown:
            written, rows = [], []
            side = shown.side
            real, side._write_words = side._write_words, lambda path, words, requests: (written.append(words), real(path, words, requests))
            monkeypatch.setattr(shown.window._quick, "choose", lambda offered, title="", menus=None: rows.extend(offered))
            shown.window._post(lambda: side.read("api.http"))
            shown.until(lambda: written and written[-1] == ["Send", "With: dev"])

            shown.window._post(lambda: side._choose_environment("api.http"))
            shown.until(lambda: rows)
            assert [label for label, _action in rows] == ["No environment", "dev", "prod"]

            shown.window._post(lambda: rows[2][1]())
            shown.until(lambda: written[-1] == ["Send", "With: prod"])
            shown.send()
            shown.until(lambda: shown.look.answer is not None)
            assert [each.path for each in second.asked] == ["/missions"]
            assert first.asked == []

            shown.window._post(lambda: rows[0][1]())
            shown.until(lambda: written[-1] == ["Send", "With: none"])


def test_a_value_nobody_gives_is_on_the_line_and_nothing_is_sent(tmp_path):
    with Web() as web, Shown(tmp_path, f"### List\nGET {web.url}/{{{{token}}}}\n") as shown:
        shown.send()

        shown.until(lambda: shown.look.said.value == "No value for {{token}}")
        assert shown.look.document.text == "" and not shown.look.waiting.value
        assert web.asked == []


def test_the_headers_and_what_was_sent_are_a_choice_away(tmp_path):
    with Web() as web, Shown(tmp_path, f"### List\nGET {web.url}/missions\nAuthorization: Bearer secret\n") as shown:
        shown.send()
        shown.until(lambda: shown.look.answer is not None)

        shown.window._post(functools.partial(setattr, shown.look.choice, "value", "Headers"))
        shown.until(lambda: "Content-Type: application/json" in shown.look.document.text)
        shown.window._post(functools.partial(setattr, shown.look.choice, "value", "What was sent"))
        shown.until(lambda: shown.look.document.text.startswith(f"GET {web.url}/missions"))
        assert "Authorization: (hidden)" in shown.look.document.text
        shown.window._post(functools.partial(setattr, shown.look.choice, "value", "Answer"))
        shown.until(lambda: '"name": "a"' in shown.look.document.text)
        shown.window._post(functools.partial(setattr, shown.look.shown, "value", False))
        shown.until(lambda: not shown.look.shown.value)


def test_a_tab_closed_while_it_waits_shows_nothing_and_raises_nothing(tmp_path):
    with Web() as web, Shown(tmp_path, f"### Slow\nGET {web.url}/slow\n") as shown:
        shown.send()
        shown.until(lambda: shown.look.waiting.value)
        shown.window._post(lambda: shown.window.open_files.replace_all([]))

        shown.until(lambda: "api.http" not in shown.side._looks and "api.http" not in shown.side._running)
        assert shown.window._path is None
        shown.window._post(lambda: None)


def test_a_file_of_rest_requests_is_one_too(tmp_path):
    with Web() as web, Shown(tmp_path, f"### List\nGET {web.url}/missions\n", name="api.rest") as shown:
        shown.send()

        shown.until(lambda: shown.look.answer is not None)
        assert web.last().path == "/missions"


def test_stop_is_said_at_once_and_the_next_answer_shows(tmp_path):
    with Web() as web, Shown(tmp_path, f"### Slow\nGET {web.url}/slow\n\n### List\nGET {web.url}/missions\n") as shown:
        shown.send()
        shown.until(lambda: shown.look.waiting.value)
        look = shown.look
        shown.window._post(lambda: shown.side._stopped_by_hand(look))
        shown.until(lambda: look.said.value == "Stopped" and not look.waiting.value)
        shown.window._post(lambda: shown.side._send(shown.name, 1))
        shown.until(lambda: look.said.value.startswith("200 OK"))


def test_a_renamed_file_keeps_its_environment_and_its_requests(tmp_path):
    (tmp_path / "http-client.env.json").write_text('{"dev": {}, "prod": {}}')
    with Web() as web, Shown(tmp_path, f"### List\nGET {web.url}/missions\n") as shown:
        shown.window._post(lambda: shown.side._keep("api.http", "prod"))
        shown.until(lambda: shown.side._chosen.get("api.http") == "prod")
        (tmp_path / "api.http").rename(tmp_path / "web.http")
        shown.window._post(lambda: shown.window._moves.follow_tabs("api.http", "web.http"))
        shown.until(lambda: shown.window._path == "web.http" and shown.side.paths() == ["web.http"])
        shown.name = "web.http"
        assert shown.side._chosen == {"web.http": "prod"}
        shown.send()
        shown.until(lambda: shown.look.said.value.startswith("200 OK"))


def test_the_window_s_own_command_is_not_for_an_agent(tmp_path, as_agent):
    with Web() as web, Shown(tmp_path, FILE.format(url=web.url)) as shown:
        assert "http.send" in as_agent(shown.window.core, "window.send_request")
        shown.window.core.commands.run("window.send_request")
        shown.until(lambda: web.asked)
        shown.until(lambda: shown.look.answer is not None)
        assert len(web.asked) == 1
