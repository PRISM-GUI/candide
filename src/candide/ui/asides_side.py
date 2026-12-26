"""Changes set aside, in the Changes tab: a name is asked, then they are rows to look at, take back or drop."""

from __future__ import annotations

import functools
import sqlite3
from collections.abc import Callable

from candide.plugins.git_answers import IN_THE_WAY
from candide.plugins.git_stash import BY, GitStash
from candide.ui.git_view import DROP_ASIDE, LOOK, TAKE_ASIDE, after_dropping
from candide.ui.offers import Offer

SET_ASIDE = "Set changes aside…"
_OFFER = "git.aside"


class AsidesSide:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._new = 0  # files git does not have yet
        window.sa_name.on_submit(lambda _text: self._set_aside())
        window.sa_yes.observe(lambda _clicks: self._set_aside())
        window.sa_no.observe(lambda _clicks: setattr(window.sa_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.sa_text),
                vb.widget(w.sa_name),
                vb.visible_if(w.sa_new_there, lambda: vb.widget(w.sa_new)),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.sa_no), vb.widget(w.sa_yes))),
            )
        )

    def now(self, new_files: int) -> None:
        self._new = new_files

    def ask(self) -> None:
        w = self.w
        if (unsaved := next(iter(sorted(w._modified)), None)) is not None:
            w.status.value = f"Save {unsaved} first"
            return
        w.sa_name.value = ""
        w.sa_new_there.value = self._new > 0
        w.sa_new.value = True
        w.sa_popup.open = True
        w.sa_name.focus()

    def choose(self, label: str, sha: str, name: str) -> None:
        """An item of a row."""
        actions = {
            LOOK: lambda: self.look(sha),
            TAKE_ASIDE: lambda: self._act("take_back", sha),
            DROP_ASIDE: lambda: self._ask_drop(sha, name),
        }
        if label in actions:
            actions[label]()

    def look(self, sha: str) -> None:
        self._side.show_diff(f"aside {sha[:7]}", lambda: GitStash(self._side.git).diff(sha))

    def refused(self, where: str, go: Callable[[], tuple[bool, str]], said: str) -> None:
        """A checkout of `where` was: if changes are in its way, one line offers to carry them there."""
        if not said.startswith(IN_THE_WAY) or self.w._modified:
            return
        text = f"Your changes are in the way of {where}. Set them aside, switch, and take them back there?"
        carry = functools.partial(self._side._act_named, "carry", f"on the way to {where}", go, of=GitStash)
        self.w._offers.make(Offer(_OFFER, text, "Switch with them", carry, "No, thanks", kept=False, first=True))

    def forget_offer(self) -> None:
        self.w._offers.withdraw(_OFFER)

    def _set_aside(self) -> None:
        w = self.w
        w.sa_popup.open = False
        self._act("set_aside", w.sa_name.value.strip() or "my changes", w.sa_new_there.value and w.sa_new.value)

    def _ask_drop(self, sha: str, name: str) -> None:
        def held(future) -> None:
            self._side.ask(f"Drop “{name}”? {after_dropping(future.result())}", "Drop", lambda: self._act("drop", sha))

        self._side.read(lambda git: _held(self.w.core.local_history, GitStash(git).texts(sha)) + GitStash(git).elsewhere(sha), held)

    def _act(self, name: str, *args) -> None:
        self._side._act_named(name, *args, of=GitStash)


def _held(keeper, texts: dict[str, bytes]) -> list[str]:  # worker thread
    """The local history gets them; answers with those it cannot keep."""
    if keeper is None:
        return list(texts)
    try:
        kept = {path: keeper.keep_text(path, data, BY) for path, data in texts.items()}
        return [path for path, answer in kept.items() if not answer.result()]
    except (RuntimeError, OSError, sqlite3.Error):
        return list(texts)
