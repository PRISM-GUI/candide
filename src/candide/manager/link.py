"""One project of the manager's list: finds its background process, starts it when there is something to
say to it, follows it through its door, and keeps a small picture of how it is. Knows no window."""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from candide.agents.door import Client, DoorError, Silent, event_of
from candide.agents.events import (
    Answered, ApprovalAsk, OptionsChanged, PermissionAsk, Prompted, SessionEnded, TurnEnded,
)
from candide.agents.project_calls import how_it_is
from candide.core.launch import background_command, detached
from candide.core.registry import Entry, entries
from candide.core.trust import Trust, user_state
from candide.manager.project_list import Project

_LOGGER = logging.getLogger(__name__)
_LOOKS_SECONDS = 2.0
_ANSWERS_SECONDS = 5.0
_DOOR_SECONDS = 30.0  # for a process to have its door
_AGENT_SECONDS = 600.0  # for an agent to be there: a first time, it is installed
_MOST_FILES = 200
_MOST_CHARACTERS = 1_000_000
_NEWS = (PermissionAsk, ApprovalAsk, Answered, Prompted, TurnEnded, SessionEnded, OptionsChanged)
_OWN_WINDOW = "in its own window"
_BUSY = ("working", "asks you")


@dataclass(frozen=True)
class Picture:
    how: str = "not started"  # or starting, idle, working, asks you, not answering, in its own window, not trusted
    session: int | None = None  # of the project agent
    auto: bool = False
    questions: tuple[dict, ...] = ()  # of every agent there
    window: bool = False


