"""Sending a request: what goes out, what comes back, and every way it can stop."""

import json
import socket
import threading
import time

import pytest
from fake_requests import Web

from candide.core.http_file import HttpError
from candide.core.http_send import MOST_ANSWER, Answer, Sending, Sent, shown_body, size_of


def _ran(sending: Sending):
    """What it gave, or the error it raised: from another thread."""
    try:
        return sending.run()
    except Exception as error:
        return error


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_a_get_answers_with_its_status_its_headers_and_its_body():
    with Web() as web:
        answer = Sending(Sent("GET", f"{web.url}/missions", (), b"")).run()

    assert (answer.status, answer.reason) == (200, "OK")
    assert answer.body == b'{"missions": [{"name": "a"}]}'
    assert ("Content-Type", "application/json; charset=utf-8") in answer.headers
    assert answer.address == f"{web.url}/missions"
    assert not answer.cut and 0 <= answer.seconds < 60


def test_a_post_sends_its_body_and_the_headers_it_was_given():
    with Web() as web:
        answer = Sending(Sent("POST", f"{web.url}/echo", (("Content-Type", "application/json"),), b'{"a": 1}')).run()
        asked = web.last()

    assert (asked.method, asked.body) == ("POST", b'{"a": 1}')
    assert asked.headers["content-type"] == "application/json"
    assert asked.headers["user-agent"] == "Candide"
    assert asked.headers["accept"] == "*/*"
    assert json.loads(answer.body) == {"method": "POST"}


def test_a_header_of_the_file_is_sent_as_it_is_written_and_a_length_is_left_to_the_client():
    with Web() as web:
        sent = Sent("POST", f"{web.url}/echo", (("Content-Length", "99"), ("Host", "example.com"), ("X-Own", "1")), b"four")
        Sending(sent).run()
        asked = web.last()

    assert asked.headers["content-length"] == "4"
    assert asked.headers["host"] == "example.com"
    assert asked.headers["x-own"] == "1"


def test_a_404_is_an_answer_as_another_one():
    with Web() as web:
        answer = Sending(Sent("GET", f"{web.url}/missing", (), b"")).run()

    assert (answer.status, answer.reason, answer.body) == (404, "Not Found", b"no such mission")


def test_a_302_of_a_post_is_followed_as_a_get_without_its_body_nor_its_type():
    with Web() as web:
        answer = Sending(Sent("POST", f"{web.url}/moved", (("Content-Type", "application/json"),), b'{"a": 1}')).run()
        asked = web.asked

    assert [each.method for each in asked] == ["POST", "GET"]
    assert asked[1].path == "/echo" and asked[1].body == b""
    assert "content-type" not in asked[1].headers
    assert answer.address == f"{web.url}/echo"


def test_a_307_keeps_the_method_and_the_body():
    with Web() as web:
        answer = Sending(Sent("POST", f"{web.url}/kept", (("Content-Type", "application/json"),), b'{"a": 1}')).run()
        asked = web.asked

    assert [each.method for each in asked] == ["POST", "POST"]
    assert asked[1].body == b'{"a": 1}'
    assert json.loads(answer.body) == {"method": "POST"}


def test_a_redirect_to_another_server_does_not_carry_what_proves_who_asked():
    with Web() as first, Web() as second:
        first.away = second.url
        sent = Sent("GET", f"{first.url}/to-other", (("Authorization", "Bearer secret"), ("Cookie", "a=1"), ("X-Api-Key", "k"), ("Accept", "text/*")), b"")
        answer = Sending(sent).run()
        asked = second.last()

    assert first.last().headers["authorization"] == "Bearer secret"
    assert asked.path == "/echo"
    assert not {"authorization", "cookie", "x-api-key"} & asked.headers.keys() and asked.headers["accept"] == "text/*"
    assert answer.address == f"{second.url}/echo"


def test_a_body_is_not_sent_to_a_server_that_the_first_one_names():
    with Web() as first, Web() as second:
        first.away = second.url
        answer = Sending(Sent("PUT", f"{first.url}/kept-away", (), b"mine")).run()
    assert answer.status == 307 and not second.asked


