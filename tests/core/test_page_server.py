"""Serving a page of the project to the browser: what an address names, what was served, and what the page is told of it."""

import http.client
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time

import pytest

from candide.core.page_server import Served, Serving, address_of, file_of, for_the_browser, roots_of

# What the page says, its own files being in its own folder: `/css/site.css` is `site/css/site.css`.
ADDRESSES = [
    ("/site/page.html", "site/page.html"),
    ("site/page.html", "site/page.html"),
    ("/site/page.html?v=2", "site/page.html"),
    ("/site/page.html#top", "site/page.html"),
    ("/site/index%2Ehtml", "site/index.html"),
    ("/site/site.css", None),
    ("/css/site.css", "site/css/site.css"),
    ("/js/app.js", "site/js/app.js"),
    ("/site/", "site/index.html"),
    ("/site", "site/index.html"),
    ("/", "index.html"),
    # nothing that may lead out of the project, nor to what is hidden in it
    ("/../secret.txt", None),
    ("/site/../../outside.txt", None),
    ("/site/%2e%2e/%2e%2e/outside.txt", None),
    ("/site/..%5c..%5coutside.txt", None),
    ("/.env", None),
    ("/site/.env", None),
    ("/.git/config", None),
    ("/C:/Windows/win.ini", None),
    ("/site/a\x00b.css", None),
    # and nothing that is not there: a folder is never listed
    ("/nothing.html", None),
    ("/site/nothing/", None),
    ("/empty", None),
    ("/empty/", None),
]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "site/css").mkdir(parents=True)
    (root / "site/js").mkdir()
    (root / "empty").mkdir()
    (root / "index.html").write_text("<html><body>the project</body></html>")
    (root / "site/index.html").write_text("<html><body>the site</body></html>")
    (root / "site/page.html").write_text("<html><body><p>hello</p></body></html>")
    (root / "site/css/site.css").write_text("body { color: red }")
    (root / "site/js/app.js").write_text("console.log(1)\n")
    (root / "site/js/mod.mjs").write_text("export {};\n")
    (root / "site/data.json").write_text("{}\n")
    (root / "site/prog.wasm").write_bytes(b"\0asm")
    (root / "site/notes.unknown").write_text("x")
    (root / "empty/only.txt").write_text("")
    (root / ".env").write_text("SECRET=1")
    (root / ".git").mkdir()
    (root / ".git/config").write_text("")
    (root / "secret.txt").write_text("the project's own")
    (tmp_path / "outside.txt").write_text("somebody else's")
    return root


@pytest.fixture
def served(project):
    server = Serving(roots_of(project, "site/index.html"), Served(), wait=0.3)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _ask(server, address, method="GET", headers=None):
    """What the server answers an address, as a browser of this computer would be told it."""
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=20)
    try:
        connection.request(method, address, headers={**_kept(server), **(headers or {})})
        answer = connection.getresponse()
        return answer.status, dict(answer.getheaders()), answer.read()
    finally:
        connection.close()


def _kept(server):
    """The cookie a browser that was let in sends."""
    return {"Cookie": f"other=1; candide-{server.port}={server.keys.lasting}"}


def _since(body):
    """The number the page asks with: what it was served with."""
    return int(re.search(rb"since = (\d+)", body)[1])


@pytest.mark.parametrize("address, found", ADDRESSES)
def test_an_address_names_a_file_of_the_project_or_nothing(project, address, found):
    roots = roots_of(project, "site/index.html")
    assert file_of(roots, address) == (None if found is None else project.resolve() / found)


def test_the_page_s_own_folder_is_looked_in_after_the_project_s(project):
    """A page often says `/css/site.css` and means its own site: the project's css comes first."""
    (project / "css").mkdir()
    (project / "css/site.css").write_text("the project's")
    assert file_of(roots_of(project, "site/index.html"), "/css/site.css") == project.resolve() / "css/site.css"


def test_a_page_at_the_root_of_the_project_has_only_it_to_look_in(project):
    assert roots_of(project, "index.html") == [project.resolve()]


def test_a_link_that_leads_out_of_the_project_is_nobody_s(project, tmp_path):
    if os.name == "nt":
        pytest.skip("a link of Windows needs a right no test can be sure of")
    (project / "site/link.css").symlink_to(tmp_path / "outside.txt")
    assert file_of(roots_of(project, "site/index.html"), "/link.css") is None


def test_a_file_changed_before_the_first_question_is_not_missed(tmp_path):
    page, served = tmp_path / "page.html", Served()
    page.write_text("<p>one")
    given = served.add(page)
    page.write_text("<p>one and more")
    assert served.changed_since(given, 0) is True


