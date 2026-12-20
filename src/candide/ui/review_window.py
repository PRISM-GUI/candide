"""Reviewing an agent's worktree session: the changed files listed in the Agents panel, and a
review tab per file, an editor on the agent's version with "Keep · Drop" above each change.
Git work runs on the window's command worker; its results are posted to the logic thread."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.agents import review
from candide.agents.review import FileChanges
from candide.agents.worktree import AgentWorktree, working_path
from candide.core.files import read_regular
from candide.ui.review_view import line_changes, list_rows, phantoms

PREFIX = "review:"
ALL_REVIEWED = "All reviewed"
_TABBED = {"modified", "new", "deleted"}
_BINARY_ACTIONS = "[K keep] [D drop]"


@dataclass(frozen=True)
class Snapshot:
    """The session's pending changes, and the agent's text of each file a tab can show (None:
    not UTF-8 text)."""

    files: tuple[FileChanges, ...]
    texts: dict[str, str | None]


def review_key(session_id: int, path: str) -> str:
    return f"{PREFIX}{session_id}:{path}"


def is_review_key(key: str) -> bool:
    return key.startswith(PREFIX)


def path_of(key: str) -> str:
    return key.split(":", 2)[2]


def review_title(key: str) -> str:
    return "⇄ " + pathlib.PurePosixPath(path_of(key)).name


def read_snapshot(root: pathlib.Path, wt: AgentWorktree) -> Snapshot:
    where = working_path(root, wt)
    files = tuple(sorted(review.changes(root, wt), key=lambda file: file.path))
    return Snapshot(files, {f.path: _agent_text(where, f) for f in files if f.kind in _TABBED})


def next_path(before: list[str], gone: str, openable: list[str]) -> str | None:
    """The file to show once `gone` left the list: the next one after it, else the first."""
    after = before[before.index(gone) + 1 :] if gone in before else []
    return next((path for path in after if path in openable), next(iter(openable), None))


def row_label(file: FileChanges, count: int, text: str | None) -> str:
    if file.kind == "unsupported":
        return f"{file.path} — {file.reason}"
    if file.kind == "binary":
        conflict = ", conflict" if file.conflicts else ""
        return f"{file.path} (binary{conflict})   {_BINARY_ACTIONS}"
    return f"{file.path} ({count})" + ("" if text is not None else " — not UTF-8 text")


def _agent_text(where: pathlib.Path, file: FileChanges) -> str | None:
    if file.kind == "deleted":
        return ""
    try:
        return read_regular(where / file.path, review.MAX_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


class ReviewSide:
    """Held by the window, `w`: its rv_* fields, the review tabs' documents, and the session
    under review."""

    def __init__(self, window, highlight: Callable[[str], str]):
        self.w = window
        self._highlight = highlight
        self.documents: dict[str, object] = {}  # review tab key -> the agent's file
        self._read_only: set[str] = set()
        self._unsaved: set[str] = set()
        self._reloading: str | None = None
        self._session: int | None = None
        self._wt: AgentWorktree | None = None
        self._snapshot = Snapshot((), {})
        window.rv_rows.observe_activate(window.rv_rows_source.activate)
        window.rv_keep_all.observe(lambda _clicks: self.keep_all())
        window.rv_discard.observe(lambda _clicks: self._ask_discard())

    def build_section(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.rv_title), vb.spacer(), vb.widget(w.rv_keep_all))),
                vb.tree(w.rv_rows, detail=False),
                vb.visible_if(
                    w.rv_done,
                    lambda: vb.hstack(lambda: (vb.widget(w.rv_done_text), vb.widget(w.rv_discard))),
                ),
            )
        )

    def build_tab(self, vb, key: str) -> None:
        vb.code_editor(self.documents[key], read_only=key in self._read_only)

    def read_only(self, key: str) -> bool:
        return key in self._read_only

    def start(self, session_id: int) -> None:
        w = self.w
        try:
            running = w.core.agents.get(session_id)
        except KeyError:
            return
        if running.worktree is None:
            w.status.value = "only a worktree session can be reviewed"
            return
        if self._session != session_id:
            self.close()
        self._session, self._wt = session_id, running.worktree
        w.rv_title.value = f"Review of {running.worktree.branch}"
        w.rv_active.value = True
        w._reveal_panel("agents")
        self._submit(lambda: None, then=lambda result: self._show(result, open_first=True))

    def refresh(self) -> None:
        if self._wt is not None:
            self._submit(lambda: None, then=self._show)

    def close(self) -> None:
        for key in list(self.documents):
            self._close_tab(key)
        self._session, self._wt = None, None
        self._snapshot = Snapshot((), {})
        self.w.rv_active.value = False

    def header_clicked(self, key: str, tag: int, word: str) -> None:
        if word == "Keep":
            self.keep(path_of(key), tag)
        elif word == "Drop":
            self.drop(path_of(key), tag)

    def keep(self, path: str, index: int) -> None:
        if path in self.w._modified:
            self.w.status.value = f"save or close {path} first"
            return
        self._decide(path, index, review.keep, review.keep_binary)

    def drop(self, path: str, index: int) -> None:
        self._decide(path, index, review.drop, review.drop_binary)

    def keep_all(self) -> None:
        unsaved = sorted({file.path for file in self._snapshot.files} & self.w._modified)
        if unsaved:
            self.w.status.value = f"save or close {', '.join(unsaved)} first"
        elif self._wt is not None:
            root, wt = self.w.core.workspace.root, self._wt
            self._submit(lambda: review.keep_all(root, wt), then=self._kept_all)

    def save(self, key: str) -> bool:
        """Ctrl+S on a review tab writes the agent's file; False for any other tab."""
        if key not in self.documents:
            return False
        if key in self._read_only:
            self.w.status.value = "a deleted file has nothing to save"
            return True
        root, wt, path = self.w.core.workspace.root, self._wt, path_of(key)
        data = self.documents[key].text.encode("utf-8")
        self._unsaved.discard(key)
        self._submit(lambda: review.write_agent_file(root, wt, path, data), then=self._acted)
        return True

    def tabs_closed(self, names: set[str]) -> set[str]:
        """Forgets the review tabs just closed; what is left are the other tabs."""
        for key in [key for key in self.documents if key not in names]:
            self._forget(key)
        return {name for name in names if not is_review_key(name)}

    def _decide(self, path: str, index: int, on_hunk, on_binary) -> None:
        file = next((f for f in self._snapshot.files if f.path == path), None)
        if self._session is not None and review_key(self._session, path) in self._unsaved:
            self.w.status.value = f"save the review of {path} first"
            return
        if file is None or (file.kind != "binary" and not 0 <= index < len(file.hunks)):
            return
        root, wt = self.w.core.workspace.root, self._wt
        if file.kind == "binary":
            self._submit(lambda: on_binary(root, wt, path), then=self._acted)
        else:
            hunk = file.hunks[index]
            self._submit(lambda: on_hunk(root, wt, hunk), then=self._acted)

    def _acted(self, result: tuple[tuple[bool, str], Snapshot]) -> None:
        (ok, message), snapshot = result
        if not ok:
            self.w.status.value = message
        self._show((None, snapshot))

    def _kept_all(self, result: tuple[tuple[int, list[str]], Snapshot]) -> None:
        (count, left), snapshot = result
        listed = f"; left: {', '.join(left)}" if left else ""
        self.w.status.value = f"kept {count} change{'s' if count != 1 else ''}{listed}"
        self._show((None, snapshot))

    def _show(self, result: tuple[object, Snapshot], open_first: bool = False) -> None:
        _, snapshot = result
        before = [file.path for file in self._snapshot.files]
        self._snapshot = snapshot
        self._show_rows()
        gone = self._update_tabs()
        openable = self._openable()
        target = next(iter(openable), None) if open_first else None
        if gone:
            target = next_path(before, gone[0], openable)
        if target is not None:
            self._open(target)

    def _openable(self) -> list[str]:
        texts = self._snapshot.texts
        return [f.path for f in self._snapshot.files if texts.get(f.path) is not None]

    def _show_rows(self) -> None:
        w = self.w
        files = self._snapshot.files
        rows = [self._row(file, count) for file, (_, count) in zip(files, list_rows(list(files)))]
        w.rv_rows_source.show_rows(rows, [self._opener(file.path) for file in files])
        w.rv_rows.refresh()
        w.rv_done.value = not files

    def _row(self, file: FileChanges, count: int) -> tuple[str, list[tuple[str, Callable[[], None]]]]:
        label = row_label(file, count, self._snapshot.texts.get(file.path))
        if file.kind != "binary":
            return label, []
        return label, [("K", lambda: self.keep(file.path, 0)), ("D", lambda: self.drop(file.path, 0))]

    def _opener(self, path: str) -> Callable[[], None]:
        return lambda: self._open(path) if path in self._openable() else None

    def _update_tabs(self) -> list[str]:
        """Refills the open review tabs; closes those whose file has no pending change left."""
        openable = set(self._openable())
        gone = []
        for key in list(self.documents):
            if path_of(key) in openable:
                self._fill(key)
            else:
                gone.append(path_of(key))
                self._close_tab(key)
        return gone

    def _open(self, path: str) -> None:
        w = self.w
        key = review_key(self._session, path)
        if key not in self.documents:
            self._new_document(key, path)
        self._fill(key)
        if key in w.open_files.to_list():
            w.current_file.value = key
        else:
            w.open_files.push(key)

    def _new_document(self, key: str, path: str) -> None:
        document = self.w.new_document(self._snapshot.texts[path])
        document.set_language(self._highlight(path))
        document.observe(lambda *_: self._edited(key))
        document.set_phantom_click(lambda tag, word: self.header_clicked(key, tag, word))
        self.documents[key] = document
        if self._kind(path) == "deleted":
            self._read_only.add(key)

    def _fill(self, key: str) -> None:
        path = path_of(key)
        document, text = self.documents[key], self._snapshot.texts[path]
        file = next(f for f in self._snapshot.files if f.path == path)
        if key not in self._unsaved and document.text != text:
            self._reload(key, text)
        document.set_phantom_lines(phantoms(file, text.count("\n") + 1))
        document.set_line_changes(line_changes(file), tint=True)

    def _kind(self, path: str) -> str:
        return next(f.kind for f in self._snapshot.files if f.path == path)

    def _reload(self, key: str, text: str) -> None:
        self._reloading = key
        try:
            self.documents[key].set_text(text)
        finally:
            self._reloading = None

    def _edited(self, key: str) -> None:
        if key != self._reloading:
            self._unsaved.add(key)

    def _close_tab(self, key: str) -> None:
        names = self.w.open_files.to_list()
        if key in names:
            self.w.open_files.erase(names.index(key))
        self._forget(key)

    def _forget(self, key: str) -> None:
        self.documents.pop(key, None)
        self._read_only.discard(key)
        self._unsaved.discard(key)

    def _ask_discard(self) -> None:
        if self._session is not None:
            self.w._agents.ask_discard(self._session, after=self.close)

    def _submit(self, call, then) -> None:
        """Runs `call` then reads the session again, both on the command worker; `then` gets
        (what `call` returned, the new Snapshot) on the logic thread."""
        w, root, wt = self.w, self.w.core.workspace.root, self._wt
        future = w._runner.submit(lambda: (call(), read_snapshot(root, wt)))
        future.add_done_callback(lambda done: w._post(lambda: self._done(done, wt, then)))

    def _done(self, future, wt: AgentWorktree, then) -> None:
        if wt is not self._wt:
            return
        try:
            result = future.result()
        except Exception as error:
            self.w.status.value = f"review: {error}"
            return
        then(result)