def test_a_loop_of_redirects_stops():
    with Web() as web, pytest.raises(HttpError, match="redirect"):
        Sending(Sent("GET", f"{web.url}/loop", (), b"")).run()


def test_a_gzipped_answer_is_undone():
    with Web() as web:
        answer = Sending(Sent("GET", f"{web.url}/gzip", (), b"")).run()

    assert answer.body == b'{"ok": true}'


def test_a_gzip_that_unfolds_past_the_limit_stays_under_it():
    with Web() as web:
        answer = Sending(Sent("GET", f"{web.url}/bomb", (), b"")).run()

    assert answer.cut and len(answer.body) == MOST_ANSWER


def test_an_answer_longer_than_the_limit_is_cut():
    with Web() as web:
        answer = Sending(Sent("GET", f"{web.url}/long", (), b"")).run()

    assert answer.cut and len(answer.body) == MOST_ANSWER


def test_a_stop_while_the_server_waits_ends_quickly():
    with Web() as web:
        sending = Sending(Sent("GET", f"{web.url}/slow", (), b""))
        done: list = []
        thread = threading.Thread(target=lambda: done.append(_ran(sending)), daemon=True)
        thread.start()
        time.sleep(0.3)
        started = time.monotonic()
        sending.stop()
        thread.join(2)

        assert not thread.is_alive()
        assert time.monotonic() - started < 2
    assert isinstance(done[0], HttpError) and str(done[0]) == "stopped"


def test_a_server_that_is_not_there_says_so():
    with pytest.raises(HttpError, match="does not answer"):
        Sending(Sent("GET", f"http://127.0.0.1:{_free_port()}/x", (), b"")).run()


def test_an_address_that_is_not_one_of_the_web_is_refused():
    with pytest.raises(HttpError, match="http:// or https://"):
        Sending(Sent("GET", "file:///etc/passwd", (), b"")).run()
    with pytest.raises(HttpError, match="http:// or https://"):
        Sending(Sent("GET", "http:///no/host", (), b"")).run()


def test_a_header_that_holds_a_new_line_is_refused():
    with Web() as web, pytest.raises(HttpError):
        Sending(Sent("GET", f"{web.url}/echo", (("X-Thing", "one\r\nTwo: 2"),), b"")).run()


def test_an_address_without_a_scheme_is_asked_as_http():
    with Web() as web:
        answer = Sending(Sent("GET", f"{web.url.removeprefix('http://')}/missions", (), b"")).run()

    assert answer.status == 200
    assert answer.address == f"{web.url}/missions"


def test_a_space_and_what_is_not_ascii_in_the_path_are_encoded_and_what_is_encoded_stays():
    with Web() as web:
        Sending(Sent("GET", f"{web.url}/caf\u00e9 au lait%20x?q=a b", (), b"")).run()

    assert web.last().path == "/caf%C3%A9%20au%20lait%20x?q=a%20b"


def test_json_is_written_again_with_an_indent_of_two():
    answer = Answer(200, "OK", (("Content-Type", "application/json"),), b'{"a":1,"b":[1,2]}', 0.1, "http://x", False)

    assert shown_body(answer) == ('{\n  "a": 1,\n  "b": [\n    1,\n    2\n  ]\n}', "json")


def test_the_language_of_the_text_is_the_one_of_its_type():
    kinds = {
        "text/html": "html",
        "application/xml": "xml",
        "text/css": "css",
        "text/javascript": "javascript",
        "text/markdown": "markdown",
        "text/plain": "",
    }

    for kind, language in kinds.items():
        answer = Answer(200, "OK", (("Content-Type", kind),), b"one", 0.1, "http://x", False)
        assert shown_body(answer)[1] == language, kind


def test_a_charset_that_is_not_utf8_is_read():
    answer = Answer(200, "OK", (("Content-Type", "text/plain; charset=latin-1"),), "caf\u00e9".encode("latin-1"), 0.1, "http://x", False)

    assert shown_body(answer)[0] == "caf\u00e9"


def test_bytes_that_are_not_text_say_what_they_are():
    answer = Answer(200, "OK", (("Content-Type", "image/png"),), b"\x89PNG" + bytes(1004), 0.1, "http://x", False)

    assert shown_body(answer) == ("1.0 KB of image/png", "")


