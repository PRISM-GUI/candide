"""One project of the manager's list: finds its background process, starts it when there is something to
say to it, follows it through its door, and keeps a small picture of how it is. Knows no window."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import logging
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from candide.agents.attachments import Attached, handed
from candide.agents.door import Client, DoorError, Silent, event_of
from candide.agents.events import (
    Answered, ApprovalAsk, OptionsChanged, PermissionAsk, Prompted, SessionEnded, TurnEnded,
)
from candide.agents.project_calls import how_it_is
from candide.core.launch import background_command, detached
from candide.core.registry import Entry, entries, the_folder
from candide.core.trust import Trust, user_state
from candide.manager.project_list import Project

_LOGGER = logging.getLogger(__name__)
_LOOKS_SECONDS = 2.0
_ANSWERS_SECONDS = 5.0
_DOOR_SECONDS = 30.0  # for a process to have its door
_AGENT_SECONDS = 600.0  # for an agent to be there: a first time, it is installed
_DIFF_SECONDS = 120.0
_MOST_PASTED = 14 * 1024 * 1024  # characters of pictures in one message: the door refuses 16 MB
NEWS = (PermissionAsk, ApprovalAsk, Answered, Prompted, TurnEnded, SessionEnded, OptionsChanged)
OWN_WINDOW = "in its own window"
_BUSY = ("working", "asks you")


@dataclass(frozen=True)
class Picture:
    how: str = "not started"  # or starting, idle, working, asks you, not answering, in its own window, not trusted
    session: int | None = None  # of the project agent, as the next three
    auto: bool = False
    busy: bool = False
    waiting: tuple[str, ...] = ()  # messages, for its turn to end
    questions: tuple[dict, ...] = ()  # of every agent there
    window: bool = False


def picture_of(state: dict, questions: list[dict]) -> Picture:
    """What a project's `state` and `questions` calls answered."""
    agent = state["agent"]
    return Picture(
        how_it_is(state), agent["id"], agent["auto"], agent["busy"], tuple(agent["waiting"]), tuple(questions), state["window"],
    )


