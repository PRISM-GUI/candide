"""The Meson panel's Wraps tab: the project's wraps, their status, update (with the keys it
dropped shown, to restore), redownload (asked first: it deletes the subproject's folder), copying
its patch files into it again and adding one from WrapDB. Reads run on the window's command worker, changes on its build worker
(one Meson job at a time); results are posted back to the logic thread."""

from __future__ import annotations

import functools
from collections.abc import Iterable
from concurrent.futures import Future
from concurrent.futures import Future

from candide.core.build_sources import TOP, source_of
from candide.plugins.meson_wraps import Wrap, made_of_another_wrap, read_wraps, stale_copies
from candide.ui.git_view import Row
from candide.ui.offers import Offer
from candide.ui.wraps_view import wrap_rows

REDOWNLOAD_QUESTION = (
    "Download this subproject again? Its folder under subprojects/ is deleted first, "
    "with any change made in it."
)


OUTPUT_ROWS = 6


_PATCH_OFFER = "meson.patch_files."  # and the wrap's name


def _patch_text(name: str, files: list[str]) -> str:
    which = files[0] if len(files) == 1 else f"{files[0]} and {len(files) - 1} more"
    return f"The subproject {name} has not the patch files of subprojects/packagefiles: {which}. A copy replaces those in its folder"


def _nothing() -> None:
    pass


def _worked(done: Future) -> bool:
    return not done.cancelled() and done.exception() is None and done.result().exit_code == 0


def _lost_text(lost: dict) -> str:
    names = ", ".join(sorted(lost))
    return f"{names}: the update dropped keys of yours. Select a row under Lost on update, then Restore"


