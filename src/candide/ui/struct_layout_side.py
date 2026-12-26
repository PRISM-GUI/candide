"""Show Structure Layout: where each field of the structure at the caret lies, said at the end of its line, and again after each edit
until it is asked once more. Held by the window, `w`. Logic thread, but where it is said."""

from __future__ import annotations

import functools
import threading

from candide.core import struct_layout
from candide.core.struct_layout import Layout, NoLayout

_REST_SECONDS = 0.4  # without an edit


class StructLayoutSide:
    def __init__(self, window):
        self.w = window
        self._shown: dict[str, Layout] = {}
        self._waits: dict[str, threading.Timer] = {}

    def toggle(self) -> None:
        path, document = self.w._path, self.w._documents.get(self.w._path)
        if document is None:
            self.w.status.value = "Open a C or C++ file first"
            return
        self._ask(path, document.caret[0], leaves=True)

    def edited(self, path: str) -> None:
        if path in self._shown:
            self._forget_wait(path)
            wait = self._waits[path] = threading.Timer(_REST_SECONDS, lambda: self.w._post(functools.partial(self._again, path)))
            wait.daemon = True
            wait.start()

    def _forget_wait(self, path: str) -> None:
        if (wait := self._waits.pop(path, None)) is not None:
            wait.cancel()

    def _again(self, path: str) -> None:
        if (layout := self._shown.get(path)) is not None:
            self._ask(path, layout.line, leaves=False, name=layout.name)

    def closed(self, paths: set[str]) -> None:
        for path in paths:
            self._shown.pop(path, None)
            self._forget_wait(path)

    def _ask(self, path: str, line: int, leaves: bool, name: str = "") -> None:
        version = self._version(path)
        asked = self.w._runner.submit(struct_layout.layout_at, self.w.core.code_model, path, line, name)
        asked.add_done_callback(lambda done: self.w._post(functools.partial(self._answered, path, version, leaves, done)))

    def _version(self, path: str) -> int | None:
        document = self.w.core.documents.get(path)
        return document.version if document is not None else None

    def _answered(self, path: str, version: int | None, leaves: bool, done) -> None:
        if path not in self.w._documents or version != self._version(path):
            return
        before = self._shown.get(path)
        if (error := done.exception()) is not None:
            if leaves:
                self.w.status.value = str(error) if isinstance(error, NoLayout) else "The language server did not answer"
            return  # an edit that is not finished: what was said stays until the text is whole again
        layout = done.result()
        if leaves and before is not None and before.name == layout.name:
            del self._shown[path]
            self.w._documents[path].set_line_notes([])
            return
        self._shown[path] = layout
        self.w._documents[path].set_line_notes(struct_layout.notes_of(layout))
        if leaves:
            self.w.status.value = f"{layout.name}: {struct_layout.summary(layout)}"