class Link:
    def __init__(
        self,
        project: Project,
        tell: Callable[..., None],
        command: Callable[[Path], list[str]] = background_command,
    ):
        """`tell(link, what, *more)`, on this link's threads: "picture" (it changed), "joined" (its
        conversations follow, from their start), "event" (session, event, whether it is past), "changed" (how
        many files, after a turn), "ended" (its process, unasked, during a turn), "trouble" (words), "unsent" (a message, why)."""
        self.project = project
        self.picture = Picture()
        self._tell_all, self._command = tell, command
        self._closed = False
        self._stopping = False  # at the user's word
        self._joining = threading.Lock()  # around the two that follow
        self._client: Client | None = None
        self._process: subprocess.Popen | None = None
        self._news = threading.Event()
        self._turn_ended = False
        self._agent: int | None = None  # the project agent's session
        self._quick = ThreadPoolExecutor(1, "candide-manager-quick")
        self._slow = ThreadPoolExecutor(1, "candide-manager-slow")  # what may start a process or an agent
        threading.Thread(target=self._watch, name="candide-manager-look", daemon=True).start()

    def send(self, text: str) -> None:
        self._slow.submit(self._send, text)

    def show(self) -> None:
        self._slow.submit(self._try, lambda: self._at_work().call("show"))

    def answer(self, question: dict, option: str) -> None:
        which = {name: question[name] for name in ("session", "kind")}
        self._ask("answer", **which, question=question["id"], option=option)

    def stop_turn(self) -> None:
        self._ask("stop_turn")

    def set_auto(self, on: bool) -> None:
        self._ask("set_auto", on=on)

    def stop(self) -> None:
        self._quick.submit(self._try, self._stop)

    def changes(self) -> Future[str]:
        """The project's changes, as one diff."""
        return self._quick.submit(self._diff)

    def close(self) -> None:
        """The project goes on. What was asked before still goes to it."""
        if self._closed:
            return
        self._closed = True
        self._news.set()
        self._quick.shutdown(wait=False)
        self._slow.submit(self._leave)
        self._slow.shutdown(wait=False)

    def _leave(self) -> None:
        with self._joining:
            if self._client is not None:
                self._client.close()

    def _tell(self, what: str, *more: object) -> None:
        if not self._closed:
            self._tell_all(self, what, *more)

    # What the user asks

    def _ask(self, name: str, **args: object) -> None:
        self._quick.submit(self._try, lambda: self._there().call(name, **args))

    def _try(self, call: Callable[[], object]) -> None:
        try:
            call()
        except (DoorError, OSError) as error:
            self._tell("trouble", str(error))
        except Exception:
            _LOGGER.exception("the manager's call failed")
            self._tell("trouble", "it failed: see Candide's log")
        finally:
            self._news.set()

    def _send(self, text: str) -> None:
        try:
            client = self._at_work()
            self._agent = client.call("start", agent=self.project.agent, seconds=_AGENT_SECONDS)
            if not client.call("send", text=text):
                raise DoorError("its agent has ended")
        except (DoorError, OSError) as error:
            self._tell("unsent", text, str(error))
        except Exception as error:
            _LOGGER.exception("a message was not sent")
            self._tell("unsent", text, str(error))
        finally:
            self._news.set()

    def _stop(self) -> None:
        client = self._there()
        self._stopping = True
        try:
            if client.call("quit", seconds=2 * _ANSWERS_SECONDS):
                return
            self._stopping = False
            self._tell("trouble", "it has something to lose: it asks you in its window")
        except DoorError:
            self._stopping = client.gone
            if not client.gone:
                raise

    def _diff(self) -> str:
        client = self._there()
        paths = [change["path"] for change in client.call("changes")]
        parts, left = [], _MOST_CHARACTERS
        for path in paths[:_MOST_FILES]:
            parts.append(client.call("diff", path=path)[:left])
            left -= len(parts[-1])
            if left <= 0:
                break
        more = len(paths) - len(parts)
        return "\n".join([*parts, *([f"… and {more} more files"] if more else []), *(["… cut here"] if left <= 0 else [])])

    # Its process

    def _there(self) -> Client:
        client = self._join()
        if client is None:
            raise DoorError("the project is not started")
        return client

    def _at_work(self) -> Client:
        """Its door, after its process is started if need be."""
        client = self._join()
        if client is not None:
            return client
        if self._entry() is not None:
            raise DoorError("it is open in its own window: close that window first, or write to its agent there")
        if not Trust().trusts(self.project.folder):
            raise DoorError("its folder is not trusted: open it in Candide, and trust it there")
        errors = self._start()
        give_up = time.monotonic() + _DOOR_SECONDS
        while time.monotonic() < give_up:
            ended = self._process.poll() is not None
            if (client := self._join()) is not None:
                return client
            if ended:
                raise DoorError(f"it did not start: {_last_line(errors)}")
            time.sleep(0.1)
        raise Silent("it does not finish starting")

    def _start(self) -> Path:
        """The file with what it says."""
        folder = user_state() / "manager" / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        errors = folder / f"{re.sub(r'[^\w.-]', '_', self.project.name)}.log"
        self._stopping = False
        with errors.open("wb") as file:
            self._process = subprocess.Popen(
                self._command(self.project.folder), cwd=folder,  # not the project's: it runs nothing from there
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=file, **detached(),
            )
        self._news.set()
        return errors

    def _entry(self) -> Entry | None:
        return next((entry for entry in entries() if entry.folder == self.project.folder), None)

    def _join(self) -> Client | None:
        """Its door, followed; None when it has none now."""
        with self._joining:
            if self._client is not None and not self._client.gone:
                return self._client
            self._client = None
            entry = self._entry()
            if entry is None or not entry.background:
                return None
            client = Client(entry, seconds=_ANSWERS_SECONDS)
            self._tell("joined")
            client.follow(self._happened)
            self._client = client
            self._news.set()
            return client

    # How it is

    def _happened(self, session: int, kind: str, data: dict, past: bool) -> None:
        event = event_of(kind, data)
        if event is None:
            return
        self._tell("event", session, event, past)
        if not past and isinstance(event, _NEWS):
            self._turn_ended |= isinstance(event, TurnEnded) and session == self._agent
            self._news.set()

    def _watch(self) -> None:
        while not self._closed:
            self._news.clear()
            try:
                self._look()
            except Exception:
                _LOGGER.exception("cannot look at %s", self.project.folder)
            self._news.wait(_LOOKS_SECONDS)

    def _look(self) -> None:
        before, now = self.picture, self._seen()
        if now != before:
            self.picture = now
            if before.how in _BUSY and now.how == "not started" and not self._stopping:
                self._tell("ended")
            self._tell("picture")
        if self._turn_ended and now.how in (*_BUSY, "idle"):
            self._turn_ended = False
            self._tell("changed", len(self._there().call("changes")))

    def _seen(self) -> Picture:
        try:
            client = self._join()
            if client is None:
                return Picture(self._absent())
            state = client.call("state", seconds=_ANSWERS_SECONDS)
            questions = client.call("questions", seconds=_ANSWERS_SECONDS)
        except Silent:
            return Picture("not answering")
        except DoorError:
            return Picture(self._absent())
        agent = state["agent"]
        self._agent = agent["id"]
        return Picture(how_it_is(state), agent["id"], agent["auto"], tuple(questions), state["window"])

    def _absent(self) -> str:
        entry = self._entry()
        if self._process is not None and self._process.poll() is None:
            return "starting"
        if entry is not None:
            return "starting" if entry.background else _OWN_WINDOW
        return "not started" if Trust().trusts(self.project.folder) else "not trusted"


def _last_line(file: Path) -> str:
    try:
        lines = file.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        lines = []
    return lines[-1] if lines else "it said nothing"