def test_a_text_longer_than_two_megabytes_is_cut_and_says_so_on_its_last_line():
    answer = Answer(200, "OK", (("Content-Type", "text/plain"),), b"y" * 3_000_000, 0.1, "http://x", False)

    text, language = shown_body(answer)
    assert text.splitlines()[-1] == "\u2026 cut" and len(text) < 2_001_000 and language == ""


def test_the_size_of_an_answer_is_said_as_one_reads_it():
    assert (size_of(12), size_of(1200), size_of(1_200_000)) == ("12 bytes", "1.2 KB", "1.2 MB")


def test_a_request_stopped_while_it_connects_is_not_sent(monkeypatch):
    import http.client

    with Web() as web:
        sending = Sending(Sent("POST", f"{web.url}/echo", (), b"{}"))
        real = http.client.HTTPConnection.connect
        monkeypatch.setattr(http.client.HTTPConnection, "connect", lambda connection: (sending.stop(), real(connection)))
        with pytest.raises(HttpError, match="stopped"):
            sending.run()
        assert not web.asked


def test_a_server_that_is_not_there_is_named_without_the_password():
    port = _free_port()
    with pytest.raises(HttpError) as said:
        Sending(Sent("GET", f"http://me:hidden@127.0.0.1:{port}/x")).run()
    assert str(said.value).startswith(f"127.0.0.1:{port} does not answer")


def test_the_name_and_password_of_the_address_or_of_the_header_are_sent_encoded():
    with Web() as web:
        there = web.url.removeprefix("http://")
        answer = Sending(Sent("GET", f"http://me:p%40ss@{there}/echo")).run()
        assert web.last().headers["authorization"] == "Basic bWU6cEBzcw==" and "p%40ss" not in answer.address
        for written in ("Basic me p@ss", "Basic me:p@ss", "Basic bWU6cEBzcw=="):
            Sending(Sent("GET", f"{web.url}/echo", (("Authorization", written),))).run()
            assert web.last().headers["authorization"] == "Basic bWU6cEBzcw=="


def test_a_get_keeps_its_body_and_a_header_written_twice_is_sent_twice(monkeypatch):
    with Web() as web:
        Sending(Sent("GET", f"{web.url}/echo", (("Accept-Encoding", "gzip, deflate, br"), ("X-A", "1"), ("X-A", "2")), b"{}")).run()
        assert web.last().body == b"{}" and web.last().headers["accept-encoding"] == "gzip, deflate"
        assert web.last().all("X-A") == ["1", "2"]


def test_a_path_alone_goes_to_the_host_of_the_headers():
    with Web() as web:
        there = web.url.removeprefix("http://")
        assert Sending(Sent("GET", "/missions", (("Host", there),))).run().address == f"{web.url}/missions"


def test_an_address_that_cannot_be_read_is_said():
    for address in ("http://a:b/", "http://[1/", "http://me:hidden@x:99999/"):
        with pytest.raises(HttpError, match="is not an address") as said:
            Sending(Sent("GET", address)).run()
        assert "hidden" not in str(said.value)


def test_json_is_shown_with_the_words_that_came():
    said = lambda body: shown_body(Answer(200, "OK", (("Content-Type", "application/json"),), body, 0.1, "http://x", False))[0]
    assert said(b'{"a":1.10,"a":1e400,"b":{},"c":[ ],"d":"x, {y}: \\"z\\""}') == '{\n  "a": 1.10,\n  "a": 1e400,\n  "b": {},\n  "c": [],\n  "d": "x, {y}: \\"z\\""\n}'
    assert said(b'[{"a": 1}, {"b": null}]') == '[\n  {\n    "a": 1\n  },\n  {\n    "b": null\n  }\n]'


def test_deep_json_does_not_grow_without_end():
    deep = b"[" + b",".join([b"[" * 400 + b"]" * 400] * 2000) + b"]"
    started = time.monotonic()
    assert len(shown_body(Answer(200, "OK", (), deep, 0.1, "http://x", False))[0]) <= 2_000_000
    assert time.monotonic() - started < 5
