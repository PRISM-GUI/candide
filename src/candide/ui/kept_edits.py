"""The edits not saved and the open tabs, kept every few seconds for a Candide that is killed, and brought back the next time."""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import pathlib
import threading
import time

from candide.core.files import save_text, write_atomic, write_bytes_atomic
from candide.core.notebook import is_notebook
from candide.core.unsaved_texts import Kept, UnsavedTexts, digest_of, digest_of_data
from candide.ui.editor_keys import undone_apart
from candide.ui.offers import Offer

_LOGGER = logging.getLogger(__name__)
_EVERY = 2.0  # seconds
_SLOWER = 20  # a file that took a second to write waits that many before the next time
_OPENED_AFTER = 10.0  # seconds: the files of last time did not end Candide
_LAST_SECONDS = 5.0
_SHOWN_NAMES = 3


class KeptEdits:
    """Held by the window, `w`. The files are written on a thread of its own; the rest is the window's."""

    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root
        self._texts = UnsavedTexts(self._root)
        self._seen: dict[str, int] = {}  # of each kept file, which of its texts
        self._bases: dict[str, str] = {}
        self._not_before: dict[str, float] = {}
        self._left: set[str] = set()  # saved, or closed without: since the last look
        self._lock = threading.Lock()
        self._layout = ""
        self._stopped = threading.Event()
        self._dropped = False
        self._thread = threading.Thread(target=self._watch, name="candide-unsaved", daemon=True)

    def start(self, reopen) -> None:
        """Before the window shows. `reopen` opens the files of the last time; asked first when they may be what ended Candide."""
        if self._texts.opening():
            self.w._offers.make(Offer(
                "reopen_files", "Candide ended while it opened the files of last time.", "Open Them", lambda: self._as_it_was(reopen),
                "Not Now", kept=False, refuse=lambda: self._bring_back(ask=True),
            ))
        else:
            self._as_it_was(reopen)
        self._thread.start()

    def _as_it_was(self, reopen) -> None:
        reopen()
        self._bring_back()

    def changed(self, path: str) -> None:
        """It has edits not saved, or none any more."""
        if path not in self.w._modified:
            with self._lock:
                self._left.add(path)

    def drop(self) -> None:
        """The user closes without saving."""
        self._dropped = True

    def stop(self) -> None:
        self._stopped.set()
        if self._thread.is_alive():
            self._thread.join(_LAST_SECONDS)
        if not self._thread.is_alive():
            self._look(last=True)
            self._texts.opened()

    # On its own thread

    def _watch(self) -> None:
        opened_at = time.monotonic() + _OPENED_AFTER
        while not self._stopped.wait(_EVERY):
            try:
                self._look()
                self._keep_layout()
                if opened_at and time.monotonic() > opened_at:
                    self._texts.opened()
                    opened_at = 0.0
            except OSError as error:
                _LOGGER.warning("edits that are not saved are not kept: %s", error)

    def _look(self, last: bool = False) -> None:
        modified = set() if self._dropped else set(self.w.unsaved_files())
        with self._lock:
            left, self._left = self._left, set()
        for path in (left | self._seen.keys()) - (modified - left):
            self._forget(path)
        for path in modified:
            if last or time.monotonic() >= self._not_before.get(path, 0.0):
                self._keep(path, last)

    def _forget(self, path: str) -> None:
        self._texts.forget(path)  # first: until the text is gone from the disk, it is forgotten again, every look
        for known in (self._seen, self._bases, self._not_before):
            known.pop(path, None)

    def _keep(self, path: str, last: bool) -> None:
        began = time.monotonic()
        number = self._number(path)
        if number is None or number == self._seen.get(path):
            return
        if (data := self._data(path, last)) is None:
            return
        base = self._bases.setdefault(path, digest_of(self._root / path))
        self._texts.keep(Kept(path, data, base))
        self._seen[path] = number
        self._not_before[path] = began + _SLOWER * (time.monotonic() - began)

    def _number(self, path: str) -> int | None:
        if self.w._notebooks.has(path):
            return self.w._notebooks.edits_of(path)
        document = self.w.core.documents.get(path)
        return document.version if document is not None else None

    def _data(self, path: str, last: bool) -> bytes | None:
        if self.w._notebooks.has(path):  # a notebook is changed in place: read between two turns of the window
            notebooks = self.w._notebooks
            return notebooks.data_of(notebooks.frozen(path) if last else self._asked(functools.partial(notebooks.frozen, path)))
        document = self.w.core.documents.get(path)
        return document.text.encode("utf-8", "surrogatepass") if document is not None else None

    def _asked(self, call):
        """What it says on the window's thread; None when the window has no time for it, or ends."""
        answer: concurrent.futures.Future = concurrent.futures.Future()

        def run() -> None:
            if answer.set_running_or_notify_cancel():
                try:
                    answer.set_result(call())
                except Exception as error:
                    answer.set_exception(error)

        self.w._post(run)
        while not self._stopped.is_set():
            try:
                return answer.result(0.1)
            except concurrent.futures.TimeoutError:
                continue
        answer.cancel()
        return None

    def _keep_layout(self) -> None:
        folder = self.w.core.persist_dir
        text = self._asked(self.w._kept_layout.layout_text) if folder is not None else None
        if text is not None and text != self._layout:
            write_atomic(folder / "layout.kept", text)
            self._layout = text

    # What comes back

    def _bring_back(self, ask: bool = False) -> None:
        """At once where the file is as it was, unless `ask`; the others on a click."""
        clean, asked = [], []
        for kept in self._texts.all():
            now = digest_of(self._root / kept.path)
            if now == digest_of_data(kept.data):
                self._texts.forget(kept.path)
            else:
                (clean if now and now == kept.base and not ask else asked).append(kept)
        if clean:
            self.w._post(lambda: self._bring_all(clean))
            said = f"The edits of {_named(clean)}, which were not saved when Candide ended, are back."
            self.w._offers.make(Offer("edits_back", said, "Save", lambda: self._save(clean), "OK", kept=False))
        if asked:
            since = "" if ask else ", and changed since"
            said = f"{_named(asked)} had edits of yours that were not saved when Candide ended{since}."
            self.w._offers.make(Offer(
                "edits_kept", said, "Bring My Edits Back", lambda: self._bring_all(asked), "Drop Them", kept=False,
                refuse=lambda: [self._texts.forget(kept.path) for kept in asked],
            ))

    def _bring_all(self, found: list[Kept]) -> None:
        for kept in found:
            try:
                self._bring(kept)
            except (OSError, ValueError) as error:
                _LOGGER.warning("the edits of %s are not back: %s", kept.path, error)
                self.w.status.value = f"The edits of {kept.path} cannot be brought back: {error}"

    def _bring(self, kept: Kept) -> None:
        """As one step to take back, over what the file is now."""
        w, file = self.w, (self._root / kept.path).resolve()
        if not file.is_relative_to(self._root.resolve()):
            raise OSError("it is a link to a file outside the project")
        if not file.exists():
            _made_again(file, kept)
        if is_notebook(kept.path):
            w._notebooks.bring_back(kept.path, kept.data)
            return
        w._open(kept.path, recent=False, focus=False)
        document = w._documents.get(kept.path)
        if document is None:
            raise OSError("it does not open as text")
        text = document.text
        with undone_apart(document):
            document.replace((0, 0), (text.count("\n"), len(text.rpartition("\n")[2].encode())), kept.data.decode("utf-8", "surrogatepass"))

    def _save(self, brought: list[Kept]) -> None:
        for path in {kept.path for kept in brought} & self.w._modified:
            self.w._save_file(path)


def _made_again(file: pathlib.Path, kept: Kept) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    if is_notebook(kept.path):
        write_bytes_atomic(file, kept.data, 0o644)
    else:
        save_text(file, kept.data.decode("utf-8", "surrogatepass"))


def _named(found: list[Kept]) -> str:
    names = [kept.path for kept in found]
    shown = names if len(names) <= _SHOWN_NAMES else [*names[: _SHOWN_NAMES - 1], f"{len(names) - _SHOWN_NAMES + 1} more"]
    return " and ".join(filter(None, [", ".join(shown[:-1]), shown[-1]]))
