"""A branch renamed or deleted, a tag sent or deleted, from the branch list and the History tab. What the server has is
asked about by itself, after what is here. Git runs on the git side's worker."""

from __future__ import annotations

import functools
from collections.abc import Callable

from candide.plugins.git_log import Branch, Ref
from candide.plugins.git_names import GitNames, Going, There, going_words, main_stays
from candide.plugins.git_undo import KEEP
from candide.ui.clipboard import copy_text

PUSH_TAGS = "Push all tags…"
_MOST_REFS = 4  # of one commit, in its menu
_PREFIXES = {"head": "refs/heads/", "branch": "refs/heads/", "remote": "refs/remotes/"}


def named_refs(refs: tuple[Ref, ...]) -> dict[str, Ref]:
    """The menu items of a commit for the branches and tags on it."""
    named = [ref for ref in refs if ref.name != "HEAD"][:_MOST_REFS]
    return {f"{'Tag' if ref.kind == 'tag' else 'Branch'} {ref.name}…": ref for ref in named}


def branch_of(ref: Ref, subject: str) -> Branch:
    return Branch(ref.name, ref.kind == "head", ref.kind == "remote", subject, _PREFIXES[ref.kind] + ref.name)


def tags_question(names: list[str]) -> str:
    some = ", ".join(names[:5]) + ("…" if len(names) > 5 else "")
    what = "the tag" if len(names) == 1 else f"{len(names)} tags"
    return f"The server does not have {what} {some}. Push {'it' if len(names) == 1 else 'them'}? Some projects publish a release when a tag arrives."


def _on_server(find: Callable[[GitNames], There | None], names: GitNames) -> tuple[There, Going | None] | None:  # worker thread
    """The branch or tag that may be deleted there, and what goes with a branch."""
    if (there := find(names)) is None or there.ref.startswith("refs/tags/"):
        return there and (there, None)
    if names.is_main(there):
        raise RuntimeError(main_stays(there))
    return there, names.going(there.tracking)


def _branch_here(branch: Branch, names: GitNames) -> tuple[Going, There | None]:  # worker thread
    return names.going(branch.ref), names.branch_there(branch.name)


def _yes(going: Going | None) -> str:
    return "Lose them" if going is not None and going.only_here else "Delete"


class NamesSide:
    """Held by the branches' side; `side` is the git side. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side

    def items(self, branch: Branch) -> list[tuple[str, object]]:
        if branch.remote:
            return [(f"Delete {branch.name} on the server…", functools.partial(self._ask_server_branch, branch))]
        rename = (f"Rename {branch.name}…", functools.partial(self.ask_rename, branch.name))
        delete = (f"Delete {branch.name}…", functools.partial(self._ask_delete_branch, branch))
        return [rename] if branch.current else [rename, delete]

    def offer_tag(self, name: str) -> None:
        self.w._quick.choose([
            (f"Push {name}", functools.partial(self._act, "push_tag", name)),
            (f"Delete {name}…", functools.partial(self._ask_delete_tag, name)),
            ("Copy its name", functools.partial(copy_text, name)),
        ], name)  # fmt: skip

    def ask_rename(self, name: str) -> None:
        self._side.log.ask_name(f"New name of the branch {name}", lambda new: self._act("rename_branch", name, new) if new != name else None, name)

    def push_all(self) -> None:
        self._read(GitNames.new_tags, self._ask_push)

    def _ask_push(self, names: list[str]) -> None:
        if names:
            self._side.ask(tags_question(names), "Push", lambda: self._act("push_tags", names))
        else:
            self._say("The server has every tag already")

    def _ask_delete_branch(self, branch: Branch) -> None:
        def found(going: Going, there: There | None) -> None:
            too = functools.partial(self._ask_server, lambda _names: there, f"The server has {branch.name} too", True)
            self._ask_delete(f"the branch {branch.name}", going, too if there else None)

        self._read(functools.partial(_branch_here, branch), lambda both: found(*both))

    def _ask_delete_tag(self, name: str) -> None:
        too = functools.partial(self._ask_server, lambda names: names.tag_there(name), f"The server has the tag {name} too", True)
        self._read(lambda names: names.going(f"refs/tags/{name}"), lambda going: self._ask_delete(f"the tag {name}", going, too))

    def _ask_delete(self, what: str, going: Going, then: Callable[[], None] | None) -> None:
        self._side.ask(f"Delete {what}? {going_words(going)}", _yes(going), lambda: self._act("delete", going, then=then, undo=(f"{what.removeprefix('the ')} deleted", KEEP)))

    def _ask_server_branch(self, branch: Branch) -> None:
        self._ask_server(lambda names: names.remote_branch(branch.ref), f"{branch.name} is on the server, for everybody")

    def _ask_server(self, find: Callable[[GitNames], There | None], why: str, just_done: bool = False) -> None:
        """`why` is said before the question."""

        def found(both: tuple[There, Going | None] | None) -> None:
            if both is not None:
                there, going = both
                loss = f" {going_words(going)}" if going else ""
                self._side.ask(f"{why}. Delete it there?{loss}", _yes(going), lambda: self._act("delete_there", there))

        self._read(functools.partial(_on_server, find), found, just_done)

    def _read(self, call: Callable[[GitNames], object], then: Callable[[object], None], just_done: bool = False) -> None:
        """`just_done`: the status bar says what was done before this, and goes on saying it."""
        before = self.w.status.value

        def answered(future) -> None:
            try:
                found = future.result()
            except (RuntimeError, OSError) as error:
                self._say(f"{before}. {error}" if just_done else str(error))
                return
            then(found)

        self._side.read(lambda git: call(GitNames(git)), answered)

    def _act(self, name: str, *args, then=None, undo: tuple[str, str] | None = None) -> None:
        self._side._act_named(name, *args, of=GitNames, then=then, undo=undo)

    def _say(self, text: str) -> None:
        self.w.status.value = text
