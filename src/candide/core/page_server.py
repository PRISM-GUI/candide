"""Serving the project's files to a browser of this computer, for the page that Run File opens, and telling that page when a file
it was served with changes: it shows itself again then."""

from __future__ import annotations

import hmac
import http.client
import http.server
import mimetypes
import os
import pathlib
import re
import secrets
import shutil
import socketserver
import sys
import threading
import time
import urllib.parse
import webbrowser
from collections.abc import Sequence

import psutil

from candide.core.files import is_own_file

_INDEX = "index.html"
_CHANGED = "/.candide/changed"
_ONCE = "/.candide/once"  # gives who has the lasting key one that lets in once
_A_KEY = re.compile(r"[\w-]{20,100}", re.ASCII)
_NO_BROWSER = "--no-browser"
_KEY = "candide"  # what an address gives to be let in, once: the browser keeps it as a cookie
_WAIT = 20.0  # seconds a page's question waits for a change: few answers, and no loop that keeps the browser busy
_LOOK = 0.2  # seconds between two looks at the files
_NUMBER = re.compile(r"[0-9]{1,9}")
_GONE = (-1, -1)  # what a file that is not there is
_UNSAFE = ("\\", ":", "\0")  # in what a page asks for: a separator of Windows, a drive, the end of a name
_NOT_HERE = "Only this computer may read the project."
_NO_KEY = "Open the address that the Run panel of Candide shows."
_MISSING = "There is no such file in the project."

_TYPES = mimetypes.MimeTypes(filenames=())  # never the system's table: on Windows the registry may say anything
_TYPES.add_type("text/javascript", ".js")
_TYPES.add_type("text/javascript", ".mjs")
_TYPES.add_type("application/wasm", ".wasm")
_TYPES.add_type("application/json", ".json")
_TEXT = ("text/javascript", "application/json")  # besides those of text, that a browser reads as UTF-8

_SCRIPT = b"""<script>
(function () {
  var since = NUMBER, failures = 0;
  function again() {
    failures += 1;
    if (failures < 5) { setTimeout(ask, 1000); }
  }
  function ask() {
    fetch("CHANGED?since=" + since, {cache: "no-store"}).then(function (answer) {
      if (answer.status === 200) { location.reload(); return; }
      if (answer.status === 204) { failures = 0; setTimeout(ask, 0); return; }
      again();
    }).catch(again);
  }
  ask();
})();
</script>
"""


def type_of(path: pathlib.Path) -> str:
    """What a file is, for the browser."""
    kind = _TYPES.guess_type(path.name)[0] or "application/octet-stream"
    return f"{kind}; charset=utf-8" if kind.startswith("text/") or kind in _TEXT else kind


def address_of(page: str, port: int, key: str) -> str:
    """Where the page answers, as the browser is given it, with what lets it in."""
    return f"http://127.0.0.1:{port}/{urllib.parse.quote(page)}?{_KEY}={key}"


def for_the_browser(address: str) -> str:
    """The address the Run panel shows, with a key that lets in once in place of the lasting one: every user of the computer can read
    what a browser is started with. Any other address as it is."""
    try:
        parts = urllib.parse.urlsplit(address)
    except ValueError:
        return address
    query = urllib.parse.parse_qsl(parts.query)
    lasting = dict(query).get(_KEY, "")
    if parts.scheme != "http" or parts.hostname != "127.0.0.1" or not _A_KEY.fullmatch(lasting):
        return address
    try:
        line = http.client.HTTPConnection(parts.hostname, parts.port, timeout=2)
        line.request("GET", _ONCE, headers={"Cookie": f"{_cookie_of(parts.port)}={lasting}"})
        once = line.getresponse().read(200).decode("ascii", "replace")
        line.close()
    except (OSError, http.client.HTTPException, ValueError):
        return address
    if not _A_KEY.fullmatch(once):
        return address
    return parts._replace(query=urllib.parse.urlencode([(name, once if name == _KEY else value) for name, value in query])).geturl()


def _cookie_of(port: int | None) -> str:
    return f"{_KEY}-{port}"  # a browser gives the cookies of 127.0.0.1 to all of its ports


def roots_of(root: pathlib.Path, page: str) -> list[pathlib.Path]:
    """Where the files a page asks for are looked for: the project's folder, then the page's own, for a page that says `/css/site.css`
    and means its own site."""
    project = pathlib.Path(root).resolve()
    folder = (project / pathlib.PurePosixPath(page).parent).resolve()
    return [project, folder] if folder != project and folder.is_relative_to(project) else [project]


def relative_of(address: str) -> str | None:
    """What an address asks for, from a root; None for one that may lead out of it, or to what is hidden in it."""
    asked = urllib.parse.unquote(address.split("#", 1)[0].split("?", 1)[0])
    relative = asked.lstrip("/")
    hidden = any(part.startswith(".") for part in relative.split("/"))
    return None if hidden or any(each in relative for each in _UNSAFE) else relative


