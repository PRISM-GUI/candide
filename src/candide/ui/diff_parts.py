"""The diff tab of a changed file: one change of it, the lines selected, or one cell of a notebook, is staged, unstaged or
discarded, from the words above each change, a right click or a key."""

from __future__ import annotations

import bisect
import functools
from dataclasses import dataclass

from candide.core.notebook import is_notebook
from candide.plugins.git import DISCARD, STAGE, UNSTAGE, Git
from candide.plugins.git_patch import FileDiff, PatchHunk, changed_lines, folds, hunk_at, parse, shown
from candide.plugins.notebook_parts import CellDiff
from candide.ui.clipboard import copy_text
from candide.ui.context_menus import selected_lines, selected_text
from candide.ui.editor_keys import step_document

_ACTS = {"Stage": STAGE, "Unstage": UNSTAGE, "Discard": DISCARD}
_DONE = {STAGE: "Staged", UNSTAGE: "Unstaged", DISCARD: "Discarded"}


@dataclass(frozen=True)
class Choice:
    chosen: frozenset[int] | int  # lines of the diff, from 0, that add or remove something; or a cell's change
    said: str


@dataclass(frozen=True)
class ShownDiff:
    path: str
    staged: bool
    raw: bytes
    diff: FileDiff | None

    @property
    def text(self) -> str:
        return shown(self.raw)

    @property
    def places(self) -> list[int]:
        """The line of each change, from 0."""
        return [hunk.at for hunk in self.diff.hunks] if self.diff else []

    @property
    def folds(self) -> list[tuple[int, int, str]]:
        """What the document hides: git's own lines, and each change's head."""
        return folds(self.raw)

    @property
    def stops(self) -> list[int]:
        """Where the caret goes for each change: under its head, which opens when the caret is in it."""
        return [at + 1 for at in self.places]

    def choice_at(self, selection) -> Choice | None:
        return choice_at(self.diff, selection)

    def whole(self, index: int) -> Choice:
        return whole_change(self.diff.hunks[index])

    def apply(self, git: Git, act: str, choice: Choice) -> tuple[bool, str]:
        return git.apply_part(act, self.path, self.raw, choice.chosen)


@dataclass(frozen=True)
class ShownCells:
    """Of a notebook, by its cells."""

    path: str
    staged: bool
    raw: bytes
    text: str
    cells: CellDiff | None  # None: they go together, as in a new file

    @property
    def places(self) -> list[int]:
        return list(self.cells.places) if self.cells else []

    @property
    def folds(self) -> list[tuple[int, int, str]]:
        """A notebook's cells are its own: git's lines are not in what it shows."""
        return []

    @property
    def stops(self) -> list[int]:
        return self.places

    def choice_at(self, selection) -> Choice | None:
        """The cell at the caret."""
        line = selected_lines(selection)[1] - 1
        return self.whole(max(bisect.bisect_right(self.places, line) - 1, 0)) if self.places else None

    def whole(self, index: int) -> Choice:
        return Choice(index, self.cells.said(index))

    def apply(self, git: Git, act: str, choice: Choice) -> tuple[bool, str]:
        return git.apply_cell(act, self.path, self.raw, self.cells, choice.chosen)


Shown = ShownDiff | ShownCells


def read_shown(git: Git, path: str, staged: bool, known: Shown | None = None) -> Shown:
    """On the worker. `known`: as it was read before."""
    raw = git.raw_diff(path, staged)
    if known is not None and known.raw == raw:
        return known
    if not is_notebook(path):
        return ShownDiff(path, staged, raw, parse(raw))
    cells = git.changed_cells(path, staged, raw)
    return ShownCells(path, staged, raw, cells.text if cells else git.diff(path, staged), cells)


def _under_folds(line: int, hidden: list[tuple[int, int, str]]) -> int:
    """A fold opens when the caret is in it: the first line after it."""
    return next((first + count for first, count, _label in hidden if first <= line < first + count), line)


def _row_of(line: int, hidden: list[tuple[int, int, str]]) -> int:
    """What is above a line inside a fold is hidden with it: the line the fold begins with."""
    return next((first for first, count, _label in hidden if first <= line < first + count), line)


def words_of(shown_diff: Shown) -> list[str]:
    return ["Unstage"] if shown_diff.staged else ["Stage", "Discard"]


def headers(shown_diff: Shown) -> list[tuple[int, str, list[str], int]]:
    """What is above each change, as `set_phantom_lines` takes it."""
    return [(_row_of(line, shown_diff.folds), "header", words_of(shown_diff), index) for index, line in enumerate(shown_diff.places)]


def choice_at(diff: FileDiff | None, selection) -> Choice | None:
    """The changed lines selected; without any, the whole change at the caret."""
    if diff is None:
        return None
    first, last = selected_lines(selection)
    start, end = selection
    selected = changed_lines(diff.hunks, range(first - 1, last)) if start != end else set()
    if selected:
        return Choice(frozenset(selected), "the selected line" if len(selected) == 1 else f"the {len(selected)} selected lines")
    hunk = hunk_at(diff, last - 1)
    return whole_change(hunk) if hunk is not None else None


def whole_change(hunk: PatchHunk) -> Choice:
    return Choice(frozenset(changed_lines([hunk])), f"the change at line {_first_line(hunk)}")