def test_nothing_changed_is_not_told(tmp_path):
    page, served = tmp_path / "page.html", Served()
    page.write_text("<p>one")
    given = served.add(page)
    assert served.changed_since(given, 0) is False


def test_a_file_gone_for_a_moment_counts_once_it_is_back(tmp_path):
    page, served = tmp_path / "page.html", Served()
    page.write_text("<p>one")
    given = served.add(page)
    page.unlink()
    assert served.changed_since(given, 0.1) is False
    page.write_text("<p>one")
    assert served.changed_since(given, 0.1) is True


def test_every_page_of_a_change_asked_with_its_own_number_is_told(tmp_path):
    page, one, two, served = tmp_path / "page.html", tmp_path / "one.js", tmp_path / "two.css", Served()
    for path in (page, one, two):
        path.write_text("x")
    first, second = served.add(page), served.add(one)
    served.add(two)
    assert first == second
    one.write_text("xx")
    assert served.changed_since(first, 0) is True
    assert served.changed_since(second, 0) is True


def test_the_page_is_served_with_the_script_that_reloads_it(served):
    status, headers, body = _ask(served, "/site/page.html")
    assert status == 200
    assert b"<p>hello</p>" in body
    assert b"/.candide/changed?since=" in body
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert headers["Content-Length"] == str(len(body))
    assert headers["Cache-Control"] == "no-store"
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_the_script_goes_before_the_last_body_when_there_is_one(served):
    body = _ask(served, "/site/page.html")[2]
    assert body[: body.index(b"<script>")].endswith(b"<p>hello</p>")
    assert body.index(b"</script>") < body.index(b"</body>")


def test_a_page_without_an_end_of_body_gets_the_script_at_its_end(served, project):
    (project / "site/bare.htm").write_text("<p>bare")
    body = _ask(served, "/site/bare.htm")[2]
    assert body.startswith(b"<p>bare")
    assert body.rindex(b"</script>") > body.rindex(b"<p>bare")


def test_a_page_in_capitals_and_bytes_that_are_no_text_are_kept_as_they_are(served, project):
    (project / "site/odd.html").write_bytes(b"\xff\xfe<html><BODY><p>caf\xc3\xa9</p></BODY></html>")
    status, _, body = _ask(served, "/site/odd.html")
    assert status == 200
    assert body.startswith(b"\xff\xfe<html><BODY><p>caf\xc3\xa9</p>")
    assert body.index(b"</script>") < body.rindex(b"</BODY>")
    assert body.endswith(b"</BODY></html>")


def test_what_the_file_is_is_said_as_the_browser_needs_it(served):
    read = {
        address: _ask(served, address)[1]["Content-Type"]
        for address in (
            "/site/js/app.js",
            "/site/js/mod.mjs",
            "/site/data.json",
            "/site/prog.wasm",
            "/site/notes.unknown",
            "/site/css/site.css",
        )
    }
    assert read == {
        "/site/js/app.js": "text/javascript; charset=utf-8",
        "/site/js/mod.mjs": "text/javascript; charset=utf-8",
        "/site/data.json": "application/json; charset=utf-8",
        "/site/prog.wasm": "application/wasm",
        "/site/notes.unknown": "application/octet-stream",
        "/site/css/site.css": "text/css; charset=utf-8",
    }


def test_a_file_that_is_no_page_is_sent_as_it_is(served):
    status, headers, body = _ask(served, "/site/css/site.css")
    assert (status, body) == (200, b"body { color: red }")
    assert headers["Content-Length"] == str(len(body))


def test_only_the_head_of_a_file_is_sent_when_it_is_asked(served, project):
    status, headers, body = _ask(served, "/site/css/site.css", method="HEAD")
    assert (status, body) == (200, b"")
    assert headers["Content-Length"] == str((project / "site/css/site.css").stat().st_size)


def test_a_hidden_file_is_never_served(served):
    assert _ask(served, "/.env")[0] == 404
    assert _ask(served, "/.git/config")[0] == 404


def test_no_address_leads_out_of_the_project(served):
    for address in ("/../outside.txt", "/site/../../outside.txt", "/site/%2e%2e/%2e%2e/outside.txt", "/site/..%5c..%5coutside.txt"):
        assert _ask(served, address)[0] == 404


def test_a_name_of_a_web_site_may_not_read_the_project(served):
    port = served.server_address[1]
    assert _ask(served, "/site/page.html", headers={"Host": "theirs.example"})[0] == 403
    assert _ask(served, "/site/page.html", headers={"Host": f"localhost:{port}"})[0] == 200


def test_only_a_get_or_a_head_is_answered(served):
    assert _ask(served, "/site/page.html", method="POST")[0] in (405, 501)


