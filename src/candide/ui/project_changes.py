"""A language server's change that creates, renames or deletes files: shown before it is made, and taken back
as a whole."""

from __future__ import annotations

import functools
import itertools
import logging
import pathlib
from collections.abc import Callable
from typing import NamedTuple

from candide.core.code_model import Change, FileChange
from candide.core.files import when_not_read, write_bytes_atomic
from candide.core.project_changes import described, is_ours, paths_of, refusal, touches_files
from candide.ui.rename import by_file
from candide.ui.search import put_back

_LOGGER = logging.getLogger(__name__)
_TakeBack = Callable[[], bool]  # False: it changed since, and is left


class _Asked(NamedTuple):
    title: str
    changes: list[Change]
    then: Callable[[], None]
    seen: dict[str, bytes | str | None]


class ProjectChanges:
    """Logic thread. Held by the window, `w`: its pc_* fields."""

    def __init__(self, window):
        self.w = window
        self._asked: _Asked | None = None
        self._made: list[tuple[str, _TakeBack]] = []  # by the file it is about, in the order they were made
        window.pc_yes.observe(lambda _clicks: self._accepted())
        window.pc_no.observe(lambda _clicks: setattr(window.pc_popup, "open", False))

    @property
    def can_undo(self) -> bool:
        return bool(self._made)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.widget(w.pc_title), vb.widget(w.pc_text), vb.hstack(lambda: (vb.spacer(), vb.widget(w.pc_no), vb.widget(w.pc_yes)))))

    def make(self, title: str, changes: list[Change], then: Callable[[], None] = lambda: None) -> None:
        """Edits of text are made at once, and are the editor's to undo. `then` follows."""
        if not touches_files(changes):
            self.w._changing.apply_everywhere(changes)
            self.w.status.value = title
            then()
        elif said := self._refusal(changes):
            self.w.status.value = f"{title}: {said}"
        else:
            self._asked = _Asked(title, changes, then, self._seen(changes))
            self.w.pc_title.value = title
            self.w.pc_text.value = described(changes)
            self.w.pc_popup.open = True

    def _refusal(self, changes: list[Change]) -> str:
        return refusal(self.w.core.workspace.root, changes, self.w._modified)

    def _seen(self, changes: list[Change]) -> dict[str, bytes | str | None]:
        return {path: self._content(path) for change in changes for path in paths_of(change)}

    def _content(self, path: str) -> bytes | str | None:
        document, file = self.w._documents.get(path), self.w.core.workspace.root / path
        if document is not None:
            return document.text
        return file.read_bytes() if file.is_file() else None

    def _accepted(self) -> None:
        self.w.pc_popup.open = False
        asked, self._asked = self._asked, None
        if asked is None:
            return
        if self._refusal(asked.changes) or self._seen(asked.changes) != asked.seen:
            self.w.status.value = f"{asked.title}: the files changed meanwhile, try again"
            return
        self._made = []
        try:
            for is_file, some in itertools.groupby(asked.changes, lambda change: isinstance(change, FileChange)):
                (self._change_files if is_file else self._edit_files)(list(some))
        except (OSError, ValueError) as error:
            _LOGGER.exception("%s was not done", asked.title)
            left = self._take_back()
            self.w.status.value = f"{asked.title}: {error}{_left(left) or '; nothing was changed'}"
            return
        self.w._menu_bar.refresh()
        self.w.status.value = f"{asked.title}: done. Undo File Changes, in the Edit menu, takes it back"
        asked.then()

    def undo(self) -> None:
        self.w.status.value = f"The files are as they were{_left(self._take_back())}"
        self.w._menu_bar.refresh()

    def _take_back(self) -> list[str]:
        """The files left as they are now."""
        made, self._made = self._made, []
        return list(dict.fromkeys(path for path, take_back in reversed(made) if not _tried(take_back)))

    def _file(self, path: str) -> pathlib.Path:
        """Asked again before each step: the one before may have put a link in the way."""
        root = self.w.core.workspace.root
        if not is_ours(root, path):
            raise OSError(f"{path} is not the project's")
        return root / path

    def _edit_files(self, edits: list) -> None:
        for path, some in by_file(edits).items():
            document = self.w._documents.get(path)
            self._file(path)
            before = self._content(path)
            self.w._changing.apply_edits(path, some)
            after = self._content(path)
            if document is None:
                self._made.append((path, functools.partial(self._put_back, path, before, after)))
            elif after != before:
                self._made.append((path, lambda document=document, after=after: document.text == after and document.undo()))

    def _put_back(self, path: str, before: bytes, after: bytes) -> bool:
        return not put_back(self.w.core.workspace.root, {path: (before, after)})

    def _change_files(self, changes: list[FileChange]) -> None:
        for change in changes:
            take_back = {"create": self._create, "rename": self._rename, "delete": self._delete}[change.what](change)
            if take_back is not None:
                self._made.append((change.path, take_back))

    def _create(self, change: FileChange) -> _TakeBack | None:
        file = self._file(change.path)
        if file.exists():
            return None
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch(exist_ok=False)
        return functools.partial(self._remove_empty, change.path)

    def _remove_empty(self, path: str) -> bool:
        file = self._file(path)
        if path in self.w._modified or file.read_bytes():
            return False
        self._remove(path)
        return True

    def _rename(self, change: FileChange) -> _TakeBack:
        self._move(change.path, change.new_path)
        return functools.partial(self._move_back, change.path, change.new_path)

    def _move_back(self, old: str, new: str) -> bool:
        if self._file(old).exists():
            return False
        self._move(new, old)
        return True

    def _move(self, old: str, new: str) -> None:
        source, target = self._file(old), self._file(new)
        target.parent.mkdir(parents=True, exist_ok=True)
        when_not_read(lambda: source.rename(target))
        self.w._moves.follow(old, new)

    def _delete(self, change: FileChange) -> _TakeBack | None:
        file = self._file(change.path)
        if not file.exists():
            return None
        content, permissions = file.read_bytes(), file.stat().st_mode & 0o777
        self._remove(change.path)
        return functools.partial(self._restore, change.path, content, permissions)

    def _restore(self, path: str, content: bytes, permissions: int) -> bool:
        file = self._file(path)
        if file.exists():
            return False
        file.parent.mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(file, content, permissions)
        return True

    def _remove(self, path: str) -> None:
        self._file(path).unlink()
        tabs = self.w.open_files.to_list()
        if path in tabs:
            self.w.open_files.erase(tabs.index(path))


def _tried(take_back: _TakeBack) -> bool:
    try:
        return take_back()
    except OSError:
        _LOGGER.exception("a file was not put back")
        return False


def _left(paths: list[str]) -> str:
    return f"; left as they are: {', '.join(paths)}" if paths else ""
