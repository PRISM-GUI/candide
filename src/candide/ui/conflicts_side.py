"""What git is in the middle of, on one line above the changes, and the conflicts it left: each has what to do with it
written above it in the file's editor."""

from __future__ import annotations

import functools
from collections.abc import Callable

from candide.agents.issue_prompt import Task, conflict_task
from candide.core.conflicts import BOTH, FIRST, SECOND, Conflict, find, markers_left, take
from candide.core.notebook import Notebook, is_notebook
from candide.core.notebook_merge import Kept, side_taken
from candide.plugins.git_model import FileChange, GitStatus
from candide.plugins.git_ongoing import GitOngoing, Ongoing, set_aside
from candide.ui.clipboard import copy_text
from candide.ui.editor_keys import undone_apart
from candide.ui.git_view import ASK_CONFLICT, MARK_SOLVED, MERGE_CELLS, after_discarding
from candide.ui.notebook_cells import ASK_HERE

_TAKE_BOTH = "Take both"
_KEEP, _DELETE = "Keep the file", "Delete it"
_WHOLE_FILE = -1  # the tag of the words above the first line


def headers(conflicts: list[Conflict], sides: tuple[str, str], ask: bool) -> list[tuple[int, str, list[str], int]]:
    """The words above each conflict, as `set_phantom_lines` takes them."""
    asks = [ASK_HERE] if ask else []
    takes = [f"Take {sides[0]}", f"Take {sides[1]}", _TAKE_BOTH]
    unsure = ["More than one ======= here: solve it by hand"]
    return [(each.begin, "header", [*(takes if each.sure else unsure), *asks], tag) for tag, each in enumerate(conflicts)]


def notes(conflicts: list[Conflict], sides: tuple[str, str]) -> list[tuple[int, str, str]]:
    """Whose each part is, after the markers."""
    said = [(place, text) for each in conflicts for place, text in ((each.begin, sides[0]), (each.base, "before both"), (each.end, sides[1]))]
    return [(place, text, "info") for place, text in said if place is not None]