def test_a_folder_asked_without_its_last_slash_is_sent_to_it(served):
    status, headers, body = _ask(served, "/site")
    assert (status, headers["Location"]) == (301, "/site/")
    assert _ask(served, "/site/")[0] == 200


def test_a_folder_with_a_blank_in_its_name_keeps_what_was_asked(served, project):
    (project / "my site").mkdir()
    (project / "my site/index.html").write_text("<body>mine</body>")
    assert _ask(served, "/my%20site?v=1")[1]["Location"] == "/my%20site/?v=1"
    assert _ask(served, "//my%20site")[1]["Location"] == "/my%20site/"  # never "//name", which is another web site
    assert _ask(served, "/site/page.html/")[0] == 404


def test_a_browser_that_leaves_before_the_answer_says_nothing(served, project, capfd):
    (project / "large.bin").write_bytes(bytes(20_000_000))
    with socket.create_connection(("127.0.0.1", served.port)) as leaving:
        leaving.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        leaving.sendall(f"GET /large.bin HTTP/1.1\r\nHost: 127.0.0.1:{served.port}\r\nCookie: {_kept(served)['Cookie']}\r\n\r\n".encode())
        leaving.recv(10)
    time.sleep(0.5)
    assert _ask(served, "/site/page.html")[0] == 200
    said = capfd.readouterr()
    assert said.out + said.err == ""


def test_a_folder_with_no_page_of_its_own_is_nowhere(served):
    assert _ask(served, "/empty")[0] == 404
    assert _ask(served, "/empty/")[0] == 404


def test_a_change_made_before_the_first_question_is_told(served, project):
    since = _since(_ask(served, "/site/page.html")[2])
    _ask(served, "/site/css/site.css")
    (project / "site/css/site.css").write_text("body { color: blue }")
    assert _ask(served, f"/.candide/changed?since={since}")[0] == 200


def test_nothing_changed_is_answered_at_the_end_of_the_wait(served):
    since = _since(_ask(served, "/site/page.html")[2])
    assert _ask(served, f"/.candide/changed?since={since}")[0] == 204


def test_each_page_open_is_told_of_one_change(served, project):
    first = _since(_ask(served, "/site/page.html")[2])
    second = _since(_ask(served, "/site/index.html")[2])
    _ask(served, "/site/js/app.js")
    (project / "site/js/app.js").write_text("console.log(2)\n")
    assert _ask(served, f"/.candide/changed?since={first}")[0] == 200
    assert _ask(served, f"/.candide/changed?since={second}")[0] == 200


def test_the_log_says_what_was_not_found_and_nothing_else(served, capsys):
    _ask(served, "/site/nothing.css")
    _ask(served, "/favicon.ico")
    _ask(served, "/site/page.html")
    said = capsys.readouterr().out
    assert "not found: /site/nothing.css" in said
    assert "favicon" not in said
    assert "site/page.html" not in said


def test_a_control_character_of_an_address_is_shown_escaped(served, capsys):
    with socket.create_connection(("127.0.0.1", served.port)) as raw:  # no client of ours sends one
        raw.sendall(f"GET /site/a\x01b.css HTTP/1.1\r\nHost: 127.0.0.1:{served.port}\r\nCookie: {_kept(served)['Cookie']}\r\n\r\n".encode())
        assert b" 404 " in raw.recv(100)
    assert "not found: '/site/a\\x01b.css'" in capsys.readouterr().out


def test_the_address_of_a_page_is_one_of_this_computer(served):
    port = served.server_address[1]
    assert address_of("site/page.html", port, "KEY") == f"http://127.0.0.1:{port}/site/page.html?candide=KEY"
    assert address_of("my site/index.html", port, "KEY").endswith("/my%20site/index.html?candide=KEY")


def test_another_user_of_the_computer_reads_nothing(served):
    for cookie in ("", "candide=x", f"candide-{served.port}=", f"candide-{served.port}=x", f"candide-1={served.keys.lasting}", "candide-é=é"):
        for address in ("/site/page.html", "/site/css/site.css", "/.candide/changed?since=0", "/site", "/nothing", "/site/page.html?candide=x"):
            status, headers, body = _ask(served, address, headers={"Cookie": cookie.encode()})
            assert status == 403 and b"hello" not in body and served.keys.lasting not in str(headers)


@pytest.mark.parametrize(
    "address, there",
    [
        ("/site/page.html?candide=KEY", "/site/page.html"),
        ("/my%20site/a.html?v=1&candide=KEY&w=", "/my%20site/a.html?v=1&w="),
        ("//theirs.example/a?candide=KEY", "/theirs.example/a"),
    ],
)
def test_an_address_with_the_key_lets_the_browser_in(served, address, there):
    status, headers, _body = _ask(served, address.replace("KEY", served.keys.lasting), headers={"Cookie": ""})
    assert (status, headers["Location"]) == (303, there)
    assert headers["Set-Cookie"] == f"candide-{served.port}={served.keys.lasting}; Path=/; HttpOnly; SameSite=Lax"


