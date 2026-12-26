"""The editors' files in a running Neovim: keys go there, its changes, caret and modes come back.

All of it runs on the window's thread. The rules by which the two texts meet are in
docs/superpowers/specs/2026-12-25-neovim-design.md."""

from __future__ import annotations

import hashlib
import importlib.resources
import logging
import re
import threading
from collections.abc import Callable, Collection
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Protocol

from candide.neovim.keys import for_neovim, typed
from candide.neovim.mirror import Edit, LineChange, Mirror, Place, edit_of, in_document, lines_of

_LOGGER = logging.getLogger(__name__)
_HOLD_SECONDS = 0.15  # then Neovim is asked whether it waits for a key: it answers nothing else before it
_SCREEN = (200, 200)  # as wide and high as any editor; nobody sees it
_TRIES = 6
_MOST_CHOICES = 1000
_WILD_MENU = 80  # letters
_SYNC = ("nvim_exec_lua", "return _candide.sync(...)", ())  # it says "synced" once what was typed before is done
_MODES = {
    "n": "NORMAL", "i": "INSERT", "R": "REPLACE", "v": "VISUAL", "V": "VISUAL LINE", "\x16": "VISUAL BLOCK", "c": "COMMAND",
    "s": "SELECT", "S": "SELECT", "\x13": "SELECT", "t": "TERMINAL",
}


@dataclass(frozen=True)
class Shown:
    """Where Neovim is in a file: the anchor and the caret meet when nothing is selected."""

    anchor: Place
    caret: Place
    block: tuple[tuple[Place, Place], ...] = ()  # each line of a visual block


@dataclass(frozen=True)
class Options:
    name: str  # the file's whole path
    width: int
    tabs: bool
    read_only: bool


class Host(Protocol):
    """The window."""

    def text(self, path: str) -> str: ...
    def options(self, path: str) -> Options: ...
    def replace(self, path: str, edit: Edit) -> None: ...
    def place(self, path: str, shown: Shown) -> None: ...
    def placed(self, path: str) -> tuple[Place, Place]:
        """The document's own anchor and caret."""
    def scroll(self, path: str, top: int) -> None: ...
    def in_sight(self, path: str) -> tuple[int, int] | None:
        """The first line shown, and how many."""
    def complete(self, path: str) -> None: ...
    def mode(self, letter: str, name: str) -> None: ...
    def command_line(self, text: str | None) -> None: ...
    def found(self, path: str, places: list[tuple[int, int, int]], changed: list[tuple[int, str]]) -> None:
        """What is searched, as (line, first byte, byte after); and what `:s`, being typed, would make of a line."""
    def choices(self, path: str, words: list[str], chosen: int) -> None:
        """Neovim's completions, at the caret; none when they are over. `chosen` is -1 before one is."""
    def say(self, text: str) -> None: ...
    def save(self, path: str) -> None: ...
    def write(self, path: str, text: str, over: bool) -> None:
        """Another file than the one shown; `over`: also one that exists."""
    def reread(self, path: str) -> None: ...
    def close_file(self, path: str) -> None: ...
    def open(self, path: str, at: Place) -> None: ...
    def lost(self, why: str) -> None: ...


