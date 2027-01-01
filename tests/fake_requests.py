"""A web server for the tests, on a port of its own: it answers a few fixed addresses and keeps what it was asked."""

import gzip
import http.server
import json
import socketserver
import threading
import time

_BOMB = 21_000_000  # bytes, once unfolded: more than any answer Candide reads
_LONG = 30_000_000


class Asked:
    """One request the server was given."""

    def __init__(self, method: str, path: str, headers, body: bytes):
        self.method = method
        self.path = path
        self.headers = {name.lower(): value for name, value in headers.items()}
        self.body = body
        self.all = headers.get_all


class Web:
    """A server on a port of its own; `away` is another server's address, for the one that sends the client there."""

    def __init__(self):
        self.asked: list[Asked] = []
        self.away = ""
        self._server = _Server(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, name="candide-test-web", daemon=True)
        self._thread.start()

    def __enter__(self) -> "Web":
        return self

    def __exit__(self, *_error) -> None:
        self.close()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)

    def last(self) -> Asked | None:
        return self.asked[-1] if self.asked else None

    def _handler(self):
        web = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                web._answer(self, "GET")

            def do_POST(self) -> None:
                web._answer(self, "POST")

            def do_PUT(self) -> None:
                web._answer(self, "PUT")

            def log_message(self, *_args) -> None:
                pass

        return Handler

    def _answer(self, request, method: str) -> None:
        length = int(request.headers.get("Content-Length") or 0)
        self.asked.append(Asked(method, request.path, request.headers, request.rfile.read(length) if length else b""))
        status, headers, payload = self._route(method, request.path)
        request.send_response(status)
        for name, value in headers:
            request.send_header(name, value)
        request.send_header("Content-Length", str(len(payload)))
        request.end_headers()
        request.wfile.write(payload)

    def _route(self, method: str, path: str) -> tuple[int, list[tuple[str, str]], bytes]:
        """What each address answers."""
        if path.startswith("/missions"):
            return 200, [("Content-Type", "application/json; charset=utf-8")], b'{"missions": [{"name": "a"}]}'
        if path == "/echo":
            return 200, [("Content-Type", "application/json")], json.dumps({"method": method}).encode()
        if path == "/cookie":
            return 200, [("Content-Type", "application/json"), ("Set-Cookie", "session=secret")], b'{"ok": true}'
        if path == "/missing":
            return 404, [("Content-Type", "text/plain")], b"no such mission"
        if path == "/moved":
            return 302, [("Location", "/echo")], b""
        if path == "/kept":
            return 307, [("Location", "/echo")], b""
        if path == "/to-other":
            return 302, [("Location", f"{self.away}/echo")], b""
        if path == "/kept-away":
            return 307, [("Location", f"{self.away}/echo")], b""
        if path == "/loop":
            return 302, [("Location", "/loop")], b""
        if path == "/gzip":
            return 200, [("Content-Type", "application/json"), ("Content-Encoding", "gzip")], gzip.compress(b'{"ok": true}')
        if path == "/bomb":
            return 200, [("Content-Type", "text/plain"), ("Content-Encoding", "gzip")], gzip.compress(bytes(_BOMB))
        if path == "/long":
            return 200, [("Content-Type", "text/plain")], b"x" * _LONG
        if path == "/image":
            return 200, [("Content-Type", "image/png")], b"\x89PNG\r\n\x1a\n" + bytes(1000)
        if path == "/slow":
            time.sleep(5)
            return 200, [("Content-Type", "text/plain")], b"late"
        return 200, [("Content-Type", "text/plain")], b"hi"


class _Server(http.server.ThreadingHTTPServer):
    """A client that went away before its answer is not worth a traceback."""

    server_bind = socketserver.TCPServer.server_bind  # HTTPServer's asks the network for this computer's name: up to 30 s on a Mac

    def handle_error(self, request, client_address) -> None:
        pass