def file_of(roots: Sequence[pathlib.Path], address: str) -> pathlib.Path | None:
    """The file an address names, below the first of `roots` that has one: a folder means its index.html, and a link that leads out
    of the project is nobody's. A folder is never listed."""
    relative = relative_of(address)
    if relative is None:
        return None
    return next(filter(None, (_below(root, relative) for root in roots)), None)


def _below(root: pathlib.Path, relative: str) -> pathlib.Path | None:
    path = root / relative
    if path.is_dir():
        path, relative = path / _INDEX, f"{relative}/{_INDEX}".lstrip("/")
    elif relative.endswith("/"):
        return None
    return path if path.is_file() and is_own_file(root, relative) else None


def stamp_of(path: pathlib.Path) -> tuple[int, int]:
    """What says a file changed: when it was last written, and its size."""
    try:
        status = path.stat()
    except OSError:
        return _GONE
    return status.st_mtime_ns, status.st_size


class Served:
    """The files the pages were served with, and how many times one of them changed since: what a page asks with the number it was
    served with. One per server, and a change is told to every page open, however long ago it was."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._files: dict[pathlib.Path, tuple[int, int]] = {}
        self._version = 0

    def add(self, path: pathlib.Path) -> int:
        """Takes a file as served, and gives the number its page asks with."""
        with self._lock:
            self._files.setdefault(path, stamp_of(path))  # the first time only: a change since then is still told
            return self._version

    def changed_since(self, before: int, seconds: float) -> bool:
        """Waits up to `seconds` for one of them to change since the number `before`; True when one did. While they are being
        written, by a build or as a log, it waits for them to rest: the page would show itself again at each of them."""
        give_up = time.monotonic() + seconds
        while True:
            with self._lock:
                moving = self._look()
                self._version += moving
                changed = self._version != before
            if changed and not moving or time.monotonic() >= give_up:
                return changed
            time.sleep(_LOOK)

    def _look(self) -> bool:
        """Whether one of them changed since it was last looked at (the lock is held)."""
        changed = False
        for path, seen in list(self._files.items()):
            now = stamp_of(path)
            if now == _GONE:
                continue  # gone for an instant while it is saved: it counts once it is back
            if now != seen:
                self._files[path], changed = now, True
        return changed


def watched(page: bytes, since: int) -> bytes:
    """The page's own bytes, with the script that asks to be served again before its last `</body>`, or at its end."""
    script = _SCRIPT.replace(b"NUMBER", str(since).encode()).replace(b"CHANGED", _CHANGED.encode())
    at = page.lower().rfind(b"</body>")
    return page + script if at < 0 else page[:at] + script + page[at:]


class Keys:
    """Who may read: this computer may have other users, who can all ask at the same address."""

    def __init__(self) -> None:
        self.lasting = secrets.token_urlsafe()
        self._once: set[str] = set()

    def once(self) -> str:
        """One for the address a browser is started with: every user of the computer can read the arguments of a program."""
        self._once.add(key := secrets.token_urlsafe())
        return key

    def opens(self, key: str) -> bool:
        """Whether an address with this key is let in; one that lets in once is spent."""
        try:
            self._once.remove(key)  # looked for and spent in one step: two may ask at the same instant
        except KeyError:
            return self.is_lasting(key)
        return True

    def is_lasting(self, key: str) -> bool:
        return hmac.compare_digest(key.encode(), self.lasting.encode())


class Serving(http.server.ThreadingHTTPServer):
    """The files of the project, for a browser of this computer and this user only."""

    daemon_threads = True
    server_bind = socketserver.TCPServer.server_bind  # HTTPServer's asks the network for this computer's name: up to 30 s on a Mac

    def __init__(self, roots: Sequence[pathlib.Path], served: Served, wait: float = _WAIT) -> None:
        self.roots, self.served, self.wait, self.keys = list(roots), served, wait, Keys()
        super().__init__(("127.0.0.1", 0), _Answer)

    def handle_error(self, request, client_address) -> None:
        """A browser leaves whenever it wants, most often while it waits for a change."""
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)

    @property
    def port(self) -> int:
        return self.server_address[1]