class WrapsSide:
    """Held by the window, `w`: its wraps_* fields, quick-open chooser and workers."""

    def __init__(self, window):
        self.w = window
        self._status: dict[str, str] = {}
        self._rows: list[Row] = []
        self._offered: set[str] = set()  # the wraps whose patch files are offered
        self._reading: Future | None = None  # the last reading of the wraps asked for
        self._paths: dict[str, str] = {}  # wrap name -> its .wrap file, workspace-relative
        self._asked: str | None = None  # the wrap the redownload question is about
        for button, act in (
            (window.wraps_status, self._check_status),
            (window.wraps_update, self._update_selected),
            (window.wraps_update_all, lambda: self._update(None)),
            (window.wraps_restore, self._restore),
            (window.wraps_redownload, self._ask_redownload),
            (window.wraps_copy, self._copy_patch_files),
            (window.wraps_add, self._search),
            (window.wraps_yes, self._redownload),
        ):
            button.observe(lambda _clicks, act=act: act())
        window.wraps_no.observe(lambda _clicks: setattr(window.wraps_confirm, "open", False))

    def build_tab(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                # Three short rows: they fit a side panel, where one long row was cut.
                vb.hstack(w.wraps_status, w.wraps_update, w.wraps_update_all),
                vb.hstack(w.wraps_restore, w.wraps_redownload),
                vb.hstack(w.wraps_copy),
                vb.hstack(w.wraps_query, w.wraps_add),
                vb.tree(w.wraps_rows, detail=False, filter=True),
                vb.when_empty(w.wraps_none),
                vb.log_view(w.wraps_lines, rows=OUTPUT_ROWS),
            )
        )

    def build_confirm(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.widget(w.wraps_question), vb.hstack(lambda: (vb.spacer(), vb.widget(w.wraps_no), vb.widget(w.wraps_yes)))))

    def refresh(self) -> None:
        if self._available():  # quietly: it follows actions whose message must stay
            self._reading = self._submit(self.w._runner, self._run, then=self._show, quiet=True)

    def files_changed(self, paths: Iterable[str]) -> None:
        waits = self._reading is not None and not (self._reading.running() or self._reading.done())
        if not waits and any("subprojects" in path.split("/") for path in paths):  # a download changes many files
            self.refresh()

    def _available(self) -> bool:
        return "meson.wraps" in {info.name for info in self.w.core.commands.list()}

    def _run(self):
        commands = self.w.core.commands
        wraps = commands.run("meson.wraps")
        stale = {wrap.name: stale_copies(wrap.path.parent.parent, wrap) for wrap in wraps}
        older = {wrap.name for wrap in wraps if made_of_another_wrap(wrap)}
        return wraps, stale, older, commands.run("meson.wrap_lost")

    def _show(self, read) -> None:
        wraps, stale, older, lost = read
        root = self.w.core.workspace.root
        self._paths = {wrap.name: wrap.path.relative_to(root).as_posix() for wrap in wraps}
        self._rows = wrap_rows(wraps, self._status, lost, stale, older)
        self.w.wraps_rows_source.show(
            [row.label for row in self._rows],
            [functools.partial(self._open, row.target[1]) if row.target and row.target[0] == "wrap" else _nothing
             for row in self._rows],
        )
        self.w.wraps_none.value = "The project has no wrap: Add brings a library from WrapDB"
        self.w.wraps_rows.refresh()
        self._offer_patch_files(stale)

    def _offer_patch_files(self, stale: dict[str, list[str]]) -> None:
        """Before Meson fails on a subproject that lacks them, or builds it with the old ones."""
        lacking = {name: files for name, files in stale.items() if files}
        for name in self._offered - lacking.keys():  # copied, or the wrap itself is gone
            self.w._offers.withdraw(f"{_PATCH_OFFER}{name}")
        self._offered = set(lacking)
        for name, files in lacking.items():
            self.w._offers.make(Offer(f"{_PATCH_OFFER}{name}", _patch_text(name, files), "Copy Patch Files", functools.partial(self._copy, name)))

    def _open(self, name: str) -> None:
        if name in self._paths:
            self.w._open(self._paths[name])

    def _selected_name(self, *kinds: str) -> str | None:
        index = self.w.wraps_rows.selected
        row = self._rows[index] if index is not None and 0 <= index < len(self._rows) else None
        return row.target[1] if row is not None and row.target is not None and row.target[0] in kinds else None

    def _read(self, call, *args, then) -> None:
        self._submit(self.w._runner, call, *args, then=then)

    def _change(self, call, *args, then) -> None:
        self._submit(self.w.core.builder, call, *args, then=then)

    def _submit(self, worker, call, *args, then, quiet: bool = False) -> Future:
        if not quiet:
            self.w.status.value = "meson…"
        future = worker.submit(call, *args)
        future.add_done_callback(lambda done: self.w._post(lambda: self._done(done, then, quiet)))
        return future

    def _done(self, future, then, quiet: bool) -> None:
        try:
            result = future.result()
        except Exception as error:  # a broken wrap file or a failing meson: say so, keep the rows
            self.w.status.value = f"meson: {error}"
            return
        if not quiet:
            self.w.status.value = "Done"
        then(result)

    def _command(self, command: str, /, **args):
        return functools.partial(self.w.core.commands.run, command, **args)

    def _check_status(self) -> None:
        self._read(self._command("meson.wrap_status"), then=self._status_read)

    def _status_read(self, status: dict[str, str]) -> None:
        self._status = status
        self.refresh()

    def _update_selected(self) -> None:
        name = self._selected_name("wrap")
        if name is None:
            self.w.status.value = "Select a wrap first, or Update all"
            return
        self._update(name)

    def _update(self, name: str | None) -> None:
        self._change(self._command("meson.wrap_update", name=name), then=self._updated)

    def there(self) -> list[Wrap]:
        """Those of what is built now."""
        workspace = self.w.core.workspace
        return read_wraps(workspace.root / (source_of(workspace, workspace.active_build) or TOP))

    def update_and_build(self, wrap: Wrap) -> None:
        """After a build that failed in `wrap`."""
        self._change(self._command("meson.wrap_update", name=wrap.name), then=functools.partial(self._build_with, wrap))

    def _build_with(self, before: Wrap, lost: dict) -> None:
        self._updated(lost)
        now = next((each for each in self.there() if each.name == before.name), before)
        if now.version == before.version:
            self.w.status.value = f"{before.name} {before.version} is the newest there is on WrapDB"
        elif not lost:  # else the user looks at that first
            configured = self.w._run_command("meson.reconfigure", worker=self.w.core.builder)
            configured.add_done_callback(lambda done: self.w._post(lambda: _worked(done) and self.w._run_command("meson.build", worker=self.w.core.builder)))

    def _updated(self, lost: dict) -> None:
        self._status = {}  # what was outdated may not be any more
        self.refresh()
        if lost:
            self.w.status.value = _lost_text(lost)

    def _restore(self) -> None:
        name = self._selected_name("lost", "wrap")
        if name is None:
            self.w.status.value = "Select a wrap under Lost on update first"
            return
        self._change(self._command("meson.wrap_restore", name=name), then=lambda ok: self._restored(name, ok))

    def _restored(self, name: str, ok: bool) -> None:
        self.w.status.value = f"{name}: keys restored" if ok else f"{name}: nothing to restore"
        self.refresh()

    def _ask_redownload(self) -> None:
        name = self._selected_name("wrap")
        if name is None:
            self.w.status.value = "Select a wrap first"
            return
        self._asked = name
        self.w.wraps_question.value = f"{name}: {REDOWNLOAD_QUESTION}"
        self.w.wraps_confirm.open = True

    def _redownload(self) -> None:
        self.w.wraps_confirm.open = False
        self._change(self._command("meson.wrap_redownload", name=self._asked), then=self._acted)

    def _acted(self, result: tuple[bool, str]) -> None:
        ok, output = result
        lines = output.strip().splitlines()
        self.w.status.value = lines[-1] if lines else ("Done" if ok else "meson failed")
        self.refresh()

    def _copy_patch_files(self) -> None:
        name = self._selected_name("wrap")
        if name is None:
            self.w.status.value = "Select a wrap first"
            return
        self._copy(name)

    def _copy(self, name: str) -> None:
        self._change(self._command("meson.wrap_copy_patch_files", name=name), then=self._acted)

    def _search(self) -> None:
        query = self.w.wraps_query.value.strip()
        if not query:
            self.w.status.value = "Type part of a wrap's name, then Add"
            return
        self._read(self._command("meson.wrap_search", query=query), then=self._found)

    def _found(self, names: list[str]) -> None:
        if not names:
            self.w.status.value = "No wrap of that name in WrapDB"
            return
        self.w._choose(names, self._install, "Add which wrap to the project?")

    def _install(self, name: str) -> None:
        self._change(self._command("meson.wrap_install", name=name), then=self._acted)
