"""A notebook's kernel: the helper that runs in the project's Python (`notebook_helper/candide_kernel.py`), started,
spoken to and ended. What it says is untrusted: each line has a limit, and only what is known passes."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Mapping

from candide.core.process_group import OWN_GROUP, own_group, signal_group

HELPER = pathlib.Path(__file__).parent.parent / "notebook_helper" / "candide_kernel.py"
_LONGEST_LINE = 25_000_000
_END_SECONDS = 3
_WORDS = {
    "ready": {},
    "missing": {"package": str},
    "failed": {"why": str},
    "undebugged": {"why": str},
    "count": {"count": int},
    "output": {"output": dict},
    "late": {"run": int, "output": dict},
    "update": {"display": str, "output": dict},
    "ask": {"prompt": str, "password": bool},
    "clear": {"wait": bool},
    "done": {},
    "told": {"number": int},
    "died": {},
}


class Kernel:
    """`hear(message)` is called on a thread of its own, last with {"say": "ended", "why": ...}."""

    def __init__(self, command: list[str], folder: pathlib.Path, hear: Callable[[dict], None], env: Mapping[str, str] | None = None):
        """OSError when the program cannot be started."""
        self._hear = hear
        self._process = subprocess.Popen(
            command, cwd=folder, env={**os.environ, **(env or {})}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **OWN_GROUP
        )
        own_group(self._process)
        self._complaints: deque[str] = deque(maxlen=5)
        self._complaining = threading.Thread(target=self._read_complaints, daemon=True)
        self._complaining.start()
        threading.Thread(target=self._read, daemon=True).start()

    def run(self, code: str, profile: str = "", debug: int = 0, file: str = "") -> None:
        """`profile`: the file that tells afterwards where the time went, as candide/sampler.py writes it. `debug`: the port
        where a debugger waits. `file`: the script whose lines the code is."""
        more = {"profile": profile, "debug": debug, "file": file}
        self._ask({"do": "run", "code": code, **{name: value for name, value in more.items() if value}})

    def interrupt(self) -> None:
        self._ask({"do": "interrupt"})

    def answer(self, text: str) -> None:
        self._ask({"do": "answer", "text": text})

    def ask(self, number: int, expression: str) -> None:
        """Its value, a string, is told once no cell runs."""
        self._ask({"do": "ask", "number": number, "code": expression})

    def complete(self, number: int, code: str, at: int) -> None:
        """What could go at the caret, told as the value of an `ask` is; refused while a cell runs."""
        self._ask({"do": "complete", "number": number, "code": code, "at": at})

    def stop(self) -> None:
        """Returns at once. The helper ends its kernel, and is ended with it when it does not."""
        threading.Thread(target=self._end, daemon=True).start()

    def _ask(self, what: dict) -> None:
        try:
            self._process.stdin.write(json.dumps(what).encode() + b"\n")
            self._process.stdin.flush()
        except (OSError, ValueError):
            pass  # it has ended, and says so to the reader

    def _end(self) -> None:
        try:
            self._process.stdin.close()
        except OSError:
            pass
        try:
            self._process.wait(_END_SECONDS)
        except subprocess.TimeoutExpired:
            signal_group(self._process, kill=True)
            self._process.wait()

    def _read(self) -> None:
        while line := self._process.stdout.readline(_LONGEST_LINE):
            if not line.endswith(b"\n"):
                signal_group(self._process, kill=True)
                break
            if (message := understood(line)) is not None:
                self._hear(message)
        self._process.stdout.close()
        self._process.wait()
        self._complaining.join(1)
        self._hear({"say": "ended", "why": "\n".join(self._complaints)})

    def _read_complaints(self) -> None:
        while line := self._process.stderr.readline(2000):
            if text := line.decode(errors="replace").strip():
                self._complaints.append(text)
        self._process.stderr.close()


def understood(line: bytes) -> dict | None:
    try:
        message = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict) or not isinstance(message.get("say"), str):
        return None
    needs = _WORDS.get(message["say"])
    if needs is None or not all(type(message.get(key)) is kind for key, kind in needs.items()):
        return None
    return message