class Session:
    """`client`: a NeovimClient; `post` runs a call on the window's thread, from any."""

    def __init__(self, client, host: Host, post: Callable[[Callable[[], None]], object]):
        self._client = client
        self._host = host
        self._post = post
        self.own_keys: Collection[str] = ()
        self._mirrors: dict[str, Mirror] = {}
        self._tries: dict[str, int] = {}
        self.shown: str | None = None
        self.mode = "n"
        self._recording = ""
        self._applying = False  # the document changes, or its caret moves, because Neovim says so
        self._placed = 0  # the last caret sent
        self._view = (0, 0)
        self._asked = 0  # calls not answered yet
        self._untold = 0  # those whose work goes on after the answer
        self._leaves = False  # one of them shows another file
        self._held: list[str | tuple] = []  # keys, and the calls made after them, in their order
        self._looking = False  # whether it is known soon if Neovim waits for a key
        self._word_typed = False
        self._line = ""  # the command line, while one is typed
        self._choices: tuple[list[str], int] = ([], -1)  # what Neovim's completion offers

    def begin(self, project: str) -> Future:
        """Sends Candide's side; the answer is whether this Neovim is recent enough."""
        started: Future = Future()
        code = importlib.resources.files("candide.neovim").joinpath("candide.lua").read_text(encoding="utf-8")

        def loaded(recent) -> None:
            self._client.notify("nvim_ui_attach", *_SCREEN, {"ext_cmdline": True, "ext_messages": True, "ext_popupmenu": True, "rgb": True})
            started.set_result(bool(recent))

        def load(info) -> None:
            channel = info[0]
            _then(self._client.request("nvim_exec_lua", code, [channel, project]), loaded, started)

        _then(self._client.request("nvim_get_api_info"), load, started)
        return started

    # From Candide

    def show(self, path: str | None) -> None:
        """The file whose editor is in front; None for a tab that is no file. The keys before go to the one before."""
        self._leaves |= path != self.shown
        self.shown = path
        if path is not None and path not in self._mirrors:
            options, lines = self._host.options(path), lines_of(self._host.text(path))
            self._mirrors[path] = Mirror(lines)
            self._ask("open", path, lines, vars(options))
        self._ask("show", path)
        if path is not None:
            self._match_view()
            self._send_place(path, *self._host.placed(path))

    def forget(self, open_paths: Collection[str]) -> None:
        """Files closed since."""
        for path in self._mirrors.keys() - set(open_paths):
            del self._mirrors[path]
            self._tries.pop(path, None)
            self._ask("forget", path)
        if self.shown not in self._mirrors:
            self.shown = None

    def edited(self, path: str) -> None:
        if not self._applying and path in self._mirrors:
            self._sync(path)

    def caret_moved(self, path: str) -> None:
        if self._applying or path != self.shown or path not in self._mirrors:
            return
        anchor, caret = self._host.placed(path)
        if self.mode[0] in "vV\x16" or (anchor != caret and self.mode != "n"):
            self._type("<Esc>")
        self._send_place(path, anchor, caret)

    def key(self, kind: str, value: str) -> bool:
        """A key, a typed text or a paste in the shown editor; whether Neovim takes it."""
        if kind == "paste":
            self._request("nvim_paste", value, True, -1)
            return True
        keys = typed(value) if kind == "text" else for_neovim(value, self.mode, self.own_keys)
        if keys is None:
            return False
        self._word_typed = kind == "text" and self.mode.startswith("i") and (value[-1:].isalnum() or value.endswith(("_", ".", ">", ":", "%")))
        self._match_view()
        self._type(keys)
        if keys == "<CR>":  # a command may show another file: the next keys are for that one
            self._request(*_SYNC)
        return True

    def step_history(self, step: str) -> None:
        """"undo" or "redo", of the file shown."""
        self._ask("history", step)

    def _match_view(self) -> None:
        view = self._host.in_sight(self.shown) if self.shown is not None else None
        if view is not None and view[1] > 0 and view != self._view:
            self._view = view
            self._ask("view", *view)

    def _send_place(self, path: str, anchor: Place, caret: Place) -> None:
        mirror = self._mirrors[path]
        self._placed += 1
        self._ask("place", self._placed, path, mirror.generation, mirror.seen + mirror.waiting, anchor, caret)

    # Keys overtake calls in Neovim: they wait for those sent before them, and the calls made meanwhile wait for them.

    def _ask(self, function: str, *arguments) -> None:
        self._request("nvim_exec_lua", f"return _candide.{function}(...)", arguments)

    def _request(self, *call) -> None:
        if self._held:
            self._held.append(call)
        else:
            self._call(call)

    def _call(self, call: tuple) -> None:
        self._untold += call == _SYNC
        self._answered_later(self._client.request(*call))

    @property
    def _waits(self) -> bool:
        return self._asked + self._untold > 0

    def _answered_later(self, future: Future) -> None:
        self._asked += 1
        future.add_done_callback(lambda done: self._post(lambda: self._answered(done)))

    def _answered(self, future: Future) -> None:
        self._asked -= 1
        if error := future.exception():
            _LOGGER.warning("Neovim refused a call: %s", error)
        self._go_on()

    def _go_on(self) -> None:
        if not self._waits:
            self._leaves = False
            self._send_held()

    def _type(self, keys: str) -> None:
        if not self._waits and not self._held:
            self._client.notify("nvim_input", keys)
            return
        if self._held and isinstance(self._held[-1], str):
            self._held[-1] += keys
        else:
            self._held.append(keys)
        self._look_soon()

    def _send_held(self) -> None:
        """Up to the first keys that have to wait for a call."""
        while self._held and not (self._waits and isinstance(self._held[0], str)):
            each = self._held.pop(0)
            if isinstance(each, str):
                self._client.notify("nvim_input", each)
            else:
                self._call(each)
        if self._held:
            self._look_soon()

    def _look_soon(self) -> None:
        if not self._looking:
            self._looking = True
            timer = threading.Timer(_HOLD_SECONDS, self._post, [self._look_at_mode])
            timer.daemon = True
            timer.start()

    def _look_at_mode(self) -> None:
        """Answered before the calls that wait, by a Neovim that is not at work."""
        self._client.request("nvim_get_mode").add_done_callback(lambda done: self._post(lambda: self._mode_told(done)))

    def _mode_told(self, answer: Future) -> None:
        self._looking = False
        if answer.exception() is not None or not self._held or not self._waits:
            return
        if answer.result()["blocking"]:
            # What it waits for was to be a key of the file before, when it leaves that one.
            self._client.notify("nvim_input", "<Esc>" if self._leaves else self._held.pop(0))
        if self._held:
            self._look_soon()

    # The two texts

    def _sync(self, path: str) -> None:
        mirror = self._mirrors[path]
        if mirror.waiting:
            return
        difference = mirror.difference(self._host.text(path))
        edit = edit_of(difference, mirror.lines) if difference is not None else None
        if edit is None:
            self._tries.pop(path, None)
            return
        self._tries[path] = self._tries.get(path, 0) + 1
        if self._tries[path] > _TRIES:
            self._host.lost(f"Neovim does not take the text of {path}")
            return
        mirror.waiting = True
        self._ask("edit", path, mirror.generation, mirror.seen, *edit.start, *edit.end, edit.text.split("\n"))

    def _reset(self, path: str) -> None:
        """Neovim's text again from the document."""
        lines = lines_of(self._host.text(path))
        mirror = self._mirrors[path] = Mirror(lines, generation=self._mirrors[path].generation + 1)
        self._ask("reset", path, mirror.generation, lines)

    def _lines_told(self, path: str, generation: int, own: bool, change: LineChange, count: int) -> None:
        mirror = self._mirrors.get(path)
        if mirror is None or mirror.generation != generation:
            return
        before = list(mirror.lines)
        if not mirror.told(change, count):
            _LOGGER.warning("Neovim has another text of %s: it is set again", path)
            self._reset(path)
        elif not own:
            self._change_document(path, change, before)
            self._sync(path)

    def _change_document(self, path: str, change: LineChange, before: list[str]) -> None:
        text = self._host.text(path)
        moved = in_document(change, before, text)
        edit = edit_of(moved, lines_of(text)) if moved is not None else None
        if edit is not None:
            self._apply(lambda: self._host.replace(path, edit))

    def _apply(self, work: Callable[[], None]) -> None:
        self._applying = True
        try:
            work()
        finally:
            self._applying = False

    def _settled(self, path: str, generation: int) -> None:
        mirror = self._mirrors.get(path)
        if mirror is not None and mirror.generation == generation:
            mirror.waiting = False
            self._sync(path)

    def _save(self, path: str, checksum: str) -> None:
        mirror = self._mirrors.get(path)
        if mirror is None:
            return
        text = "\n".join(mirror.lines)
        if "\0" not in text and "\ufffd" not in text and hashlib.sha256(text.encode()).hexdigest() != checksum:
            _LOGGER.warning("Neovim has another text of %s: it is set again", path)
            self._reset(path)
        self._host.save(path)

    def _reread(self, path: str) -> None:
        if path in self._mirrors:
            self._apply(lambda: self._host.reread(path))
            self._reset(path)

    # From Neovim

    def told(self, name: str, arguments: list) -> None:
        match name, arguments:
            case "lines", [path, generation, own, first, last, lines, count]:
                self._lines_told(path, generation, own, LineChange(first, last, lines), count)
            case "synced", []:
                self._untold -= 1
                self._go_on()
            case "settled", [path, generation, _taken]:
                self._settled(path, generation)
            case "state", [placed, path, mode, anchor, caret, block, top]:
                self._set_mode(mode)
                if placed == self._placed and path == self.shown and path in self._mirrors and not self._mirrors[path].waiting:
                    self._show_place(path, Shown(tuple(anchor), tuple(caret), _block(block)), top)
            case "save", [path, checksum]:
                self._save(path, checksum)
            case "write", [path, lines, over]:
                self._host.write(path, "\n".join(lines) + "\n", over)
            case "found", [path, generation, places, changed]:
                self._found(path, generation, places, changed)
            case "reread", [path]:
                self._reread(path)
            case "close", [path]:
                if path in self._mirrors:
                    self._host.close_file(path)
            case "open", [path, line, byte]:
                try:
                    self._host.open(path, (line, byte))
                finally:
                    self._ask("opened")  # until then Neovim takes no key
            case "say", [text]:
                self._host.say(text)
            case "redraw", events:
                for event, *calls in events:
                    for call in calls:
                        self._screen(event, call)

    def _set_mode(self, mode: str) -> None:
        self.mode = mode or "n"
        name = _MODES.get(self.mode[0], "NORMAL")
        self._host.mode(self.mode[0], f"{name} {self._recording}".rstrip())

    def _show_place(self, path: str, shown: Shown, top: int) -> None:
        self._apply(lambda: self._host.place(path, shown))
        if top != self._view[0]:
            self._view = (top, self._view[1])
            self._host.scroll(path, top)
        if self._word_typed and self.mode.startswith("i") and not self._choices[0]:
            self._host.complete(path)
        self._word_typed = False

    def _found(self, path: str, generation: int, places: list, changed: list) -> None:
        mirror = self._mirrors.get(path)
        if path == self.shown and mirror is not None and mirror.generation == generation:
            self._host.found(path, [tuple(place) for place in places], [tuple(line) for line in changed])

    def _choose(self, words: list[str], chosen: int) -> None:
        self._choices = words, chosen
        if self._line:
            self._show_command_line()
        elif self.shown is not None:
            self._host.choices(self.shown, words, chosen)

    def _show_command_line(self) -> None:
        self._host.command_line(self._line + _wild_menu(*self._choices))

    def _screen(self, event: str, call: list) -> None:
        match event, call:
            case "cmdline_show", [content, at, first, prompt, *_]:
                text = _text(content).encode()
                before, after = (part.decode("utf-8", "replace") for part in (text[:at], text[at:]))
                self._line = f"{first}{prompt}{before}\u258f{after}"
                self._show_command_line()
            case "cmdline_hide", _:
                self._line, self._choices = "", ([], -1)
                self._host.command_line(None)
            case "popupmenu_show", [items, chosen, *_]:
                self._choose([str(item[0]) for item in items[:_MOST_CHOICES]], chosen)
            case "popupmenu_select", [chosen]:
                self._choose(self._choices[0], chosen)
            case "popupmenu_hide", _:
                self._choose([], -1)
            case "msg_show", ["return_prompt", *_]:
                self._client.notify("nvim_input", "<CR>")
            case "msg_show", [_kind, content, *_]:
                if text := " ".join(_text(content).split()):
                    self._host.say(text)
            case "msg_showmode", [content]:
                recording = re.search(r"recording @.", _text(content))
                self._recording = recording.group() if recording else ""
                self._set_mode(self.mode)


