"""Reviewing an agent's worktree session: the changed files listed in the Agents panel, and a
review tab per file, an editor on the agent's version with "Keep · Drop" above each change.
Git work runs on the window's command worker; its results are posted to the logic thread."""

from __future__ import annotations

import pathlib
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass

from candide.agents import remote, review
from candide.agents.review import FileChanges
from candide.agents.worktree import AgentWorktree, working_path
from candide.core.files import read_regular
from candide.core.notebook import is_notebook
from candide.core.ssh import SshError
from candide.ui.cell_colours import colour
from candide.ui.fitted_lists import fitted_tree
from candide.ui.review_view import Shown, change_block, hunk_at, line_changes, phantoms, shown

PREFIX = "review:"
ALL_REVIEWED = "All reviewed"
_TABBED = {"modified", "new", "deleted"}
_BINARY_ACTIONS = "[K keep] [D drop]"
WORKING = "the agent is working"
_MOST_FILES = 12  # rows of the changed files' list: as many as it has, up to what it had, for the chat to keep its own


@dataclass(frozen=True)
class Snapshot:
    """The session's pending changes, and the agent's text of each file a tab can show (None:
    not UTF-8 text)."""

    files: tuple[FileChanges, ...]
    texts: dict[str, str | None]
    views: dict[str, Shown]  # of each that is text
    stale: str = ""  # why it may not be what the agent has now


def review_key(label: int | str, path: str) -> str:
    """`label`: the session's id, or a leftover worktree's name, quoted so that it holds no ':'
    and the first ':' after it starts the path, whatever either holds."""
    return f"{PREFIX}{urllib.parse.quote(str(label), safe='')}:{path}"


def is_review_key(key: str) -> bool:
    return key.startswith(PREFIX)


def path_of(key: str) -> str:
    return key.removeprefix(PREFIX).split(":", 1)[1]


def review_title(key: str) -> str:
    return "± " + pathlib.PurePosixPath(path_of(key)).name


def read_snapshot(root: pathlib.Path, wt: AgentWorktree) -> Snapshot:
    where, stale = working_path(root, wt), ""
    try:
        remote.bring(root, wt)
    except SshError as error:
        stale = f"{error}. This is what was brought here before"
    files = tuple(sorted(review.changes(root, wt), key=lambda file: file.path))
    texts = {f.path: _agent_text(where, f) for f in files if f.kind in _TABBED}
    return Snapshot(files, texts, {f.path: shown(f, text) for f in files if (text := texts.get(f.path)) is not None}, stale)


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


