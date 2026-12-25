"""The Changes tab's message and its button: a commit, or the last one amended; and the last commit undone."""

from __future__ import annotations

from collections.abc import Callable

from candide.plugins.git_commits import SOFT, GitCommits, LastCommit

AMEND, UNDO, LEAVE = "Amend the last commit", "Undo the last commit", "Do not amend"
_NAMED = 3


def unsaved_question(files: list[str]) -> str:
    named = ", ".join(files[:_NAMED]) + (f" and {len(files) - _NAMED} more" if len(files) > _NAMED else "")
    return f"Not saved: {named}. The commit leaves out what you typed there since."


def pushed_question(last: LastCommit, done: str) -> str:
    return (
        f"“{last.subject}” is already on the server. Once {done} here, the server's branch and yours are apart: "
        "the next push has to replace it there, and whoever pulled it has to pull again."
    )


class CommitBox:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._staged: list[str] = []
        self._to_stage: list[str] = []
        self._amended: LastCommit | None = None  # None: a new commit is written
        self._typed = ""  # what was in the box before the last message took its place

    def items(self) -> list[str]:
        """Of the tab's "…" menu."""
        return [LEAVE] if self._amended else [AMEND, UNDO]

    def choose(self, label: str) -> None:
        {AMEND: self._ask_amend, UNDO: self._ask_undo, LEAVE: self._leave}[label]()

    def show(self, staged: list[str], to_stage: list[str]) -> None:
        self._staged, self._to_stage, count = staged, to_stage, len(staged)
        word = "Amend" if self._amended else "Commit"
        if count:
            self.w.git_commit.text = f"{word} ({count} staged)"
        else:
            self.w.git_commit.text = f"Commit all ({len(to_stage)})" if self._takes_all else word
        self.w.git_commit.primary = count > 0 or self._amended is not None  # stands out once there is something to commit

    @property
    def _takes_all(self) -> bool:
        """Nothing is staged: the button commits every change, and says so."""
        return not self._staged and self._amended is None and bool(self._to_stage)

    def commit(self) -> None:
        message = self.w.git_message.value.strip()
        if not message:
            self.w.status.value = "Write a commit message first"
            self.w.git_message.focus()
        elif unsaved := sorted(set(self._to_stage if self._takes_all else self._staged) & set(self.w.unsaved_files())):
            self._side.ask(unsaved_question(unsaved), "Commit without it", lambda: self._commit(message))
        else:
            self._commit(message)

    def _commit(self, message: str) -> None:
        if self._amended is not None:
            self._side._act_named("amend", message, self._amended, then=self._leave, of=GitCommits, undo=("a commit amended", SOFT))
        elif self._takes_all:
            self._side._act_named("commit_all", message, then=lambda: self._show_message(""), of=GitCommits)
        else:
            self._side._act_named("commit", message, then=lambda: self._show_message(""))

    def _ask_amend(self) -> None:
        self._with_last("amended", "Amend", self._begin)

    def _ask_undo(self) -> None:
        self._with_last("undone", "Undo", self._undo)

    def _with_last(self, done: str, yes: str, act: Callable[[LastCommit], None]) -> None:
        """`act(last)`, after a question when the last commit is on the server."""

        def read(future) -> None:
            last = future.result()
            if last is None:
                self.w.status.value = "There is no commit yet"
            elif last.pushed:
                self._side.ask(pushed_question(last, done), yes, lambda: act(last))
            else:
                act(last)

        self._side.read(lambda git: GitCommits(git).last(), read)

    def _begin(self, last: LastCommit) -> None:
        self._typed = self.w.git_message.value
        self._amended = last
        self._show_message(last.message)
        self._changed()
        self.w.git_message.focus()

    def _leave(self) -> None:
        self._amended = None
        self._show_message(self._typed)
        self._changed()

    def _undo(self, last: LastCommit) -> None:
        self._side._act_named("undo", last, then=lambda: self._undone(last), of=GitCommits, undo=("the last commit undone", SOFT))

    def _undone(self, last: LastCommit) -> None:
        if not self.w.git_message.value.strip():
            self._show_message(last.message)
        self.w.status.value = f"“{last.subject}” is undone: what it changed is staged"

    def _show_message(self, message: str) -> None:
        self.w.git_message.value = message

    def _changed(self) -> None:
        self.show(self._staged, self._to_stage)
        self._side.show_more()
