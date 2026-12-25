"""The diff tab of a changed file: one change of it, or the lines selected, is staged, unstaged or discarded, from the
words above each change, a right click or a key."""

from __future__ import annotations

import functools
from dataclasses import dataclass

from candide.plugins.git import DISCARD, STAGE, UNSTAGE
from candide.plugins.git_patch import FileDiff, PatchHunk, changed_lines, hunk_at, parse, shown
from candide.ui.clipboard import copy_text
from candide.ui.context_menus import selected_lines, selected_text

_ACTS = {"Stage": STAGE, "Unstage": UNSTAGE, "Discard": DISCARD}
_DONE = {STAGE: "Staged", UNSTAGE: "Unstaged", DISCARD: "Discarded"}


@dataclass(frozen=True)
class ShownDiff:
    path: str
    staged: bool
    raw: bytes
    diff: FileDiff | None

    @property
    def words(self) -> list[str]:
        return ["Unstage"] if self.staged else ["Stage", "Discard"]


@dataclass(frozen=True)
class Choice:
    lines: frozenset[int]  # of the diff, from 0: those that add or remove something
    said: str


def headers(shown_diff: ShownDiff) -> list[tuple[int, str, list[str], int]]:
    """What is above each change, as `set_phantom_lines` takes it."""
    hunks = shown_diff.diff.hunks if shown_diff.diff else ()
    return [(hunk.at, "header", shown_diff.words, index) for index, hunk in enumerate(hunks)]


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
        self._shown: dict[str, ShownDiff] = {}  # by the tab's key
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
        read = functools.partial(self._side.git.raw_diff, path, staged)
        self._side._submit(read, then=functools.partial(self._opened, key, path, staged))

    def tabs(self) -> dict[str, tuple[str, bool]]:
        """The open ones, to be read again."""
        for key in self._shown.keys() - self._side.diffs.keys():
            del self._shown[key]
        return {key: (each.path, each.staged) for key, each in self._shown.items()}

    def read_again(self, diffs: dict[str, bytes]) -> None:
        for key, raw in diffs.items():
            if key in self._shown and key in self._side.diffs and raw != self._shown[key].raw:
                self._fill_again(key, raw)

    def forget(self, key: str) -> None:
        self._shown.pop(key, None)

    def step(self, forward: bool) -> None:
        """To the next change of the tab shown, or the one before."""
        key = self.w.current_file.value
        document, diff = self._side.diffs[key], self._shown[key].diff
        places = [hunk.at for hunk in diff.hunks] if diff else []
        caret = document.caret[0]
        ahead = (at for at in places if at > caret) if forward else (at for at in reversed(places) if at < caret)
        if (place := next(ahead, None)) is not None:
            document.jump_to(place, 0)
        else:
            self.w.status.value = f"No change {'below' if forward else 'above'}"

    def act_here(self, *words: str) -> None:
        """The first of `words` that the tab shown offers, on what is selected in it or the change at the caret."""
        key = self.w.current_file.value
        word = next((word for word in words if key in self._shown and word in self._shown[key].words), None)
        if word is None:
            self.w.status.value = "Open the diff of a changed file first"
            return
        choice = self._choice(key)
        if choice is not None:
            self._act(key, word, choice)

    def _opened(self, key: str, path: str, staged: bool, future) -> None:
        try:
            raw = future.result()
        except OSError as error:
            self.w.status.value = f"git: {error}"
            return
        self._shown[key] = ShownDiff(path, staged, raw, parse(raw))  # first: the tab is built by what it is
        self._side._show_diff_text(key, shown(raw))
        self._keep(key, self._shown[key])

    def _fill_again(self, key: str, raw: bytes) -> None:
        if not raw:  # nothing is left to do in it
            self._shown.pop(key)
            self.w.open_files.erase(self.w.open_files.to_list().index(key))
            return
        document, before = self._side.diffs[key], self._shown[key]
        line = document.caret[0]
        document.set_text(shown(raw))
        document.set_caret(min(line, document.text.count("\n")), 0)
        self._keep(key, ShownDiff(before.path, before.staged, raw, parse(raw)))

    def _keep(self, key: str, shown_diff: ShownDiff) -> None:
        self._shown[key] = shown_diff
        document = self._side.diffs[key]
        document.set_phantom_lines(headers(shown_diff))
        document.set_phantom_click(functools.partial(self._word_clicked, key))

    def _word_clicked(self, key: str, index: int, word: str) -> None:
        diff = self._shown[key].diff if key in self._shown else None
        if diff is not None and index < len(diff.hunks):
            self._act(key, word, whole_change(diff.hunks[index]))

    def _choice(self, key: str) -> Choice | None:
        return choice_at(self._shown[key].diff, self._side.diffs[key].selection)

    def _items(self) -> list[str]:
        key = self.w.current_file.value
        choice = self._choice(key) if key in self._shown else None
        acts = [f"{word} {choice.said}" for word in self._shown[key].words] if choice else []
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

    def _run(self, shown_diff: ShownDiff, act: str, choice: Choice) -> None:
        path = shown_diff.path
        kept = "; what it was is in its history" if act == DISCARD and self.w._kept.there else ""
        said = f"{_DONE[act]} {choice.said} of {path}{kept}"
        self._side._act(
            self._side.git.apply_part, act, path, shown_diff.raw, choice.lines,
            then=lambda: setattr(self.w.status, "value", said),
        )
