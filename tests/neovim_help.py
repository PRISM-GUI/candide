"""What the Neovim tests share: a real Neovim when there is one, and a window made of plain Python."""

import glob
import pathlib
import queue
import shutil
import time

import pytest

from candide.neovim.client import NeovimClient
from candide.neovim.mirror import lines_of
from candide.neovim.session import Options, Session

NVIM = shutil.which("nvim") or next(iter(glob.glob(str(pathlib.Path.home() / "nvim/*/bin/nvim"))), None)
needs_nvim = pytest.mark.skipif(NVIM is None, reason="no nvim here")


def edited(text, start, end, new):
    data = text.encode()
    lines = data.split(b"\n")

    def offset(place):
        return sum(len(line) + 1 for line in lines[: place[0]]) + place[1]

    return (data[: offset(start)] + new.encode() + data[offset(end) :]).decode()


class PlainWindow:
    """The documents of a window, and what a session asks of it."""

    def __init__(self, folder, **texts):
        self.folder = folder
        self.texts = {name.replace("_", "."): text for name, text in texts.items()}
        self.places = dict.fromkeys(self.texts, ((0, 0), (0, 0)))
        self.blocks = {}
        self.calls = queue.SimpleQueue()
        self.said, self.saved, self.closed, self.opened, self.completed, self.tops = [], [], [], [], [], []
        self.mode_name, self.command = "", None
        self.sight = None
        self.why_lost = None
        self.lit, self.would_be, self.offered, self.written = {}, {}, ([], -1), []
        self.session = None
        self.client = None

    def start(self, *more):
        argv = [NVIM, "--embed", "--headless", "--clean", "-n", *more]
        self.client = NeovimClient(argv, self.folder, lambda *told: self.calls.put(lambda: self.session.told(*told)), lambda _errors: None)
        self.begin(self.client)
        return self

    def begin(self, client):
        self.session = Session(client, self, self.calls.put)
        self.session.begin(str(self.folder)).result(10)

    def until(self, there, seconds=5.0):
        end = time.monotonic() + seconds
        while not there():
            assert time.monotonic() < end, (self.texts, self.places, self.mode_name, self.said)
            try:
                self.calls.get(timeout=0.02)()
            except queue.Empty:
                pass

    def settle(self):
        """Until all is answered and nothing has come for a while. A Neovim that waits for a key answers nothing."""
        end = time.monotonic() + 1.5
        while True:
            try:
                self.calls.get(timeout=0.15)()
            except queue.Empty:
                if not (self.session._waits or self.session._held) or time.monotonic() > end:
                    return

    def type(self, *keys):
        """Texts, and names of keys in brackets: "dd", "[Esc]"."""
        for key in keys:
            named = key.startswith("[") and key.endswith("]") and len(key) > 2
            assert self.session.key(*(("key", key[1:-1]) if named else ("text", key)))
        self.settle()

    def change(self, path, start, end, new):
        """As an agent or a formatter."""
        self.texts[path] = edited(self.texts[path], start, end, new)
        self.session.edited(path)

    def neovims(self, path):
        code = "return vim.api.nvim_buf_get_lines(vim.fn.bufnr('^' .. ... .. '$'), 0, -1, false)"
        return self.client.request("nvim_exec_lua", code, [str(self.folder / path)]).result(5)

    def same(self, path):
        return self.neovims(path) == lines_of(self.texts[path])

    # what the session asks

    def text(self, path):
        return self.texts[path]

    def options(self, path):
        return Options(str(self.folder / path), 4, False, path.startswith("library"))

    def replace(self, path, edit):
        self.texts[path] = edited(self.texts[path], *edit)
        self.session.edited(path)

    def place(self, path, shown):
        self.places[path], self.blocks[path] = (shown.anchor, shown.caret), shown.block
        self.session.caret_moved(path)

    def placed(self, path):
        return self.places[path]

    def scroll(self, _path, top):
        self.tops.append(top)

    def in_sight(self, _path):
        return self.sight

    def complete(self, path):
        self.completed.append(path)

    def mode(self, _letter, name):
        self.mode_name = name

    def command_line(self, text):
        self.command = text

    def found(self, path, places, changed):
        self.lit[path], self.would_be[path] = places, changed

    def choices(self, _path, words, chosen):
        self.offered = words, chosen

    def write(self, path, text, over):
        self.written.append((path, text, over))

    def say(self, text):
        self.said.append(text)

    def save(self, path):
        self.saved.append((path, self.texts[path]))

    def reread(self, path):
        self.texts[path] = (self.folder / path).read_text()

    def close_file(self, path):
        self.closed.append(path)

    def open(self, path, at):
        self.opened.append((path, at))

    def lost(self, why):
        self.why_lost = why
