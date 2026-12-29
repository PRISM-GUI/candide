"""What a model server is asked, and what of its answer is shown."""

import http.server
import json
import threading

import pytest

from candide.core.suggestions import NoAnswer, Place, Server, Suggester, may_be_sent, tidy


def _place(text: str) -> Place:
    return Place(*text.split("|"))


def test_the_place_is_counted_in_bytes_and_cut():
    assert Place.at("é = 1\nx", 0, 3) == Place("é ", "= 1\nx")
    place = Place.at("a" * 9000 + "\n" + "b" * 9000, 1, 0)
    assert (len(place.before), len(place.after)) == (8000, 2000)


@pytest.mark.parametrize("text, is_open", [("x = |", True), ("f(|)", True), ("f(|):", True), ("x = |y", False), ("|", False), ("\n\n|", False), ("a\n|\nb", True)])
def test_a_text_is_suggested_where_it_cuts_nothing(text, is_open):
    assert _place(text).is_open == is_open


@pytest.mark.parametrize(
    "text, answer, shown",
    [
        ("return |\n", "a + b\n\n\ndef other():\n    pass", "a + b\n\n\ndef other():\n    pass"),
        ("def f():\n    return |\n", "a + b\n\n\ndef other():\n    pass", "a + b"),
        ("def f():\n    |\n\nx = 1", "if a:\n        return 1\n    return 2\n\nx = 1", "if a:\n        return 1\n    return 2"),
        ("open(|)", "path, 'r') as f:\n    x", "path, 'r'"),
        ("open(|)", "path(a), 'r')", "path(a), 'r'"),
        ("d[|]", "k[0]]", "k[0]"),
        ("say(\"|\")", "hello\")", "hello"),
        ("f() {\n    |\n}\n", "if (a) {\n        b;\n    }\n    c;\n}\n", "if (a) {\n        b;\n    }\n    c;"),
        ("a = 1\n|\nb = 2", "b = 2", ""),
        ("for i in x:\n    print(i)\n|", "\nfor i in x:\n    print(i)\n    more()", ""),
        ("x = |", "1<|fim_pad|>2", "1"),
        ("x = |", "1<|file_sep|>other.py\n", "1"),
        ("x = |", "a\u202eb", "a"),
        ("x = |", "a\u200bb", "a"),
        ("x = |", "'é – 漢 😀'", "'é – 漢 😀'"),
        ("x = |", "   \n  \n", ""),
        ("x = |", "1\r\ny = 2", "1\ny = 2"),
    ],
)
def test_what_is_shown_of_an_answer(text, answer, shown):
    assert tidy(answer, _place(text)) == shown


def test_a_long_answer_is_cut():
    assert tidy("\n".join(f"a{n}" for n in range(50)), _place("x\n|")).count("\n") == 11


@pytest.mark.parametrize(
    "path, may",
    [
        ("src/a.py", True), ("environment.yml", True), ("tokenizer.py", True), (".env", False), ("a/.env.local", False), ("keys/server.pem", False),
        ("my_secrets.toml", False), ("id_rsa", False), ("secrets/server.txt", False), ("infra/prod.tfvars", False), ("home/.AWS/config", False), ("api_token.txt", False),
    ],
)
def test_a_file_with_passwords_is_not_sent(tmp_path, path, may):
    assert may_be_sent(tmp_path, path) == may


def test_nor_one_that_a_link_leads_to(tmp_path):
    (tmp_path / ".env").write_text("KEY=1")
    (tmp_path / "notes.txt").symlink_to(tmp_path / ".env")
    assert not may_be_sent(tmp_path, "notes.txt")


def test_the_code_above_comes_first():
    assert _place("x = |\n").under("import a\n") == Place("import a\n\nx = ", "\n")
    assert _place("x|").under("  ") == Place("x", "") and len(_place("x|").under("a" * 9000).before) == 8000


def test_a_server_is_named_by_the_user():
    assert Server.of({}) is None and Server.of({"model": "m"}) is None
    assert Server.of({"url": " http://a:1/v1/ ", "model": "m"}) == Server("http://a:1/v1", "m")


