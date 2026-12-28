"""Neovim keys: the user's own Neovim edits the text of the editors, while the setting is on.
Held by the window, `w`: its nv_* fields. docs/superpowers/specs/2026-12-25-neovim-design.md"""

from __future__ import annotations

import functools
import logging
import pathlib
import threading

from candide.core.files import read_regular, save_text
from candide.core.programs import find
from candide.core.project_changes import is_ours
from candide.core.trust import Trust, user_settings
from candide.neovim.client import NeovimClient
from candide.neovim.keys import kept
from candide.neovim.mirror import Edit, Place
from candide.neovim.session import SCREEN_EVENTS, Options, Session, Shown, around
from candide.ui import editor_keys

_LOGGER = logging.getLogger(__name__)
_SLOW_SECONDS = 10.0
_MAX_BYTES = 20_000_000
_CHOICES = 90  # letters of the line of completions
_LONGEST_CHOICE = 40
_HISTORY = {"Ctrl+Z": "undo", "Cmd+Z": "undo", "Ctrl+Shift+Z": "redo", "Cmd+Shift+Z": "redo"}
_SHAPES = {"i": "bar", "v": "bar", "V": "bar", "\x16": "bar", "s": "bar", "S": "bar", "\x13": "bar", "R": "underline"}
MISSING = "Neovim keys: nvim is not installed (File > Set Up Tools\u2026)"
AGAIN = "Neovim Keys in the palette starts it again"


def arguments(program: str, trusted: bool) -> list[str]:
    """No file of the project is read: not its `.nvim.lua` (`exrc`), nor, in a folder that is not trusted, by the
    user's configuration."""
    own = [] if trusted else ["--clean"]
    return [program, "--embed", "--headless", *own, "-n", "-i", "NONE", "--cmd", "set noexrc", "--cmd", "let g:candide = 1"]


