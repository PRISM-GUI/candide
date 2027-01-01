"""What is done with several open files at once: save them all, close them all, and open again one just closed."""

from __future__ import annotations

from candide.core import build_system
from candide.ui.quit_window import listed

_KEPT_CLOSED = 50


_READERS = frozenset(
    {
        "run.file", "run.target", "run.own", "run.again", "run.find_errors", "run.find_test_errors", "tests.run", "tests.run_failed",
        "tests.find", "tests.find_breaking_commit", "go.find_races", "cargo.find_errors",
        "debug.file", "debug.target", "debug.test", "debug.build_test", "debug.restart",
        "run.profile_file", "run.profile_target", "run.profile_test", "run.profile_build_test", "run.profile_compiling", "run.sizes",
        "run.window_picture", "run.time",
        "micropython.load",
        "commit_checks.run", "code.interface_changes",
    }
)
_NOT_READING = ("cancel", "select", "use_board", "lacking", "libraries", "install_library", "install_compiler", "examples", "setup_choices", "clean", "delete_folder")


def reads_files(command: str) -> bool:
    """Whether `command` runs, tests, debugs or builds what is on the disk."""
    return command in _READERS or (command.startswith(build_system.of_builds()) and command.partition(".")[2] not in _NOT_READING)


def question(unsaved: list[str]) -> str:
    return f"Not saved:\n{listed(unsaved)}"


class TabsSide:
    """Held by the window, `w`: its ct_* fields."""

    def __init__(self, window):
        self.w = window
        self._closed: list[str] = []  # files whose tab was closed, the last one last
        window.ct_save.observe(lambda _clicks: self._save_and_close())
        window.ct_discard.observe(lambda _clicks: self._discard_and_close())
        window.ct_cancel.observe(lambda _clicks: setattr(window.ct_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.ct_text),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.ct_cancel), vb.widget(w.ct_discard), vb.widget(w.ct_save))),
            )
        )

    def chosen(self, label: str) -> None:
        action = {
            "Save All": self.save_all,
            "Close Tab": self.close_shown,
            "Close All": self.close_all,
            "Reopen Closed Tab": self.reopen,
        }.get(label)
        if action is not None:
            action()

    def save_all(self) -> bool:
        """Also the files with unsaved edits whose tab was closed. Whether all were saved."""
        w, paths = self.w, sorted(self.w._modified)
        for path in paths:
            try:
                w._save_file(path)
            except OSError as error:
                w.status.value = f"cannot save {path}: {error.strerror or error}"
                return False
        if paths:
            w._tests_after_save(paths)
        w.status.value = f"Saved {paths[0] if len(paths) == 1 else f'{len(paths)} files'}" if paths else "Nothing to save"
        return True

    def save_edited(self) -> None:
        """Before a run: the files as the editors show them. Not the notebooks, nor one deleted meanwhile, which
        would come back. OSError, with the name, for one that cannot be saved."""
        w = self.w
        for path in sorted(w._modified & w._documents.keys()):
            if (w.core.workspace.root / path).is_file():
                try:
                    w._save_file(path)
                except OSError as error:
                    raise OSError(f"cannot save {path}: {error.strerror or error}") from error

    def close_shown(self) -> None:
        names = self.w.open_files.to_list()
        if self.w.current_file.value in names:
            self.w.open_files.erase(names.index(self.w.current_file.value))

    def close_all(self) -> None:
        unsaved = sorted(self.w._modified & set(self.w.open_files.to_list()))
        if unsaved:
            self.w.ct_text.value = question(unsaved)
            self.w.ct_popup.open = True
        else:
            self._close_every_tab()

    def _save_and_close(self) -> None:
        self.w.ct_popup.open = False
        if self.save_all():
            self._close_every_tab()

    def _discard_and_close(self) -> None:
        """A file with no unsaved edits is read from the disk when it is opened again."""
        self.w.ct_popup.open = False
        self.w._modified -= set(self.w.open_files.to_list())
        self._close_every_tab()

    def _close_every_tab(self) -> None:
        """But the reviews with unsaved edits: they are saved from their tab."""
        w = self.w
        for index, name in reversed(list(enumerate(w.open_files.to_list()))):
            if not w._review.is_unsaved(name):
                w.open_files.erase(index)

    def closed(self, paths: set[str]) -> None:
        self._closed = [path for path in self._closed if path not in paths] + sorted(paths)
        del self._closed[:-_KEPT_CLOSED]

    def reopen(self) -> None:
        """The file whose tab was closed last, of those still there."""
        w, shown = self.w, set(self.w.open_files.to_list())
        while self._closed:
            path = self._closed.pop()
            if path not in shown and (w.core.workspace.root / path).is_file():
                w._open(path)
                return
        w.status.value = "No closed tab to open again"