class _Fake(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self._say(self.server.known.get(self.path))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.asked.append((self.path, body, self.headers.get("Authorization")))
        self.server.waits.wait(5)
        self._say(self.server.known.get(self.path))

    def _say(self, answer):
        status, answer = answer if isinstance(answer, tuple) else (200 if answer else 404, answer or {})
        body = json.dumps(answer).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # nobody waits for it

    def log_message(self, *_args):
        pass


@pytest.fixture
def server():
    fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
    fake.known, fake.asked, fake.waits = {}, [], threading.Event()
    fake.waits.set()
    fake.url = f"http://127.0.0.1:{fake.server_port}/v1"
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    yield fake
    fake.waits.set()
    fake.shutdown()
    fake.server_close()


@pytest.fixture
def suggester():
    made = Suggester({"MY_KEY": "k"})
    yield made
    made.close()


PLACE = _place("x = |\n")
_CHOICE = {"choices": [{"text": "1 + 2"}]}


def test_llama_cpp_is_asked_in_its_own_way(server, suggester):
    server.known = {"/props": {"a": 1}, "/v1/models": {"data": [{"id": "m.gguf"}]}, "/infill": {"content": "1 + 2"}}
    assert suggester.ask(Server(server.url), PLACE).result(5) == "1 + 2"
    ((path, asked, key),) = server.asked
    assert (path, asked["input_prefix"], asked["input_suffix"], asked["model"], key) == ("/infill", "x = ", "\n", "m.gguf", None)


def test_ollama_is_given_what_follows(server, suggester):
    server.known = {"/api/version": {"version": "1"}, "/v1/completions": _CHOICE}
    assert suggester.ask(Server(server.url, "qwen2.5-coder"), PLACE).result(5) == "1 + 2"
    assert (server.asked[0][1]["prompt"], server.asked[0][1]["suffix"]) == ("x = ", "\n")


def test_another_server_gets_the_marks_its_model_knows_and_the_key(server, suggester):
    server.known = {"/v1/completions": _CHOICE}
    assert suggester.ask(Server(server.url, "Qwen3-Coder", "MY_KEY"), _place("a{after}|b")).result(5) == "1 + 2"
    ((_path, asked, key),) = server.asked
    assert asked["prompt"] == "<|fim_prefix|>a{after}<|fim_suffix|>b<|fim_middle|>" and "suffix" not in asked and key == "Bearer k"


def test_what_may_not_be_sent_is_not(server, suggester):
    server.known = {"/v1/completions": _CHOICE}
    assert suggester.ask(Server(server.url, "other"), PLACE, lambda: False).result(5) == "" and not server.asked


def test_what_goes_wrong_is_said(server, suggester):
    server.known = {"/v1/completions": (400, {"error": {"message": "suffix is not\nsupported"}})}
    with pytest.raises(NoAnswer, match="answered 400 Bad Request: suffix is not supported"):
        suggester.ask(Server(server.url, "other"), PLACE).result(5)
    with pytest.raises(NoAnswer, match="NO_KEY is not set"):
        suggester.ask(Server(server.url, "other", "NO_KEY"), PLACE).result(5)
    with pytest.raises(NoAnswer, match="does not answer"):
        suggester.ask(Server("http://127.0.0.1:1/v1", "other"), PLACE).result(20)  # Windows tries for seconds
    with pytest.raises(NoAnswer, match="begins with http"):
        suggester.ask(Server("file:///etc/passwd", "other"), PLACE).result(5)


@pytest.mark.parametrize("listed", [{"a": 1}, ["m"], [{}]])
def test_a_server_that_names_no_model_says_so(server, suggester, listed):
    server.known = {"/v1/models": {"data": listed}}
    with pytest.raises(NoAnswer, match="has no model"):
        suggester.ask(Server(server.url), PLACE).result(5)


def test_a_redirection_is_not_followed(server, suggester):
    server.known = {"/v1/completions": (302, {"error": "elsewhere"})}
    with pytest.raises(NoAnswer, match="302"):
        suggester.ask(Server(server.url, "other"), PLACE).result(5)


def test_a_newer_question_ends_the_one_before(server, suggester):
    server.known = {"/v1/completions": _CHOICE}
    assert suggester.ask(Server(server.url, "other"), PLACE).result(5) == "1 + 2"
    server.waits.clear()
    first = suggester.ask(Server(server.url, "other"), PLACE)
    while len(server.asked) < 2:
        pass
    second = suggester.ask(Server(server.url, "other"), PLACE)
    assert first.result(2) == ""
    server.waits.set()
    assert second.result(5) == "1 + 2"