SCREEN_EVENTS = frozenset({
    "cmdline_show", "cmdline_hide", "msg_show", "msg_showmode", "popupmenu_show", "popupmenu_select", "popupmenu_hide",
})


def around(words: list[str], chosen: int, room: int) -> tuple[list[str], int]:
    """As many of the words as there is room for, in letters, the chosen one among them; and its place there."""
    first = last = max(chosen, 0)
    used = len(words[first])
    while True:
        after = last + 1 < len(words) and used + len(words[last + 1]) + 2 <= room
        before = first > 0 and used + len(words[first - 1]) + 2 <= room
        if after:
            last += 1
            used += len(words[last]) + 2
        elif before:
            first -= 1
            used += len(words[first]) + 2
        else:
            return words[first : last + 1], chosen - first if chosen >= 0 else -1


def _wild_menu(words: list[str], chosen: int) -> str:
    """The completions of a command line, after it."""
    if not words:
        return ""
    shown, at = around(words, chosen, _WILD_MENU)
    return "   " + "  ".join(f"[{word}]" if number == at else word for number, word in enumerate(shown)) + " \u2026" * (len(shown) < len(words))


def _then(answer: Future, act: Callable[[object], None], whole: Future) -> None:
    """`act` on the answer; its failure is that of `whole`."""

    def answered(future: Future) -> None:
        try:
            act(future.result())
        except Exception as error:
            whole.set_exception(error)

    answer.add_done_callback(answered)


def _text(content: list) -> str:
    return "".join(chunk[1] for chunk in content)


def _block(rows: list) -> tuple[tuple[Place, Place], ...]:
    return tuple(((line, first), (line, last)) for line, first, last in rows)