def _block_count(document) -> int:
    return document.text.count("\n") + 1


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
        self._aside = window.new_document("")  # shown nowhere: a notebook's colours are read in it
        self.documents: dict[str, object] = {}  # review tab key -> the agent's file
        self._loaded: dict[str, str] = {}  # review tab key -> the agent's text it was loaded from
        self._read_only: set[str] = set()
        self._unsaved: set[str] = set()
        self._shown: set[str] = set()  # the review tabs shown; a closed unsaved one keeps its document
        self._reloading: str | None = None
        self._session: int | str | None = None  # a session's id, or a leftover's name
        self._wt: AgentWorktree | None = None
        self._root = window.core.workspace.root  # of the project it works for: a worker's may be another one
        self._snapshot = Snapshot((), {}, {})
        window.rv_rows.observe_activate(window.rv_rows_source.activate)
        window.rv_keep_all.observe(lambda _clicks: self.keep_all())
        window.rv_discard.observe(lambda _clicks: self._ask_discard())

    def build_section(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.rv_title), vb.spacer(), vb.widget(w.rv_keep_all))),
                fitted_tree(vb, w.rv_rows, _MOST_FILES, detail=False),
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

    def start(self, which: int | AgentWorktree) -> None:
        """Reviews a session, by id, or a leftover worktree."""
        w = self.w
        label, wt, root = self._resolve(which)
        if wt is None:
            w.status.value = "only a worktree session can be reviewed"
            return
        if self._session != label:
            if pending := self._pending_edits():
                w.status.value = f"save the review of {', '.join(pending)} first"
                return
            self.close()
        self._session, self._wt, self._root = label, wt, root
        w.rv_title.value = f"Review of {wt.branch}" + ("" if self._own() else f" in {root.name}")
        w.rv_active.value = True
        w._reveal_panel("agents")
        self._submit(lambda: None, then=lambda result: self._show(result, open_first=True))

    def refresh(self) -> None:
        if self._wt is not None:
            self._submit(lambda: None, then=self._show)

    def turn_ended(self, label: int | str) -> None:
        """The agent of session `label` finished its turn: what it changed shows."""
        if label == self._session:
            self.refresh()

    def end(self, label: int | str) -> None:
        """The session or leftover `label` goes away: its review ends."""
        if label == self._session:
            self.close()

    def close(self) -> None:
        """Ends the review. Its tabs close; edits never saved are dropped, and the status says
        which, since they belong to a worktree that may be gone."""
        lost = self.unsaved_paths()
        for key in list(self.documents):
            self._unsaved.discard(key)
            self._close_tab(key)
        if lost:
            self.w.status.value = f"review ended; unsaved edits dropped in {', '.join(lost)}"
        self._session, self._wt = None, None
        self._snapshot = Snapshot((), {}, {})
        self.w.rv_active.value = False

    def header_clicked(self, key: str, tag: int, word: str) -> None:
        if word == "Keep":
            self.keep(path_of(key), tag)
        elif word == "Drop":
            self.drop(path_of(key), tag)

    def keep(self, path: str, index: int) -> None:
        if path in self._modified():
            self.w.status.value = f"save or close {path} first"
            return
        self._decide(path, index, review.keep, lambda result: self._kept(path, result))

    def keep_file(self, path: str) -> None:
        """Every change of one file."""
        if path in self._modified():
            self.w.status.value = f"save or close {path} first"
            return
        self._decide(path, None, review.keep_file, lambda result: self._kept(path, result))

    def drop(self, path: str, index: int) -> None:
        if self._working():
            self.w.status.value = WORKING
            return
        self._decide(path, index, review.drop)

    def drop_file(self, path: str) -> None:
        if self._working():
            self.w.status.value = WORKING
            return
        self._decide(path, None, review.drop_file)

    def keep_all(self) -> None:
        unsaved = sorted({file.path for file in self._snapshot.files} & self._modified())
        if reviewed := self._pending_edits():
            self.w.status.value = f"save the review of {', '.join(reviewed)} first"
        elif unsaved:
            self.w.status.value = f"save or close {', '.join(unsaved)} first"
        elif self._wt is not None:
            root, wt, seen = self._root, self._wt, self._snapshot.files
            self._submit(lambda: review.keep_all(root, wt, seen), then=self._kept_all)

    def save(self, key: str) -> bool:
        """Ctrl+S on a review tab writes the agent's file; False for any other tab."""
        if key not in self.documents:
            return False
        if key in self._read_only:
            self.w.status.value = "a notebook is not changed here" if is_notebook(path_of(key)) else "a deleted file has nothing to save"
            return True
        if self._working():
            self.w.status.value = WORKING
            return True
        root, wt, path = self._root, self._wt, path_of(key)
        text = self.documents[key].text
        data, loaded = text.encode("utf-8"), self._loaded[key].encode("utf-8")
        self._submit(
            lambda: review.write_agent_file(root, wt, path, data, loaded),
            then=lambda result: self._saved(key, text, result),
        )
        return True

    def discard(self, key: str) -> None:
        """Drops a review tab's unsaved edits: it shows the agent's file as it is now."""
        self._unsaved.discard(key)
        self.refresh()

    def keep_at_caret(self) -> None:
        self._at_caret(self.keep)

    def drop_at_caret(self) -> None:
        self._at_caret(self.drop)

    def step(self, forward: bool) -> None:
        """Moves the caret of the shown review tab to the next change, or the previous one."""
        if (shown := self._shown_file()) is None:
            return
        document, file = shown
        block = change_block(file, document.caret[0], _block_count(document), forward)
        if block is not None:
            document.jump_to(block, 0)
        elif (neighbour := self._neighbour(file.path, forward)) is not None:
            self._open(neighbour)
            self._caret_on_first_change(neighbour, forward)
        else:
            self.w.status.value = f"no change {'below' if forward else 'above'} the caret"

    def unsaved_paths(self) -> list[str]:
        return sorted(path_of(key) for key in self._unsaved)

    def is_unsaved(self, key: str) -> bool:
        return key in self._unsaved

    def reviewing(self, label: int | str) -> bool:
        """Whether the session or leftover `label` is under review."""
        return self._session == label

    def tabs_closed(self, names: set[str]) -> set[str]:
        """Forgets the review tabs just closed, but keeps the edits of one never saved, as the
        window does for a file; what is left are the other tabs."""
        for key in [key for key in self._shown if key not in names]:
            self._closed(key)
        return {name for name in names if not is_review_key(name)}

    def _neighbour(self, path: str, forward: bool) -> str | None:
        """The listed file a review tab can show after `path` (`forward`), else before it."""
        openable = self._openable()
        if path not in openable:
            return None
        index = openable.index(path) + (1 if forward else -1)
        return openable[index] if 0 <= index < len(openable) else None

    def _caret_on_first_change(self, path: str, forward: bool) -> None:
        """On the first change of `path` coming from above (`forward`), else on its last one."""
        document = self.documents[review_key(self._session, path)]
        file = self._snapshot.views[path].changes
        count = _block_count(document)
        block = change_block(file, -1 if forward else count, count, forward)
        if block is not None:
            document.jump_to(block, 0)

    def _at_caret(self, act: Callable[[str, int], None]) -> None:
        if (shown := self._shown_file()) is None:
            return
        document, file = shown
        index = hunk_at(file, document.caret[0])
        if index is None:
            self.w.status.value = "no change at or below the caret"
        else:
            act(file.path, index)

    def _shown_file(self) -> tuple[object, FileChanges] | None:
        """The shown review tab's document and changes; None, saying so, for any other tab."""
        key = self.w.current_file.value
        file = next((f for f in self._snapshot.files if key == review_key(self._session, f.path)), None)
        if file is None or key not in self.documents:
            self.w.status.value = "open a review tab first"
            return None
        return self.documents[key], self._snapshot.views[file.path].changes

    def _pending_edits(self) -> list[str]:
        """The listed files whose review has unsaved edits. A kept buffer whose file left the
        list blocks nothing: nothing reopens it, and it is dropped, named, when the review ends."""
        listed = {file.path for file in self._snapshot.files}
        return sorted(path_of(key) for key in self._unsaved if path_of(key) in listed)

    def _working(self) -> bool:
        return isinstance(self._session, int) and self.w._agents.is_busy(self._session)

    def _decide(self, path: str, index: int | None, act, then=None) -> None:
        """`index`: of the change; None for the whole file."""
        file = next((f for f in self._snapshot.files if f.path == path), None)
        if self._session is not None and review_key(self._session, path) in self._unsaved:
            self.w.status.value = f"save the review of {path} first"
            return
        if file is None or (index is not None and not 0 <= index < len(file.hunks)):
            return
        root, wt, then = self._root, self._wt, then or self._acted
        together = self._snapshot.views[path].together(index) if index is not None else ()
        what = [file.hunks[each] for each in together] or [file]
        self._submit(lambda: act(root, wt, *what), then=then)

    def _saved(self, key: str, text: str, result: tuple[tuple[bool, str], Snapshot]) -> None:
        """Saved: no longer unsaved, unless the user typed meanwhile; refused: still unsaved."""
        (ok, _), _ = result
        document = self.documents.get(key)
        if ok and document is not None:
            self._loaded[key] = text
            if document.text == text:
                self._unsaved.discard(key)
        self._acted(result)

    def _acted(self, result: tuple[tuple[bool, str], Snapshot]) -> None:
        (ok, message), snapshot = result
        if not ok:
            self.w.status.value = message
        self._show((None, snapshot))

    def _kept(self, path: str, result: tuple[tuple[bool, str], Snapshot]) -> None:
        (ok, _), _ = result
        self._acted(result)
        if ok and (note := self._unsaved_note([path])):
            self.w.status.value = note

    def _kept_all(self, result: tuple[review.KeptAll, Snapshot]) -> None:
        kept, snapshot = result
        said = [f"kept {kept.count} change{'s' if kept.count != 1 else ''}"]
        if kept.left:
            said.append("left: " + ", ".join(f"{path} ({why})" for path, why in kept.left))
        if note := self._unsaved_note(kept.written):
            said.append(note)
        self._show((None, snapshot))
        self.w.status.value = "; ".join(said)

    def _unsaved_note(self, written: list[str]) -> str:
        """Keep checked the user's buffers before writing, in the background: one modified since
        lacks what was kept, and saving it would silently erase it."""
        stale = sorted(set(written) & self._modified())
        if not stale:
            return ""
        whose = "its" if len(stale) == 1 else "their"
        return f"kept into {', '.join(stale)} on disk; {whose} unsaved edits do not include it"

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
        if snapshot.stale:
            self.w.status.value = snapshot.stale

    def _openable(self) -> list[str]:
        texts = self._snapshot.texts
        return [f.path for f in self._snapshot.files if texts.get(f.path) is not None]

    def _show_rows(self) -> None:
        w = self.w
        files = self._snapshot.files
        w.rv_rows_source.show_rows([self._row(file) for file in files], [self._opener(file.path) for file in files])
        w.rv_rows.refresh()
        w.rv_done.value = not files

    def _row(self, file: FileChanges) -> tuple[str, list[tuple[str, Callable[[], None]]]]:
        view = self._snapshot.views.get(file.path)
        label = row_label(file, len(view.decisions()) if view else len(file.hunks), self._snapshot.texts.get(file.path))
        if file.kind == "unsupported":
            return label, []
        return label, [("K", lambda: self.keep_file(file.path)), ("D", lambda: self.drop_file(file.path))]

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
                if key in self._shown:
                    gone.append(path_of(key))
                self._close_tab(key)
        return gone

    def _open(self, path: str) -> None:
        w = self.w
        key = review_key(self._session, path)
        if new := key not in self.documents:
            self._new_document(key, path)
        self._fill(key)
        if new and is_notebook(path):  # its first line is hidden, and a caret opens what hides it
            self._caret_on_first_change(path, forward=True)
        self._shown.add(key)
        if key in w.open_files.to_list():
            w.current_file.value = key
        else:
            w.open_files.push(key)

    def _new_document(self, key: str, path: str) -> None:
        document = self.w.new_document(self._snapshot.texts[path])
        document.set_language(self._snapshot.views[path].language or self._highlight(path))
        document.observe(lambda *_: self._edited(key))
        document.set_phantom_click(lambda tag, word: self.header_clicked(key, tag, word))
        self.documents[key] = document
        if self._kind(path) == "deleted" or is_notebook(path):  # it shows cells, not the lines of the file
            self._read_only.add(key)

    def _fill(self, key: str) -> None:
        """Shows the agent's file and its changes, unless the tab has unsaved edits: its phantom
        lines and bars follow those edits on their own, and ones read from the file on disk
        would land on the wrong lines of the edited text."""
        if key in self._unsaved:
            return
        path = path_of(key)
        document, text = self.documents[key], self._snapshot.texts[path]
        view = self._snapshot.views[path]
        self._loaded[key] = text
        if document.text != view.text:
            self._reload(key, view.text)
        document.set_phantom_lines(phantoms(view))
        document.set_line_changes(line_changes(view.changes), tint=True)
        if is_notebook(path):
            document.set_folds(view.folds)
            colour(document, self._aside, view.language or self._highlight(path), view.code)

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
        if key in self._shown:
            self._closed(key)
        elif key not in self._unsaved:
            self._forget(key)

    def _closed(self, key: str) -> None:
        self._shown.discard(key)
        if key in self._unsaved:
            # Posted: the dock redraws the status for the next tab after this.
            self.w._post(lambda: setattr(
                self.w.status, "value", f"the review of {path_of(key)} has unsaved edits; buffer kept"
            ))
        else:
            self._forget(key)

    def _forget(self, key: str) -> None:
        self._shown.discard(key)
        self.documents.pop(key, None)
        self._loaded.pop(key, None)
        self._read_only.discard(key)
        self._unsaved.discard(key)

    def _ask_discard(self) -> None:
        if isinstance(self._session, int):
            self.w._agents.ask_discard(self._session)
        elif self._wt is not None:
            self.w._agents.ask_discard_leftover(self._wt)

    def _resolve(self, which: int | AgentWorktree) -> tuple[int | str, AgentWorktree | None, pathlib.Path]:
        own = self.w.core.workspace.root
        if isinstance(which, AgentWorktree):
            return which.name, which, own
        try:
            running = self.w.core.agents.get(which)
            return which, running.worktree, running.root or own
        except KeyError:
            return which, None, own

    def _own(self) -> bool:
        return self._root.resolve() == self.w.core.workspace.root.resolve()

    def _modified(self) -> set[str]:
        """The files with unsaved edits here, of the project under review."""
        return self.w._modified if self._own() else set()

    def _submit(self, call, then) -> None:
        """Runs `call` then reads the session again, both on the command worker; `then` gets
        (what `call` returned, the new Snapshot) on the logic thread."""
        w, root, wt = self.w, self._root, self._wt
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