class ConflictsSide:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._ongoing: Ongoing | None = None
        self._sides = ("yours", "theirs")
        self._files: dict[str, FileChange] = {}  # those with conflicts
        self._changed: list[str] = []  # every file git knows and that is not as committed
        self._shown: set[str] = set()  # the open files that have words above their conflicts
        self._beside: dict[str, tuple[Kept, ...]] = {}  # of the notebooks with conflicts, once read
        self._jump: str | None = None  # a file to open at its first conflict
        window.og_go.observe(lambda _clicks: self._go_on())
        window.og_skip.observe(lambda _clicks: self._ask_skip())
        window.og_abort.observe(lambda _clicks: self._ask_abort())

    @property
    def sides(self) -> tuple[str, str]:
        return self._sides

    @property
    def _give(self) -> Callable[..., None] | None:
        """How an agent is given a task; None without agents."""
        return self.w._agents.start_for if self.w.core.agents is not None else None

    def build(self, vb) -> None:
        w = self.w
        vb.visible_if(
            w.og_there,
            lambda: vb.vstack(
                lambda: (
                    vb.widget(w.og_text),
                    vb.hstack(
                        lambda: (
                            vb.widget(w.og_go, enabled=w.og_ready),
                            vb.widget(w.og_skip, visible=w.og_can_skip),
                            vb.widget(w.og_abort),
                            vb.spacer(),
                        )
                    ),
                )
            ),
        )

    def now(self, ongoing: Ongoing | None, status: GitStatus) -> None:
        self._ongoing = ongoing
        before, self._files = self._files, {change.path: change for change in status.files if change.kind == "conflicted"}
        self._changed = [change.path for change in status.files if change.kind != "untracked"]
        self._sides = (ongoing or set_aside(status.branch)).sides
        self._show_line()
        self._read_notebooks()
        for path in self._shown | self._files.keys():
            self._show(path)
        for path in filter(is_notebook, before.keys() ^ self._files.keys()):
            self.w._notebooks.show_again(path)
        self.w._menu_bar.refresh()

    def beside(self, path: str) -> tuple[Kept, ...]:
        """What both sides changed in a notebook beside its cells' text."""
        return self._beside.get(path, ())

    def said_beside(self, path: str, book: Notebook) -> dict[str, str]:
        """By the cell's name, "" for the notebook: which side's it has now. Nothing of what the user changed since."""
        said: dict[str, list[str]] = {}
        for each in self.beside(path):
            if (side := side_taken(book, each)) is not None:
                (kept, whose), (left, others) = ((each.first, self._sides[0]), (each.second, self._sides[1]))[:: -1 if side else 1]
                said.setdefault(each.cell, []).append(f"both sides changed the {each.what}: {kept} was kept ({whose}), not {left} ({others})")
        return {cell: "; ".join(words) for cell, words in said.items()}

    def _read_notebooks(self) -> None:
        there = {path for path in self._files if is_notebook(path)}
        for path in self._beside.keys() - there:
            del self._beside[path]
            self.w._notebooks.show_again(path)
        for path in there - self._beside.keys():
            self._beside[path] = ()
            self._side.read(lambda git, path=path: GitOngoing(git).kept_beside_cells(path), functools.partial(self._read_notebook, path))

    def _read_notebook(self, path: str, done) -> None:
        if path in self._beside and done.exception() is None:
            self._beside[path] = done.result()
            self.w._notebooks.show_again(path)

    def edited(self, path: str) -> None:
        if path in self._files:
            self.w._post(lambda: self._show(path))

    def has(self, path: str) -> bool:
        return path in self._shown

    def has(self, path: str) -> bool:
        return path in self._files

    def may_ask(self, path: str) -> bool:
        return self._give is not None and path in self._files

    def ask_about_cell(self, path: str, cell: tuple[int, str], text: str, conflict: Conflict) -> None:
        """`text`: the source of this cell of a notebook, told by its number and its id."""
        if self.may_ask(path) and not self._is_unsaved([path]):
            lines = "\n".join(text.split("\n")[conflict.begin : conflict.end + 1])
            self._give(conflict_task(path, self._under_way, self._sides, lines, cell=cell), "folder", may_continue=True)

    def open(self, path: str) -> None:
        """At its first conflict."""
        self.w._open(path)
        if path in self._shown:
            self._go_to_first(path)
        else:
            self._jump = path  # shown once git was read again

    def step(self, forward: bool) -> None:
        path = self.w.current_file.value
        document = self.w._documents[path]
        places, caret = [each.begin for each in find(document.text)], document.caret[0]
        ahead = (at for at in places if at > caret) if forward else (at for at in reversed(places) if at < caret)
        if (place := next(ahead, None)) is not None:
            document.jump_to(place, 0)
        else:
            self.w.status.value = f"No conflict {'below' if forward else 'above'}"

    def choose(self, label: str, path: str, first: str, second: str) -> None:
        """An item of a conflicted file's row."""
        actions = {
            "Open file": lambda: self.open(path),
            MERGE_CELLS: lambda: self._merge_cells(path),
            f"Take {first}": lambda: self._take_file(path, FIRST),
            f"Take {second}": lambda: self._take_file(path, SECOND),
            ASK_CONFLICT: lambda: self._ask_agent(path),
            MARK_SOLVED: lambda: self._solved(path),
            "Copy path": lambda: copy_text(path),
            "Show in Files": lambda: self._side._show_in_files(path),
        }
        if label in actions:
            actions[label]()

    def _show_line(self) -> None:
        w, ongoing = self.w, self._ongoing
        w.og_there.value = ongoing is not None
        if ongoing is not None:
            w.og_text.value = ongoing.said
            w.og_ready.value = not self._files
            w.og_can_skip.value = ongoing.can_skip

    def _show(self, path: str) -> None:
        """The words above the conflicts of an open file, as its text is now."""
        document = self.w._documents.get(path)
        if document is None:
            self._shown.discard(path)
        elif path not in self._files:
            was_shown = path in self._shown
            self._shown.discard(path)
            document.set_phantom_lines([])
            document.set_line_notes([])
            if was_shown:
                self.w._scripts.read(path)
        else:
            conflicts = find(document.text)
            by_cells = [(0, "header", ["A notebook:", MERGE_CELLS], _WHOLE_FILE)] if conflicts and is_notebook(path) else []
            words = headers(conflicts, self._sides, self._give is not None) or self._no_conflict(path, document)
            document.set_phantom_lines([*by_cells, *words])
            document.set_line_notes(notes(conflicts, self._sides))
            document.set_phantom_click(functools.partial(self._word_clicked, path))
            self._shown.add(path)
            if self._jump == path:
                self._go_to_first(path)

    def _no_conflict(self, path: str, document) -> list[tuple[int, str, list[str], int]]:
        """Above the first line, when no conflict is left in the text, or the conflict is about the file itself."""
        gone = "D" in (self._files[path].index, self._files[path].worktree)
        if gone:
            whose = self._sides[0 if self._files[path].index == "D" else 1]
            words = [f"Deleted in {whose}:", _KEEP, _DELETE]
        elif markers_left(document.text):
            words = ["A marker of git is left in this file"]
        else:
            words = ["No conflict is left", MARK_SOLVED]
        return [(0, "header", words, _WHOLE_FILE)]

    def _go_to_first(self, path: str) -> None:
        self._jump = None
        first = next(iter(find(self.w._documents[path].text)), None)
        if first is not None:
            self.w._documents[path].jump_to(first.begin, 0)

    def _word_clicked(self, path: str, tag: int, word: str) -> None:
        conflicts = find(self.w._documents[path].text)
        if tag == _WHOLE_FILE:
            act = {MARK_SOLVED: self._solved, MERGE_CELLS: self._merge_cells, _KEEP: self._solved, _DELETE: self._delete}.get(word)
            if act is not None:
                act(path)
        elif tag < len(conflicts):
            which = {f"Take {self._sides[0]}": FIRST, f"Take {self._sides[1]}": SECOND, _TAKE_BOTH: BOTH}.get(word)
            if which is not None:
                self._take(path, conflicts[tag], which)
            elif word == ASK_HERE:
                self._ask_agent(path, conflicts[tag])

    def _take(self, path: str, conflict: Conflict, which: str) -> None:
        document = self.w._documents[path]
        with undone_apart(document):
            document.replace(*take(document.text, conflict, which))

    def _take_file(self, path: str, which: str) -> None:
        if not self._is_unsaved([path]):
            self._held([path], f"Take {self._sides[which == SECOND]} for all of {path}?", "Take", lambda: self._act("take", path, which))

    def _merge_cells(self, path: str) -> None:
        """The local history has the file as it was."""
        if not self._is_unsaved([path]):
            merge = lambda: self._act("merge_cells", path, self._sides, then=lambda: self.w._notebooks.open_again(path))
            self._held([path], f"Merge {path} cell by cell? What was solved in it by hand goes.", "Merge", merge)

    def _delete(self, path: str) -> None:
        self._take_file(path, FIRST if self._files[path].index == "D" else SECOND)

    def _solved(self, path: str) -> None:
        if path in self.w._modified:
            self.w._write(path)
        self._act("solved", path, then=lambda: self._say(f"{path} is solved"))

    def _ask_agent(self, path: str, conflict: Conflict | None = None) -> None:
        """About one conflict, or about all of the file's."""
        if self._give is None:
            self._say("No agent can be asked here")
        elif not self._is_unsaved([path]):
            self._side.read(lambda git: git.file_text(path), lambda done: self._give_to_agent(path, done.result() or "", conflict))

    def _give_to_agent(self, path: str, text: str, conflict: Conflict | None) -> None:
        self._give(self._task(path, text, conflict), "folder", may_continue=True)

    def _task(self, path: str, text: str, conflict: Conflict | None) -> Task:
        lines = text.split("\n")[conflict.begin : conflict.end + 1] if conflict else text.split("\n")
        return conflict_task(path, self._under_way, self._sides, "\n".join(lines), 1 if conflict else max(len(find(text)), 1))

    @property
    def _under_way(self) -> str:
        return self._ongoing.said if self._ongoing else "Changes that were set aside were taken back"

    def _go_on(self) -> None:
        if self._ongoing is not None and not self._is_unsaved(self._changed):
            self._act("go_on", self._ongoing)

    def _ask_skip(self) -> None:
        question = "Go on without this commit? What it changes will not be on the branch."
        self._leave("skip", question, "Skip")

    def _ask_abort(self) -> None:
        if self._ongoing is not None:
            back = f"{self._ongoing.branch} goes back to where it was"
            self._leave("abort", f"{self._ongoing.said}: give up? {back}, and the conflicts solved so far go.", "Abort")

    def _leave(self, how: str, question: str, yes: str) -> None:
        if self._ongoing is not None and not self._is_unsaved(self._changed):
            ongoing = self._ongoing
            self._held(self._changed, question, yes, lambda: self._act(how, ongoing), always=True)

    def _held(self, paths: list[str], question: str, yes: str, act: Callable[[], None], always: bool = False) -> None:
        """`act()` once the local history has the files; asked first when it cannot take one, or `always`."""

        def held(lost: list[str]) -> None:
            if lost or always:
                self._side.ask(f"{question} {after_discarding(lost)}", yes, act)
            else:
                act()

        self._side.hold(paths, held, everywhere=always)

    def _act(self, name: str, *args, then=None) -> None:
        self._side._act_named(name, *args, then=then, of=GitOngoing)

    def _is_unsaved(self, paths: list[str]) -> bool:
        """Whether one of them has edits that git would not see; says so."""
        unsaved = next((path for path in paths if path in self.w._modified), None)
        if unsaved is not None:
            self._say(f"Save {unsaved} first")
        return unsaved is not None

    def _say(self, text: str) -> None:
        self.w.status.value = text