def test_the_key_a_browser_is_started_with_is_good_once(served):
    """Every user of the computer can read the arguments of a program."""
    key = served.keys.once()
    assert [_ask(served, f"/site/page.html?candide={key}", headers={"Cookie": ""})[0] for _ in range(2)] == [303, 403]
    assert key != served.keys.lasting


def test_files_that_are_still_being_written_are_told_once_they_are_not(served, project):
    since = _since(_ask(served, "/site/page.html")[2])
    _ask(served, "/site/js/app.js")
    served.wait = 20
    ended = []

    def build():
        for each in range(10):
            (project / "site/js/app.js").write_text("//" + "x" * each)
            time.sleep(0.1)
        ended.append(time.monotonic())

    writing = threading.Thread(target=build)
    writing.start()
    assert _ask(served, f"/.candide/changed?since={since}")[0] == 200
    assert ended and time.monotonic() > ended[0]
    writing.join()


def test_a_file_that_never_stops_changing_is_told_at_the_end_of_the_wait(served, project):
    since = _since(_ask(served, "/site/page.html")[2])
    _ask(served, "/site/js/app.js")
    served.wait = 1
    stop, asked = threading.Event(), time.monotonic()

    def write():
        with (project / "site/js/app.js").open("a") as log:
            while not stop.wait(0.02):
                log.write("x")
                log.flush()

    writing = threading.Thread(target=write)
    writing.start()
    assert _ask(served, f"/.candide/changed?since={since}")[0] == 200
    assert time.monotonic() - asked >= 1
    stop.set()
    writing.join()


@pytest.mark.parametrize("since", ["%C2%B2", "9" * 5000, "-1", "x"])
def test_a_number_that_is_none_is_no_mistake_of_the_server(served, since, capfd):
    assert _ask(served, f"/.candide/changed?since={since}")[0] in (200, 204)
    said = capfd.readouterr()
    assert said.out + said.err == ""


@pytest.mark.parametrize("address", ["/nothing", "/.env"])
def test_a_head_never_has_a_body(served, address):
    with socket.create_connection(("127.0.0.1", served.port)) as raw:
        raw.sendall(f"HEAD {address} HTTP/1.0\r\nHost: 127.0.0.1:{served.port}\r\nCookie: {_kept(served)['Cookie']}\r\n\r\n".encode())
        assert b"".join(iter(lambda: raw.recv(1000), b"")).endswith(b"\r\n\r\n")


def test_a_page_is_no_longer_served_once_who_served_it_was_killed(project):
    serve = f"[{sys.executable!r}, '-m', 'candide.core.page_server', {str(project)!r}, 'index.html', '--no-browser']"
    starts = f"import subprocess, time; p = subprocess.Popen({serve}, stdout=subprocess.PIPE, text=True, start_new_session=True); print(p.stdout.readline(), flush=True); time.sleep(60)"
    with subprocess.Popen([sys.executable, "-c", starts], stdout=subprocess.PIPE, text=True) as candide:
        port = int(re.search(r":(\d+)/", candide.stdout.readline())[1])
        socket.create_connection(("127.0.0.1", port)).close()
        candide.kill()
    give_up = time.monotonic() + 20
    while time.monotonic() < give_up:
        try:
            socket.create_connection(("127.0.0.1", port)).close()
        except OSError:
            return
        time.sleep(0.1)
    raise AssertionError("still served")


def test_a_file_no_page_asked_for_shows_nothing_again(served, project):
    since = _since(_ask(served, "/site/page.html")[2])
    (project / "site/js/app.js").write_text("console.log(2)\n")
    assert _ask(served, f"/.candide/changed?since={since}")[0] == 204


def test_the_browser_is_never_started_with_the_lasting_key(project):
    server = Serving(roots_of(project, "index.html"), Served())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        address = address_of("index.html", server.port, server.keys.lasting)
        given = for_the_browser(address)
        key = given.partition("?candide=")[2]
        assert given.startswith(f"http://127.0.0.1:{server.port}/index.html?candide=") and server.keys.lasting not in given
        assert server.keys.opens(key) and not server.keys.opens(key)
        for other in (address.replace(server.keys.lasting, "x" * 43), "https://a.org/?candide=" + "x" * 43, "http://127.0.0.1:1/?candide=" + "x" * 43, "http://127.0.0.1:x/?candide=" + "x" * 43, "http://[a/?candide=b"):
            assert for_the_browser(other) == other
    finally:
        server.shutdown()
        server.server_close()
