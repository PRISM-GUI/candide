"""An agent's talk with a program it started, or with the board on the serial port the user opened: a line to it, and its answer."""

from __future__ import annotations

import contextvars
import itertools
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from candide.agents.asked import shown_name
from candide.core.ansi import strip_ansi
from candide.core.commands import CALLER
from candide.core.hearing import Heard, Hearing
from candide.core.run_options import name_of_target, of_target
from candide.core.serial_port import ENDINGS
from candide.core.typed_program import LONGEST_LINE, TypedProgram
from candide.plugins.meson_jobs import Finished

_MOST_AT_ONCE = 5
_LONGEST_WAIT = 50.0  # seconds: an MCP client gives up on a tool after about a minute
_STARTS_SECONDS = 20.0
_ENDS_SECONDS = 5.0
_MOST_SAID = 20_000  # characters
_PORT: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar("serial_read", default=None)  # what the user reads, in the call that asks


@dataclass
class _Talk:
    owner: int | None
    typed: TypedProgram = field(default_factory=TypedProgram)
    begun: threading.Event = field(default_factory=threading.Event)
    run: int = 0
    ended: Finished | None = None
    done: threading.Event = field(default_factory=threading.Event)


class Conversations:
    def __init__(self, core, programs, said_of: Callable[[Finished], str]):
        """`programs`: what makes a program of a file or a target, and runs it. `said_of`: its end, in words."""
        self._core, self._programs, self._said_of = core, programs, said_of
        self._numbers = itertools.count(1)
        self._talks: dict[int, _Talk] = {}
        core.commands.command("run.start", mutating=True, shows=_start_shown)(self.start)
        core.commands.command("run.send")(self.send)
        core.commands.command("serial.send", always_asks=True, shows=self._serial_shown)(self.serial_send)

    def start(self, program: str, arguments: str | None = None) -> str:
        """Start a program to talk to, and do not wait for its end: a file's path, or `target:NAME`, which is built first.
        run.send then writes to it. `arguments` as run.file's."""
        for run in [run for run, talk in list(self._talks.items()) if talk.ended is not None]:
            del self._talks[run]
        if len(self._talks) >= _MOST_AT_ONCE:
            raise ValueError(f"{_MOST_AT_ONCE} programs run already: end one")
        made = self._made(program, arguments)
        if isinstance(made, str):
            return made
        talk = _Talk(CALLER.get())
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(self._run, talk, made), name="candide-talk", daemon=True).start()
        talk.begun.wait(_STARTS_SECONDS)
        if not talk.run:
            return f"Not started: {self._said_of(talk.ended)}" if talk.ended else "Not started yet: run.output says its number once it runs"
        return f"It runs, as run {talk.run}: write to it with run.send, and read all it printed with run.output"

    def _made(self, program: str, arguments: str | None):
        if (target := name_of_target(program)) is None:
            return self._programs.program_of_file(program, arguments)
        ready = self._programs.ready(target)
        return ready if isinstance(ready, str) else self._programs.as_wanted(of_target(target), ready, arguments)

    def _run(self, talk: _Talk, program) -> None:
        def begun(run: int) -> None:
            talk.run = run
            self._talks[run] = talk  # here: it may start after `start` gave up
            talk.begun.set()

        try:
            talk.ended = self._programs.talked_to(program, f"talk-{next(self._numbers)}", talk.typed, begun)
        finally:
            talk.ended = talk.ended or Finished(-1, False, 0.0, ())
            talk.begun.set()
            talk.done.set()

    def send(self, run: int, text: str = "", wait_for: str = "", seconds: float = 10.0) -> str:
        """Write a line to a program you started with run.start, and answer what it says back: until `wait_for` comes in a line (`*` stands
        for anything), or without it until it is silent, at most `seconds` (50). No `text`: only wait, as for its first prompt."""
        talk = self._talks.get(run)
        if talk is None or talk.owner != CALLER.get():
            raise ValueError(f"run {run} is no program you started with run.start, or it was long ago")
        if text and talk.ended is None:
            if any(len(line.encode()) > LONGEST_LINE for line in text.split("\n")):
                raise ValueError(f"at most {LONGEST_LINE} bytes in a line")
            try:
                _say(talk.typed.hearing, lambda: talk.typed.send(text))
            except RuntimeError:
                if not talk.done.wait(_ENDS_SECONDS):  # else it just ended, and the answer says how
                    raise
        heard = talk.typed.hearing.wait(wait_for, _within(seconds), lambda: talk.ended is not None)
        ended = f"\nThe program ended: {self._said_of(talk.ended)}" if talk.ended is not None else ""
        return _told(heard, wait_for, seconds) + ended

    def serial_send(self, text: str, wait_for: str = "", seconds: float = 10.0) -> str:
        """Write a line to the board, on the serial port the user opened in the Board panel, and answer what comes back: until `wait_for`
        comes in a line (`*` stands for anything), or without it until the board is silent, at most `seconds` (50)."""
        serial, read = self._core.serial, _PORT.get()
        _PORT.set(None)
        if read != (self._open_port(), text):
            raise PermissionError("the port changed while the user read the question, and nothing was written: ask again")
        hearing = Hearing(lambda: serial.unfinished)
        unsubscribe = serial.observe(hearing.came)
        try:
            _say(hearing, lambda: serial.send(text, self._core.settings.current.serial_ending))
            return _told(hearing.wait(wait_for, _within(seconds), lambda: serial.device != read[0]), wait_for, seconds)
        finally:
            unsubscribe()

    def _serial_shown(self, arguments: dict) -> dict:
        _PORT.set(None)
        device, text = self._open_port(), arguments["text"]
        _PORT.set((device, text))
        return {"port": device, "text": shown_name(text), "then sends": ENDINGS[self._core.settings.current.serial_ending][0]}

    def _open_port(self) -> str:
        if not self._core.serial.device:
            raise ValueError("no serial port is open: the user opens it in the Board panel")
        return self._core.serial.device


def _start_shown(arguments: dict) -> dict:
    return {**arguments, "then": "the agent writes to it without asking again"}


def _say(hearing: Hearing, send: Callable[[], None]) -> None:
    hearing.from_now()
    try:
        send()
    except OSError as error:
        raise RuntimeError(f"it was not written: {error}") from error


def _within(seconds: float) -> float:
    return min(max(seconds, 0.0), _LONGEST_WAIT)


def _told(heard: Heard, wait_for: str, seconds: float) -> str:
    said = "\n".join(f"> {line}" for line in strip_ansi(heard.text[-_MOST_SAID:]).split("\n")) if heard.text.strip() else ""
    if heard.found:
        return said
    missed = f"{wait_for!r} did not come" if wait_for else "Nothing came"
    return f"{missed} in {_within(seconds):g} s{', but this did' if said else ''}\n{said}".rstrip()
