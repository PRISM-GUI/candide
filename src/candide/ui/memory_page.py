"""The bytes of the program one debugs, in a tab: a value's, or what a pointer leads to. Read again at each stop, with what changed marked."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import prism

from candide.core.hex_dump import differences, hex_dump
from candide.dap.memory import MOST_SHOWN
from candide.ui.file_page import FilePage

_PATIENCE = 60


class MemoryPage(FilePage):
    def __init__(self, window, expression: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, expression, number, worker)
        self._count, self._address, self._data = 0, 0, b""
        self.document = window.new_document("")
        self.more = self._make("more", prism.link("Show twice as much"))
        self.more.observe(lambda _clicks: self._read_more())
        self.read()

    def build(self, vb) -> None:
        vb.vstack(lambda: (
            vb.hstack(lambda: (vb.widget(self.note), vb.widget(self.more), vb.spacer())),
            vb.code_editor(self.document, read_only=True, minimap=False),
        ))

    def read(self) -> None:
        debugger, count = self.w.core.debugger, self._count
        self.later(lambda: debugger.memory(self.path, count).result(_PATIENCE), self._shown)

    def stopped(self, _is_shown: bool) -> None:
        self.read()

    def chosen(self) -> None:
        """It is read at each stop."""

    def _read_more(self) -> None:
        self._count = min(2 * len(self._data), MOST_SHOWN)
        self.read()

    def _shown(self, done) -> None:
        if done.exception() is not None:
            self.note.value = str(done.exception())
            return
        memory = done.result()
        size = f", {memory.size} bytes" if memory.size else ""
        self.note.value = f"{memory.about or 'Memory'}{size}, at {memory.address:#x}"
        lines = hex_dump(memory.address, memory.data)
        changed = differences(self._data, memory.data, memory.address) if memory.address == self._address else []
        if memory.data != self._data or memory.address != self._address:
            self._address, self._data = memory.address, memory.data
            self.document.set_text("\n".join(lines))
        self.document.set_changed_words(changed)
        self.document.set_line_changes([(line, 1, "modified") for line in dict.fromkeys(line for line, _begin, _end in changed)], tint=True)