def _first_line(hunk: PatchHunk) -> int:
    """The first line it changes, in the file as it is after."""
    before = next((index for index, line in enumerate(hunk.lines) if line.sign != b" "), 0)
    return max(hunk.new_start + before, 1)


class DiffParts:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._shown: dict[str, Shown] = {}  # by the tab's key
        window.df_menu.on_open(self._items)
        window.df_menu.on_choice(self._chosen)

    def build(self, vb, key: str) -> None:
        vb.vstack(
            lambda: (
                vb.code_editor(self._side.diffs[key], read_only=True, minimap=False),
                vb.context_menu(self.w.df_menu),
            )
        )

    def has(self, key: str) -> bool:
        return key in self._shown

    def open(self, key: str, path: str, staged: bool) -> None:
        read = functools.partial(read_shown, self._side.git, path, staged)
        self._side._submit(read, then=functools.partial(self._opened, key))

    def tabs(self) -> dict[str, Shown]:
        """The open ones, to be read again."""
        for key in self._shown.keys() - self._side.diffs.keys():
            del self._shown[key]
        return dict(self._shown)

    def read_again(self, diffs: dict[str, Shown]) -> None:
        for key, now in diffs.items():
            if key in self._shown and key in self._side.diffs and now.raw != self._shown[key].raw:
                self._fill_again(key, now)

    def forget(self, key: str) -> None:
        self._shown.pop(key, None)

    def step(self, forward: bool) -> None:
        """To the next change of the tab shown, or the one before."""
        key = self.w.current_file.value
        if (said := step_document(self._side.diffs[key], self._shown[key].stops, forward, "change")) is not None:
            self.w.status.value = said

    def act_here(self, *words: str) -> None:
        """The first of `words` that the tab shown offers, on what is selected in it or the change at the caret."""
        key = self.w.current_file.value
        word = next((word for word in words if key in self._shown and word in words_of(self._shown[key])), None)
        if word is None:
            self.w.status.value = "Open the diff of a changed file first"
            return
        choice = self._choice(key)
        if choice is not None:
            self._act(key, word, choice)

    def _opened(self, key: str, future) -> None:
        try:
            now = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"git: {error}"
            return
        self._shown[key] = now  # first: the tab is built by what it is
        self._side._show_diff_text(key, now.text)
        self._keep(key, now)

    def _fill_again(self, key: str, now: Shown) -> None:
        if not now.raw:  # nothing is left to do in it
            self._shown.pop(key)
            self.w.open_files.erase(self.w.open_files.to_list().index(key))
            return
        document = self._side.diffs[key]
        line = document.caret[0]
        document.set_text(now.text)
        document.set_caret(min(line, document.text.count("\n")), 0)
        self._keep(key, now)

    def _keep(self, key: str, shown_diff: Shown) -> None:
        self._shown[key] = shown_diff
        document = self._side.diffs[key]
        document.set_caret(_under_folds(document.caret[0], shown_diff.folds), 0)
        document.set_folds(shown_diff.folds)
        document.set_phantom_lines(headers(shown_diff))
        document.set_phantom_click(functools.partial(self._word_clicked, key))

    def _word_clicked(self, key: str, index: int, word: str) -> None:
        if key in self._shown and index < len(self._shown[key].places):
            self._act(key, word, self._shown[key].whole(index))

    def _choice(self, key: str) -> Choice | None:
        return self._shown[key].choice_at(self._side.diffs[key].selection)

    def _items(self) -> list[str]:
        key = self.w.current_file.value
        choice = self._choice(key) if key in self._shown else None
        acts = [f"{word} {choice.said}" for word in words_of(self._shown[key])] if choice else []
        return [*acts, *(["-"] if acts else []), "Copy"]

    def _chosen(self, label: str) -> None:
        key = self.w.current_file.value
        document = self._side.diffs.get(key)
        if label == "Copy" and document is not None:
            copy_text(selected_text(document.text, document.selection))
        elif (word := label.partition(" ")[0]) in _ACTS:
            self.act_here(word)

    def _act(self, key: str, word: str, choice: Choice) -> None:
        shown_diff, act = self._shown[key], _ACTS[word]
        run = functools.partial(self._run, shown_diff, act, choice)
        if act != DISCARD:
            run()
        elif shown_diff.path in self.w._modified:
            self.w.status.value = f"Save {shown_diff.path} first: its editor has other changes"
        else:
            self._side.hold([shown_diff.path], functools.partial(self._discard_held, shown_diff.path, choice, run))

    def _discard_held(self, path: str, choice: Choice, run, lost: list[str]) -> None:
        if lost:
            self._side.ask(f"Discard {choice.said} of {path}? This cannot be undone: the local history does not keep it.", "Discard", run)
        else:
            run()

    def _run(self, shown_diff: Shown, act: str, choice: Choice) -> None:
        path = shown_diff.path
        kept = "; what it was is in its history" if act == DISCARD and self.w._kept.there else ""
        said = f"{_DONE[act]} {choice.said} of {path}{kept}"
        self._side._act(
            shown_diff.apply, self._side.git, act, choice,
            then=lambda: setattr(self.w.status, "value", said),
        )