class Link:
    def __init__(
        self,
        project: Project,
        tell: Callable[..., None],
        command: Callable[[Path], list[str]] = background_command,
    ):
        """`tell(link, what, *more)`, on this link's threads: "picture" (it changed), "joined" (its
        conversations follow, from their start), "event" (session, event, whether it is past), "followed" (the
        past is told), "changed" (how many files, after a turn), "ended" (its process, unasked, during a turn),
        "trouble" (words), "sent" (a message's id), "unsent" (a message's id, why), "taken" (back: a message)."""
        self.project = project
        self.picture = Picture()
        self._tell_all, self._command = tell, command
        self._closed = False
        self._stopping = False  # at the user's word
        self._joining = threading.Lock()  # around the two that follow
        self._client: Client | None = None
        self._asked_by: Client | None = None  # who gave the picture's questions: another process numbers its own
        self._left = False
        self._looked = False
        self._process: subprocess.Popen | None = None
        self._errors: Path | None = None  # what it says
        self._news = threading.Event()
        self._turn_ended = False
        self._agent: int | None = None  # the project agent's session
        self._quick = ThreadPoolExecutor(1, "candide-manager-quick")
        self._slow = ThreadPoolExecutor(1, "candide-manager-slow")  # what may start a process or an agent
        self._reading = ThreadPoolExecutor(1, "candide-manager-reading")  # git, in a large project
        threading.Thread(target=self._watch, name="candide-manager-look", daemon=True).start()

    def send(
        self, text: str, id: str, if_it_asks: bool = False, urgent: bool = False, attached: Sequence[Attached] = ()
    ) -> None:
        """`if_it_asks`: not when its agent is on auto-approve, which this link may not have seen yet. `urgent`: between two
        of its tool calls, when it works."""
        self._slow.submit(self._send, text, id, if_it_asks, urgent, attached)

    def deliver_now(self) -> None:
        """The first message that waits."""
        self._ask("deliver_now")

    def take_back(self) -> None:
        self._quick.submit(self._try, self._take_back)

    def show(self) -> None:
        self._slow.submit(self._try, lambda: self._at_work().call("show"))

    def answer(self, question: dict, option: str) -> None:
        client, which = self._asked_by, {name: question[name] for name in ("session", "kind")}
        if client is not None:
            self._quick.submit(self._try, lambda: client.call("answer", **which, question=question["id"], option=option))

    def stop_turn(self) -> None:
        self._ask("stop_turn")

    def follow_again(self) -> None:
        """Its conversations are told again from their start, after "joined": the chat is drawn anew."""
        self._quick.submit(self._try, self._drop_client)

    def _drop_client(self) -> None:
        with self._joining:
            if self._client is not None:
                self._client.close()
            self._client = None

    def trust(self) -> None:
        """The user trusts its folder."""
        self._quick.submit(self._try, self._trust)

    def _trust(self) -> None:
        Trust().trust(self.project.folder)
        self._news.set()

    def set_auto(self, on: bool) -> None:
        self._ask("set_auto", on=on)

    def stop(self) -> None:
        self._quick.submit(self._try, self._stop)

    def changes(self) -> Future[str]:
        """The project's changes, as one diff."""
        return self._reading.submit(self._diff)

    def close(self) -> None:
        """The project goes on. What was asked before still goes to it."""
        if self._closed:
            return
        self._closed = True
        self._news.set()
        self._quick.shutdown(wait=False)
        self._reading.shutdown(wait=False)
        self._slow.submit(self._leave)
        self._slow.shutdown(wait=False)

    def _leave(self) -> None:
        with self._joining:
            self._left = True
            if self._client is not None:
                self._client.close()

    def _tell(self, what: str, *more: object) -> None:
        if not self._closed or what in ("sent", "unsent"):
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

    def _take_back(self) -> None:
        text = self._there().call("take_back")
        if text is not None:
            self._tell("taken", text)

    def _send(self, text: str, id: str, if_it_asks: bool, urgent: bool, attached: Sequence[Attached]) -> None:
        try:
            client = self._at_work()
            self._agent = client.call("start", agent=self.project.agent, seconds=_AGENT_SECONDS)
            if if_it_asks and client.call("state")["agent"]["auto"]:
                raise DoorError("it is on auto-approve: the user has to approve what it is sent")
            if not _given(client, text, urgent, attached):
                raise DoorError("its agent has ended")
            self._tell("sent", id)
        except (DoorError, OSError) as error:
            self._tell("unsent", id, str(error))
        except Exception as error:
            _LOGGER.exception("a message was not sent")
            self._tell("unsent", id, str(error))
        finally:
            self._news.set()

    def _stop(self) -> None:
        client = self._join()
        if client is None and self._is_alive():
            self._stopping = True
            self._process.terminate()
            return
        client = client or self._there()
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
        return self._there().call("whole_diff", seconds=_DIFF_SECONDS)

    # Its process

    def _there(self) -> Client:
        client = self._join()
        if client is None:
            raise DoorError("the project is not started")
        return client

    def _at_work(self) -> Client:
        """Its door, after its process is started if need be."""
        started, give_up = self._is_alive(), time.monotonic() + _DOOR_SECONDS
        while time.monotonic() < give_up:
            ended = started and not self._is_alive()
            if (client := self._join()) is not None:
                return client
            if ended:
                raise DoorError("it was stopped" if self._stopping else f"it did not start: {_last_line(self._errors)}")
            if not started:
                entry = self._entry()
                if entry is not None and not entry.door:
                    raise DoorError("it is open in its own window: close that window first, or write to its agent there")
                if entry is None:
                    self._start()
                    started, give_up = True, time.monotonic() + _DOOR_SECONDS
            time.sleep(0.1)
        raise Silent("it does not finish starting")

    def _is_alive(self) -> bool:
        """The process started here, if one was."""
        return self._process is not None and self._process.poll() is None

    def _start(self) -> None:
        folder = self.project.folder
        if not Trust().trusts(folder):
            raise DoorError("its folder is not trusted yet")
        logs = user_state() / "manager" / "logs"
        logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        which = hashlib.sha256(str(folder).encode("utf-8", "surrogateescape")).hexdigest()[:8]
        self._errors = logs / f"{re.sub(r'[^\w.-]', '_', folder.name)}-{which}.log"
        self._stopping = False
        with open(self._errors, "wb", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
            self._process = subprocess.Popen(
                self._command(folder), cwd=logs,  # not the project's: it runs nothing from there
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=file, **detached(),
            )
        self._news.set()

    def _entry(self) -> Entry | None:
        folder = the_folder(self.project.folder)
        return next((entry for entry in entries() if entry.folder == folder), None)

    def _join(self) -> Client | None:
        """Its door, followed; None when it has none now."""
        with self._joining:
            if self._left:
                return None
            if self._client is not None and not self._client.gone:
                return self._client
            self._client = None
            entry = self._entry()
            if entry is None or not entry.background:
                return None
            client = Client(entry, seconds=_ANSWERS_SECONDS)
            self._tell("joined")
            try:
                client.follow(functools.partial(self._happened, client))
            except BaseException:
                client.close()
                raise
            self._tell("followed")
            self._client = client
            self._news.set()
            return client

    # How it is

    def _happened(self, client: Client, session: int, kind: str, data: dict, past: bool) -> None:
        event = event_of(kind, data)
        if event is None or client.gone:  # one left: what it still had would be told twice
            return
        self._tell("event", session, event, past)
        if not past and isinstance(event, NEWS):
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
        if now != before or not self._looked:
            self._looked = True
            self.picture = now
            if before.how in _BUSY and now.how == "not started" and not self._stopping:
                self._tell("ended")
            self._tell("picture")
        if self._turn_ended and now.how in (*_BUSY, "idle"):
            self._turn_ended = False
            with contextlib.suppress(RuntimeError):  # closed meanwhile
                self._reading.submit(self._count_changes)

    def _count_changes(self) -> None:
        with contextlib.suppress(DoorError):  # it is asked again after the next turn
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
        self._agent, self._asked_by = state["agent"]["id"], client
        return picture_of(state, questions)

    def _absent(self) -> str:
        entry = self._entry()
        if self._is_alive():
            return "starting"
        if entry is not None:
            return "starting" if entry.door else OWN_WINDOW
        return "not started" if Trust().trusts(self.project.folder) else "not trusted"


def _given(client: Client, text: str, urgent: bool, attached: Sequence[Attached]) -> bool:
    with_it = handed(attached)
    if sum(len(each.get("data", "")) for each in with_it) > _MOST_PASTED:
        raise DoorError("the pictures pasted are too large: save them, and attach the files")
    # An older Candide may run there, which does not know these words
    more = {**({"urgent": True} if urgent else {}), **({"attached": with_it} if with_it else {})}
    try:
        return client.call("send", text=text, **more)
    except Silent:
        raise Silent("it did not answer, and may have the message all the same") from None
    except DoorError as error:
        if with_it and "unexpected keyword argument" in str(error):
            raise DoorError("an older Candide runs there, which takes no files: close it, then send again") from None
        raise


def _last_line(file: Path) -> str:
    try:
        lines = file.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        lines = []
    return lines[-1] if lines else "it said nothing"