class NeovimSide:
    def __init__(self, window):
        self.w = window
        self._wanted = False
        self._own_keys: set[str] = set()
        self._run = 0  # the start that counts: what an earlier one says is ignored
        self._client: NeovimClient | None = None
        self._session: Session | None = None
        self._lit: set[str] = set()  # the files where what is searched shows
        self._noted: set[str] = set()  # those where what `:s` would do shows
        self._block = False  # the several selections are Neovim's visual block, not the user's carets
        self._line = ""  # the command line as last shown
        self._offered: str | None = None  # the file where Neovim's completions show
        self._slow_timer: threading.Timer | None = None

    # The setting

    def apply(self, settings) -> None:
        self._own_keys = kept(settings.keys.values())
        if self._session is not None:
            self._session.own_keys = self._own_keys
        if settings.neovim != self._wanted:
            self._wanted = settings.neovim
            self._start() if self._wanted else self._stop()

    def toggle(self) -> None:
        """Off, on, or on again after Neovim ended."""
        if self._wanted and self._client is None:
            self._start()
        else:
            self.w._settings._set("neovim", not self._wanted)

    def _start(self) -> None:
        if not editor_keys.there():
            self._say("Neovim keys need a newer prism-gui")
            return
        self._run += 1
        threading.Thread(target=self._launch, args=(self._run,), name="candide-neovim-start", daemon=True).start()

    def _launch(self, run: int) -> None:
        """On its own thread: looks for the program and starts it."""
        root = self.w.core.workspace.root
        program = find("nvim", outside=[root])
        if program is None:
            self.w._post(lambda: self._say(MISSING))
            return
        folder = user_settings()
        folder.mkdir(parents=True, exist_ok=True)
        told, ended = functools.partial(self._told, run), lambda errors: self.w._post(lambda: self._ended(run, errors))
        try:
            client = NeovimClient(arguments(program, Trust().trusts(root)), folder, told, ended)
        except OSError as error:
            why = str(error)
            self.w._post(lambda: self._say(f"Neovim cannot be started: {why}"))
            return
        if not self.w._post(lambda: self._launched(run, client), owed=True):  # a window that closes now ends it
            client.close()

    def _launched(self, run: int, client: NeovimClient) -> None:
        if run != self._run:
            _end(client)
            return
        self._client = client
        session = Session(client, self, self.w._post)
        session.begin(str(self.w.core.workspace.root)).add_done_callback(
            lambda future: self.w._post(lambda: self._begun(run, session, future))
        )
        self._slow_timer = threading.Timer(_SLOW_SECONDS, self.w._post, [lambda: self._slow(run)])
        self._slow_timer.daemon = True
        self._slow_timer.start()

    def _forget_timer(self) -> None:
        """It holds the window."""
        if self._slow_timer is not None:
            self._slow_timer.cancel()
            self._slow_timer = None

    def _slow(self, run: int) -> None:
        if run == self._run and self._client is not None and self._session is None:
            self._say("Neovim is still starting: its configuration may be waiting for something")

    def _begun(self, run: int, session: Session, future) -> None:
        if run != self._run:
            return
        if error := future.exception():
            self._stop()
            self._say(f"Neovim did not start: {error}")
        elif not future.result():
            self._stop()
            self._say("Neovim keys need Neovim 0.10 or newer")
        else:
            self._forget_timer()
            session.own_keys = self._own_keys
            self._session = session
            for path in self.w._documents:
                self.attach(path)
            self.w.nv_there.value = True
            session.show(self.w._path)

    def _ended(self, run: int, errors: list[str]) -> None:
        """By itself: `:qa`, or a crash."""
        if run != self._run:
            return
        self._stop()
        self._say(f"Neovim ended{': ' + errors[-1] if errors else ''}. {AGAIN}")

    def _stop(self) -> None:
        self._run += 1
        self._forget_timer()
        client, self._client = self._client, None
        if self._session is not None:
            for path, document in self.w._documents.items():
                self.choices(path, [], -1)
                self.found(path, [], [])
                editor_keys.give_back(document)
            self._lit.clear()
            self._noted.clear()
            self._session = None
        self.w.nv_there.value = False
        if client is not None:
            _end(client)

    def close(self) -> None:
        """With the window."""
        self._run += 1
        self._forget_timer()
        self._session = None
        if self._client is not None:
            self._client.close()

    # From the window

    def attach(self, path: str) -> None:
        if self._session is not None:
            editor_keys.take(self.w._documents[path], functools.partial(self.key, path))

    def renamed(self, path: str) -> None:
        """Its document stays, under this name: Neovim has another buffer for it."""
        self.attach(path)
        if self._session is not None:
            self._session.forget(self.w._documents)

    def key(self, path: str, kind: str, value: str) -> bool:
        session = self._session
        if session is None or path not in self.w._documents:
            return False
        if self._types_at_several_places(path):
            return False
        if kind == "key" and value in _HISTORY and value not in self._own_keys:
            return self.step_history(_HISTORY[value])
        path = self.w._path or path  # the keyboard may still be in the editor of the file that was in front before
        if session.shown != path:
            session.show(path)
        if (kind, value) == ("key", "Esc") and session.mode == "n":
            self.w._documents[path].close_find()
        return session.key(kind, value)

    def _types_at_several_places(self, path: str) -> bool:
        """The user put several carets, which Neovim does not have: the editor types, until Esc leaves one."""
        document = self.w._documents.get(path)
        return not self._block and document is not None and len(document.selections) > 1

    def step_history(self, step: str) -> bool:
        """Whether Neovim has the history of the file shown."""
        if self._session is None or self.w._path is None or self._session.shown != self.w._path:
            return False
        self._session.step_history(step)
        return True

    def lights_names(self, path: str) -> bool:
        """What is searched has the colour that the uses of a name have."""
        return path in self._lit

    def offers_words(self, path: str) -> bool:
        return path == self._offered

    def show(self, path: str | None) -> None:
        if self._session is not None:
            self._session.show(path)

    def tabs_closed(self) -> None:
        if self._session is not None:
            self._session.forget(self.w.open_files.to_list())

    def edited(self, path: str) -> None:
        if self._session is not None:
            self._session.edited(path)

    def caret_moved(self, path: str | None) -> None:
        if self._session is not None and path is not None:
            self._session.caret_moved(path)

    @property
    def is_on(self) -> bool:
        return self._session is not None

    # From Neovim

    def _told(self, run: int, name: str, said: list) -> None:
        """On the reading thread."""
        if name == "redraw":
            said = [event for event in said if event and event[0] in SCREEN_EVENTS]
            if not said:
                return
        self.w._post(lambda: self._pass_on(run, name, said))

    def _pass_on(self, run: int, name: str, said: list) -> None:
        if run == self._run and self._session is not None:
            self._session.told(name, said)

    def _say(self, text: str) -> None:
        self.w.status.value = text

    say = _say

    def text(self, path: str) -> str:
        return self.w._documents[path].text

    def options(self, path: str) -> Options:
        indent = self.w._indents.get(path)
        width, tabs = (indent.width, indent.tabs) if indent is not None else (4, False)
        return Options(str(self.w.core.workspace.root / path), width, tabs, path in self.w._library)

    def replace(self, path: str, edit: Edit) -> None:
        self.w._documents[path].replace(*edit)

    def placed(self, path: str) -> tuple[Place, Place]:
        selections = self.w._documents[path].selections
        anchor, caret = map(tuple, selections[-1]) if selections else ((0, 0), (0, 0))
        return (caret, caret) if self._types_at_several_places(path) else (anchor, caret)

    def place(self, path: str, shown: Shown) -> None:
        document = self.w._documents[path]
        if self._types_at_several_places(path):
            return
        self._block = bool(shown.block)
        if shown.block:
            downwards = shown.block[-1][0][0] == shown.caret[0]
            editor_keys.select(document, list(shown.block if downwards else shown.block[::-1]))
        elif self.placed(path) != (shown.anchor, shown.caret) or len(document.selections) > 1:
            document.set_caret(*shown.anchor)
            if shown.caret != shown.anchor:
                document.set_caret(*shown.caret, extend=True)

    def scroll(self, path: str, top: int) -> None:
        editor_keys.scroll(self.w._documents[path], top)

    def in_sight(self, path: str) -> tuple[int, int] | None:
        return editor_keys.in_sight(self.w._documents[path])

    def complete(self, path: str) -> None:
        language = self.w.core.languages.for_path(path)
        editor_keys.complete(self.w._documents[path], tuple(language.members) if language is not None else ())

    def mode(self, letter: str, name: str) -> None:
        several = self._session is not None and self._session.shown is not None and self._types_at_several_places(self._session.shown)
        self.w.nv_mode.value = "SEVERAL CARETS" if several else name
        document = self.w._documents.get(self._session.shown) if self._session is not None else None
        if document is not None and letter != "c":
            editor_keys.shape(document, "bar" if several else _SHAPES.get(letter, "block"))

    def command_line(self, text: str | None) -> None:
        if text is not None:
            self._line = text
            self._say(text)
        elif self.w.status.value == self._line:  # else it says already what the command did
            self.w._refresh_status()

    def found(self, path: str, places: list[tuple[int, int, int]], changed: list[tuple[int, str]]) -> None:
        document = self.w._documents.get(path)
        if document is None:
            return
        if places or path in self._lit:
            document.set_uses(places)
        if changed or path in self._noted:
            document.set_line_notes([(line, f"\u2192 {text.strip()}", "info") for line, text in changed])
        for shown, files in ((places, self._lit), (changed, self._noted)):
            files.add(path) if shown else files.discard(path)

    def choices(self, path: str, words: list[str], chosen: int) -> None:
        """One line above the caret, the chosen word in bold."""
        document = self.w._documents.get(path)
        if document is None or (not words and self._offered != path):
            return
        self._offered = path if words else None
        if not words:
            document.end_call_hint()
            return
        shown, at = around([word[:_LONGEST_CHOICE] for word in words], chosen, _CHOICES)
        before = len("  ".join([*shown[:at], ""]).encode()) if at >= 0 else 0
        lit = (before, before + len(shown[at].encode())) if at >= 0 else (0, 0)
        note = f"{chosen + 1} of {len(words)}" if chosen >= 0 else f"{len(words)} words"
        document.set_call_hint(self.placed(path)[1], "  ".join(shown), lit, note)

    def write(self, path: str, text: str, over: bool) -> None:
        name = self._name_of(path)
        if not is_ours(self.w.core.workspace.root, name):
            self._say(f"{name} is not a place in the project")
        elif (file := self.w.core.workspace.root / name).exists() and not over:
            self._say(f"{name} exists already: :w! writes over it")
        elif name in self.w._modified:
            self._say(f"{name} is open and not saved")
        else:
            self._write(file, name, text)

    def _write(self, file: pathlib.Path, name: str, text: str) -> None:
        try:
            save_text(file, text)
            self.w._kept.saved(name)
        except OSError as error:
            self._say(f"cannot write {name}: {error.strerror or error}")
        else:
            self._say(f"{name} is written")

    def save(self, path: str) -> None:
        if path in self.w._library:
            self._say("This file is not the project's: it is not edited here")
        elif path in self.w._documents:
            self.w._save_file(path)
            self.w._tests_after_save([path])

    def reread(self, path: str) -> None:
        """`:e!`: the file as it is on the disk."""
        try:
            text = read_regular(self.w.core.workspace.root / path, _MAX_BYTES, allow_symlink=True).decode("utf-8")
        except (OSError, ValueError) as error:
            self._say(f"cannot read {path}: {error}")
            return
        if path not in self.w._library:
            self.w._changing.replace_text(path, text.replace("\r\n", "\n"))
            self.w._modified.discard(path)
            self.w._refresh_status()

    def close_file(self, path: str) -> None:
        names = self.w.open_files.to_list()
        if path in names:
            self.w.open_files.erase(names.index(path))

    def _name_of(self, path: str) -> str:
        root, file = self.w.core.workspace.root, pathlib.Path(path)
        return file.relative_to(root).as_posix() if file.is_relative_to(root) else str(file)

    def _make(self, name: str) -> str:
        """`:e` of a file that is not there: an empty one, as New File makes. Why there is none, or empty."""
        file = self.w.core.workspace.root / name
        if not is_ours(self.w.core.workspace.root, name):
            return f"{name} is not a place in the project"
        try:
            file.touch(exist_ok=False)
        except OSError as error:
            return f"Could not create {name}: {error.strerror or error}"
        return ""

    def open(self, path: str, at: Place) -> None:
        name = self._name_of(path)
        is_new = not (self.w.core.workspace.root / name).exists()
        if is_new and (why := self._make(name)):
            self._say(why)
            return
        self.w._open(name)
        self.show(self.w._path)  # the tab comes to the front a moment later, the next key may come before
        document = self.w._documents.get(name)
        if document is not None and at != (0, 0):
            document.jump_to(*at)
        if is_new:
            self._say(f"{name} is a new file")

    def lost(self, why: str) -> None:
        _LOGGER.warning(why)
        self._stop()
        self._say(f"{why}: Neovim keys are off. {AGAIN}")


def _end(client: NeovimClient) -> None:
    """It may take a moment: not on the window's thread."""
    threading.Thread(target=client.close, name="candide-neovim-end").start()
