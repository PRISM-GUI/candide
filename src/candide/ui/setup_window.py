"""Set Up: the tools this project and Candide use, what is missing, and one click to get each. Held by the
window, `w`: its su_* fields."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from candide.core import setup
from candide.core.build_system import build_system
from candide.core.python_env import read_project
from candide.core.trust import Trust
from candide.ui.github_window import open_web
from candide.ui.offers import Offer

_OFFER = "setup"
_DO = {setup.Typed: "click for the command", setup.ServerInstall: "click to install", setup.Page: "click for its page"}


def row(check: setup.Check) -> str:
    if not check.missing:
        return f"\u2713  {check.title} \u2013 {check.why}"
    note = f"{check.problem}, {_DO[type(check.fix)]}" if check.fix else check.problem
    return f"\u2717  {check.title}: {note} \u2013 {check.why}"


def offer_text(missing: list[setup.Check]) -> str:
    names = [check.title for check in missing]
    said = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return f"This project uses something that is not installed: {said}."


class SetupSide:
    def __init__(self, window):
        self.w = window
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-setup")
        self._closed = False
        self._shown: list[setup.Check] = []
        self.needed: list[setup.Check] = []  # by the project, and missing
        window.su_rows.observe_selected(self._chosen)
        window.su_again.observe(lambda _clicks: self.look())
        window.su_close.observe(lambda _clicks: setattr(window.su_popup, "open", False))

    def close(self) -> None:
        self._closed = True
        self._worker.shutdown(wait=False, cancel_futures=True)

    def start(self) -> None:
        """Looks once at what the project needs, to offer what is missing. Not in a folder of strangers: what
        it needs is their word."""
        if Trust().trusts(self.w.core.workspace.root):
            self.look()

    def show(self) -> None:
        self.w.su_popup.open = True
        self.look()

    def look(self) -> None:
        if not self._closed:
            self.w.su_note.value = "Looking…"
            self._worker.submit(self._checks).add_done_callback(lambda future: self.w._post(lambda: self._show(future)))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.su_title),
                vb.widget(w.su_note),
                vb.list(w.su_rows, selectable=True),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.su_again), vb.widget(w.su_close))),
            )
        )

    def _checks(self) -> list[setup.Check]:
        core, w = self.w.core, self.w
        suffixes = {path.rpartition(".")[2] for path in core.workspace.files()}
        there = {language.name: language for suffix in suffixes if (language := core.languages.for_path(f"a.{suffix}"))}
        return setup.checks(
            [there[name] for name in sorted(there)],
            build=build_system(core),
            python=read_project(core.workspace.root) is not None,
            on_github=w._github is not None,
        )

    def _show(self, future) -> None:
        if self._closed or future.cancelled():
            return
        if future.exception() is not None:
            self.w.su_note.value = f"Cannot look: {future.exception()}"
            return
        checks = future.result()
        missing = [check for check in checks if check.missing]
        self.w.su_note.value = f"{len(missing)} missing" if missing else "Everything is there"
        self._shown = checks
        self.w.su_rows.replace_all([row(check) for check in checks])
        self.needed = needed = [check for check in missing if check.needed]
        self.w._start.project.refresh()
        if needed:
            self.w._offers.make(Offer(_OFFER, offer_text(needed), "Set up\u2026", self.show))
        else:
            self.w._offers.withdraw(_OFFER)

    def _chosen(self, index: int | None) -> None:
        if index is not None and index < len(self._shown):
            self.w.su_rows.selected = None  # to be clicked again
            self._fix(self._shown[index])

    def _fix(self, check: setup.Check) -> None:
        fix, w = check.fix, self.w
        if not check.missing or fix is None:
            return
        w.su_popup.open = False
        if isinstance(fix, setup.Typed):
            w._terminals.type(fix.command)
            w.status.value = "Read the command, then Enter runs it"
        elif isinstance(fix, setup.ServerInstall):
            w._install(fix.language, fix.server)
        else:
            open_web(fix.url)