class _Answer(http.server.BaseHTTPRequestHandler):
    """What a page asks for: one of the project's files, or whether one of them changed."""

    server: Serving

    def do_GET(self) -> None:
        self._answer(True)

    def do_HEAD(self) -> None:
        self._answer(False)

    def log_message(self, format: str, *args) -> None:
        """Nothing: what a page asks for is nobody's business."""

    def _answer(self, body: bool) -> None:
        if not self._from_here():
            self._said(403, _NOT_HERE, body)
        elif self._let_in():
            return
        elif not self.server.keys.is_lasting(self._kept()):
            self._said(403, _NO_KEY, body)
        elif self.path == _ONCE:
            self._said(200, self.server.keys.once(), body)
        elif self.path.startswith(_CHANGED):
            self._changed(body)
        elif self._sent_to_a_folder():
            return
        elif (found := file_of(self.server.roots, self.path)) is None:
            self._not_found(body)
        else:
            self._send(found, body)

    def _from_here(self) -> bool:
        """Only this computer: a web site may not read the project through a name of its own."""
        host = (self.headers.get("Host") or "").lower()
        return host in {f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}"}

    def _let_in(self) -> bool:
        """An address with a good key: the browser keeps it, and goes to the same address without it."""
        address, _mark, query = self.path.partition("?")
        asked = urllib.parse.parse_qsl(query, keep_blank_values=True)
        if not any(name == _KEY and self.server.keys.opens(value) for name, value in asked):
            return False
        rest = urllib.parse.urlencode([(name, value) for name, value in asked if name != _KEY])
        there = "/" + urllib.parse.quote(urllib.parse.unquote(address).lstrip("/")) + (f"?{rest}" if rest else "")
        cookie = f"{self._cookie()}={self.server.keys.lasting}; Path=/; HttpOnly; SameSite=Lax"
        self._say(303, size=0, more={"Location": there, "Set-Cookie": cookie})
        return True

    def _cookie(self) -> str:
        return _cookie_of(self.server.port)

    def _kept(self) -> str:
        """The key the browser kept, "" when it has none."""
        said = (part.strip().partition("=") for part in (self.headers.get("Cookie") or "").split(";"))
        return next((value for name, _is, value in said if name == self._cookie()), "")

    def _changed(self, body: bool) -> None:
        """Whether a file changed since the number the page was served with: 200 when one did, 204 when none did in time."""
        since = next(iter(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("since", ())), "0")
        if self.server.served.changed_since(int(since) if _NUMBER.fullmatch(since) else 0, self.server.wait):
            self._said(200, "changed", body)
        else:
            self._say(204)

    def _sent_to_a_folder(self) -> bool:
        """A folder asked without its last slash: without it, the links of the page it holds would lead elsewhere."""
        address, mark, query = self.path.partition("?")
        relative = relative_of(address)
        if not relative or relative.endswith("/") or file_of(self.server.roots, f"{address}/") is None:
            return False
        self._say(301, size=0, more={"Location": f"/{urllib.parse.quote(relative)}/{mark}{query}"})
        return True

    def _send(self, path: pathlib.Path, body: bool) -> None:
        since, kind = self.server.served.add(path), type_of(path)
        if not kind.startswith("text/html"):
            self._say(200, kind, path.stat().st_size)
            if body:
                with path.open("rb") as file:
                    shutil.copyfileobj(file, self.wfile)  # a file of a project can be large: it is not read whole
            return
        data = watched(path.read_bytes(), since)  # a page's own bytes are never decoded: its encoding is the browser's business
        self._say(200, kind, len(data))
        if body:
            self.wfile.write(data)

    def _not_found(self, body: bool) -> None:
        if not self.path.endswith("/favicon.ico"):  # a browser asks for it always
            print(f"not found: {_shown(self.path)}", flush=True)
        self._said(404, _MISSING, body)

    def _say(self, status: int, kind: str = "", size: int | None = None, more: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")  # a web site may not read the answer
        self.send_header("X-Content-Type-Options", "nosniff")
        if kind:
            self.send_header("Content-Type", kind)
        if size is not None:
            self.send_header("Content-Length", str(size))
        for name, value in (more or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def _said(self, status: int, text: str, body: bool) -> None:
        data = text.encode()
        self._say(status, "text/plain; charset=utf-8", len(data))
        if body:
            self.wfile.write(data)


def _shown(address: str) -> str:
    """An address whose control characters would break a line of the log, escaped."""
    return ascii(address) if any(ord(char) < 32 or ord(char) == 127 for char in address) else address


def _end_with(parent: psutil.Process) -> None:
    """A Candide that was killed could not end this program, which would go on serving the project."""
    parent.wait()
    os._exit(0)


def main(arguments: list[str] | None = None) -> int:
    """Serves a page of a project to this computer's browser: `ROOT PAGE [--no-browser]`, PAGE counted from ROOT with "/"."""
    asked = sys.argv[1:] if arguments is None else arguments
    words = [word for word in asked if word != _NO_BROWSER]
    if len(words) != 2:
        print("usage: python -m candide.core.page_server ROOT PAGE [--no-browser]", file=sys.stderr)
        return 2
    root, page = pathlib.Path(words[0]), words[1]
    threading.Thread(target=_end_with, args=(psutil.Process(os.getppid()),), daemon=True).start()
    server = Serving(roots_of(root, page), Served())
    print(f"Serving {page} at {address_of(page, server.port, server.keys.lasting)}", flush=True)
    if _NO_BROWSER not in asked:
        threading.Thread(target=webbrowser.open, args=(address_of(page, server.port, server.keys.once()),), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
