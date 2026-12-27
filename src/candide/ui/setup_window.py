"""Set Up: the tools this project and Candide use, what is missing, and one click to get each. Held by the
window, `w`: its su_* fields."""

from __future__ import annotations

import functools
from concurrent.futures import Future, ThreadPoolExecutor

from candide.core import setup
from candide.core.trust import Trust
from candide.plugins.lsp_language import LspLanguage
from candide.plugins.project_setup import project_checks
from candide.ui.command_watch import CommandWatch
from candide.ui.github_window import open_web
from candide.ui.offers import Offer
from candide.ui.suite_install import SuiteInstall

_OFFER = "setup"
_INSTALLED_HERE = (setup.ServerInstall, setup.DebuggerInstall)  # with nothing to read or to choose first
_DO = {setup.Typed: "click for the command", setup.ServerInstall: "click to install", setup.DebuggerInstall: "click to install", setup.FpgaTools: "click to download", setup.OwnCommand: "click to install", setup.Page: "click for its page"}


def row(check: setup.Check) -> str:
    if not check.missing:
        note = f", {check.note}" if check.note else ""
        log_in = f": {_DO[type(check.then)]}" if check.then else ""
        return f"\u2713  {check.title} \u2013 {check.why}{note}{log_in}"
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
        self._looking: Future | None = None  # the last look: what one before it finds is out of date
        self._shown: list[setup.Check] = []
        self.needed: list[setup.Check] = []  # by the project, and missing
        window.su_rows.observe_selected(self._chosen)
        self._watch: CommandWatch | None = None
        self._suite = SuiteInstall(window, self.look)
        window.su_offers.observe(lambda _clicks: self._ask_back())
        window.su_again.observe(lambda _clicks: self.look())
        window.su_close.observe(lambda _clicks: setattr(window.su_popup, "open", False))

    def close(self) -> None:
        self._closed = True
        self._stop_watching()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def start(self) -> None:
        """Looks once at what the project needs, to offer what is missing. Not in a folder of strangers: what
        it needs is their word."""
        if Trust().trusts(self.w.core.workspace.root):
            self.look()

    def show(self) -> None:
        self.w.su_refused.value = self.w._offers.any_refused
        self.look()
        self.w.su_popup.open = True

    def look(self) -> None:
        if not self._closed:
            self.w.su_note.value = "Looking…"
            self._looking = self._worker.submit(self._checks)
            self._looking.add_done_callback(lambda future: self.w._post(lambda: self._show(future)))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.su_title),
                vb.widget(w.su_note),
                vb.list(w.su_rows, selectable=True),
                vb.hstack(lambda: (vb.visible_if(w.su_refused, lambda: vb.widget(w.su_offers)), vb.spacer(), vb.widget(w.su_again), vb.widget(w.su_close))),
            )
        )

    def _checks(self) -> list[setup.Check]:
        self.w.core.settled.wait()
        return project_checks(self.w.core)

    def _show(self, future) -> None:
        if self._closed or future is not self._looking or future.cancelled():
            return
        if future.exception() is not None:
            self.w.su_note.value = f"Cannot look: {future.exception()}"
            return
        checks = future.result()
        missing = [check for check in checks if check.missing]
        self.w.su_note.value = f"{len(missing)} missing" if missing else "Everything is there"
        came = {check.title for check in self._shown if check.missing} & {check.title for check in checks if not check.missing}
        if "GitHub" in came and self.w._github is not None:
            self.w._github.refresh()
        if came:
            self._start_servers()
        if setup.RUST_SOURCES in came and isinstance(analyzer := self.w.core.code_model.provider_of("rust"), LspLanguage):
            analyzer.restart()  # it looks for them as it starts
        self._shown = checks
        self.w.su_rows.replace_all([row(check) for check in checks])
        self.needed = needed = [check for check in missing if check.needed]
        self.w._start.project.refresh()
        if needed:
            ours = needed[0].fix if len(needed) == 1 and isinstance(needed[0].fix, _INSTALLED_HERE) else None
            self.w._offers.make(Offer(_OFFER, offer_text(needed), "Install" if ours else "Set up\u2026", functools.partial(self.do, ours) if ours else self.show))
        else:
            self.w._offers.withdraw(_OFFER)

    def _chosen(self, index: int | None) -> None:
        if index is not None and index < len(self._shown):
            self.w.su_rows.selected = None  # to be clicked again
            self._fix(self._shown[index])

    def _start_servers(self) -> None:
        for provider in self.w.core.code_model.providers():
            if isinstance(provider, LspLanguage):
                provider.start_missing()

    def _fix(self, check: setup.Check) -> None:
        fix = check.fix if check.missing else check.then
        if fix is not None:
            self.do(fix)

    def do(self, fix: setup.Fix) -> None:
        w = self.w
        w.su_popup.open = False
        if isinstance(fix, setup.Typed):
            self._look_after(w._terminals.type(fix.command))
            w.status.value = "Read the command, then Enter runs it"
        elif isinstance(fix, setup.ServerInstall):
            w._install(fix.language, fix.server)
        elif isinstance(fix, setup.DebuggerInstall):
            w._run_command("debug.install_adapter", worker=w._installer, language=fix.language, adapter=fix.debugger)
        elif isinstance(fix, setup.FpgaTools):
            self._suite.ask()
        elif isinstance(fix, setup.OwnCommand):
            w._run_command(fix.name, worker=w._installer)
        else:
            open_web(fix.url)

    def _look_after(self, term) -> None:
        """Looks again each time a command ends in that terminal, for as long as it is open."""
        self._stop_watching()
        if term is not None:
            self._watch = CommandWatch(self.w._post, lambda: self.w._terminals.runs_a_command(term), self.look)

    def _stop_watching(self) -> None:
        if self._watch is not None:
            self._watch.stop()

    def _ask_back(self) -> None:
        self.w._offers.ask_back()
        self.w.su_popup.open = False
        self.look()
