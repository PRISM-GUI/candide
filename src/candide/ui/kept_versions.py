"""The local history as the user sees it: a file's versions among its commits in the Git panel's History tab, or in the
quick list where there is no git; what changed since one; taking one back; and the deleted files."""

from __future__ import annotations

import functools
import itertools
import pathlib

from candide.agents.diffs import unified
from candide.core.files import write_bytes_atomic
from candide.core.local_history import LocalHistory, Version
from candide.core.notebook import is_notebook
from candide.core.project_changes import is_ours
from candide.ui.kept_rows import day, said
from candide.ui.quick_open import distinct


class KeptVersions:
    """Held by the window, `w`. UI thread only."""

    def __init__(self, window):
        self.w = window
        self._keeper = window.core.local_history
        self._shown: dict[str, Version] = {}  # a diff tab's name: the version it compares
        if self._keeper is not None:
            window._unsubscribers.append(self._keeper.observe(lambda: window._post(self._new)))

    @property
    def there(self) -> bool:
        return self._keeper is not None

    def saved(self, path: str) -> None:
        """Any thread."""
        if self._keeper is not None:
            self._keeper.saved(path)

    def moved(self, old: str, new: str) -> None:
        if self._keeper is not None:
            self._keeper.moved(old, new)

    def of(self, path: str, then) -> None:
        """`then(versions)`, newest first."""
        if self._keeper is not None:
            self._read(lambda history: history.versions(path), then)

    def show(self, path: str) -> None:
        """In the quick list."""
        self.of(path, functools.partial(self._offer, path))

    def show_deleted(self) -> None:
        self._read(lambda history: history.gone(), self._offer_deleted)

    def open_diff(self, version: Version) -> None:
        """What changed in the file since `version`."""
        document = self.w._documents.get(version.path)
        compare = functools.partial(_diff, self.w.core.workspace.root, version, document.text if document is not None else None)
        self._read(compare, functools.partial(self._show_diff, version))

    def is_shown(self, key: str) -> bool:
        return key in self._shown

    def take_back_shown(self, key: str) -> None:
        self.take_back(self._shown[key])

    def take_back(self, version: Version) -> None:
        """A file that is there gets the text in the editor, not saved; a deleted one is written again."""
        self._read(lambda history: _text(history, version), functools.partial(self._take_back, version))

    def _read(self, call, then) -> None:
        def answered(future) -> None:
            if not future.cancelled():
                self.w._post(lambda: self._answered(future, then))

        self._keeper.read(call).add_done_callback(answered)

    def _answered(self, future, then) -> None:
        if (error := future.exception()) is not None:
            self.w.status.value = f"The local history cannot be read: {error}"
        else:
            then(future.result())

    def _new(self) -> None:
        if self.w._git.repository:
            self.w._git.log.read_kept()

    def _offer(self, path: str, versions: list[Version]) -> None:
        if not versions:
            self.w.status.value = f"Nothing is kept of {path} yet"
            return
        self._choose([(said(version), functools.partial(self.open_diff, version)) for version in versions])

    def _offer_deleted(self, versions: list[Version]) -> None:
        if not versions:
            self.w.status.value = "No deleted file is kept"
            return
        rows = []
        for at, together in itertools.groupby(versions, key=lambda version: version.time):
            together = list(together)
            if len(together) > 1:
                rows.append((f"All {len(together)} files deleted {day(int(at))}", functools.partial(self._restore_all, together)))
            rows += [(f"{version.path}  {said(version)}", functools.partial(self.take_back, version)) for version in together]
        self._choose(rows)

    def _choose(self, rows: list[tuple[str, object]]) -> None:
        labels = distinct([label for label, _action in rows])
        self.w._quick.choose(list(zip(labels, (action for _label, action in rows))))

    def _restore_all(self, versions: list[Version]) -> None:
        self._read(lambda history: [(version, _text(history, version)) for version in versions], self._write_all)

    def _write_all(self, texts: list[tuple[Version, bytes]]) -> None:
        done = sum(self._write_again(version.path, data) for version, data in texts)
        left = len(texts) - done
        self.w.status.value = f"{done} files are back" + (f"; {left} could not be written" if left else "")

    def _show_diff(self, version: Version, text: str) -> None:
        if not text:
            self.w.status.value = f"{version.path} is as it was then"
            return
        key = self.w._git.show_text_diff(f"{day(int(version.time))} {version.path}", text)
        self._shown[key] = version

    def _take_back(self, version: Version, data: bytes) -> None:
        w, path = self.w, version.path
        if not (w.core.workspace.root / path).exists():
            if self._write_again(path, data):
                w._open(path)
                w.status.value = f"{path} is back"
            return
        if is_notebook(path):
            self._take_back_notebook(version, data)
            return
        w._open(path)
        if path in w._documents and path not in w._library:
            # simplify: PRISM joins an edit to what was typed just before, unless a replace_each stands between; the
            # cost is one Ctrl+Z that does nothing. Upgrade: a call of PRISM's that ends the undo step.
            w._documents[path].replace_each([((0, 0), (0, 0))], "")
            w._replace_text(path, data.decode("utf-8").replace("\r\n", "\n"))
            w.status.value = f"{path} as of {day(int(version.time))}, not saved yet: undo goes back"

    def _take_back_notebook(self, version: Version, data: bytes) -> None:
        """On the disk: its tab reads it again. What it was is kept too, so this can be taken back as well."""
        w, path = self.w, version.path
        file = w.core.workspace.root / path
        if path in w._modified:
            w.status.value = f"Save {path} first: the version takes its place on the disk"
        elif not is_ours(w.core.workspace.root, path):
            w.status.value = f"{path} is not a place in the project"
        else:
            try:
                write_bytes_atomic(file, data, file.stat().st_mode & 0o777)
            except OSError as error:
                w.status.value = f"Could not write {path}: {error.strerror or error}"
                return
            self.saved(path)
            w._open(path)
            w.status.value = f"{path} is as of {day(int(version.time))}: its history has what it was"

    def _write_again(self, path: str, data: bytes) -> bool:
        """Never over a file."""
        file = self.w.core.workspace.root / path
        if not is_ours(self.w.core.workspace.root, path):
            self.w.status.value = f"{path} is not a place in the project"
            return False
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            with open(file, "xb") as new:
                new.write(data)
        except OSError as error:
            self.w.status.value = f"Could not write {path}: {error.strerror or error}"
            return False
        return True


def _text(history: LocalHistory, version: Version) -> bytes:
    found = history.data(version.id)
    if found is None:
        raise ValueError("this version is not kept any more")
    return found[1]


def _diff(root: pathlib.Path, version: Version, now: str | None, history: LocalHistory) -> str:  # worker thread
    before = _text(history, version).decode("utf-8").replace("\r\n", "\n")
    if now is None:
        try:
            now = (root / version.path).read_text(encoding="utf-8", errors="replace") if is_ours(root, version.path) else ""
        except FileNotFoundError:
            now = ""
    return unified(version.path, before, now)
