"""The question asked before Candide closes and something would be lost."""

from __future__ import annotations

from collections.abc import Collection

import prism

_SHOWN_NAMES = 8
_GOES_ON = "The project goes on in the background: its agents, builds and tests are not stopped."


def question(files: Collection[str], reviewed: Collection[str], shells: Collection[str], notebooks: Collection[str] = ()) -> str:
    """What closing now would lose; empty when nothing."""
    parts = [
        ("Not saved:", files),
        ("Not saved, in a review (Ctrl+S in its tab saves it):", reviewed),
        ("Still running in a terminal:", shells),
        ("A cell is still running in:", notebooks),
    ]
    return "\n\n".join(f"{title}\n{listed(sorted(names))}" for title, names in parts if names)


def listed(names: list[str]) -> str:
    more = [f"and {len(names) - _SHOWN_NAMES} more"] if len(names) > _SHOWN_NAMES else []
    return "\n".join([*names[:_SHOWN_NAMES], *more])


class QuitSide:
    """Held by the window, `w`: its qt_* fields."""

    def __init__(self, window, quit=None):
        self.w = window
        self._quit = quit or prism.quit
        self._stop_project = None
        self._saved = self._quit
        window.qt_save.observe(lambda _clicks: self.save_and_quit())
        window.qt_quit.observe(lambda _clicks: self._quit_without())
        window.qt_stop.observe(lambda _clicks: self.stop_project())
        window.qt_cancel.observe(lambda _clicks: setattr(window.qt_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.qt_text),
                vb.hstack(
                    lambda: (
                        vb.spacer(),
                        vb.widget(w.qt_cancel),
                        vb.visible_if(w.qt_can_stop, lambda: vb.widget(w.qt_stop)),
                        vb.widget(w.qt_quit),
                        vb.visible_if(w.qt_can_save, lambda: vb.widget(w.qt_save)),
                    )
                ),
            )
        )

    def goes_on(self, stop_project) -> None:
        """A background project's window: closing it always asks, since its agents work on unseen."""
        self._stop_project = stop_project
        self.w.qt_can_stop.value = True
        self.w.qt_quit.text = "Close the window"

    def stop_project(self) -> None:
        """What it loses was in the question."""
        self.w._kept_edits.drop()
        self._stop_project()

    def _quit_without(self) -> None:
        self.w._kept_edits.drop()
        self._quit()

    def may_close(self) -> bool:
        """The user closes the window: False when something would be lost, or when the project goes on,
        and the question shows."""
        lost = self._lost()
        self._then(self._quit, "close")
        if self._stop_project is not None:
            return self._ask("\n\n".join(filter(None, [_GOES_ON, lost])))
        return not lost or self._ask(lost)

    def may_stop(self) -> bool:
        lost = self._lost()
        self._then(self._stop_project, "stop")
        return not lost or self._ask(f"This project was asked to stop.\n\n{lost}")

    def _then(self, call, what: str) -> None:
        """What "Save all" does once all is saved."""
        self._saved = call
        if self._stop_project is not None:
            self.w.qt_save.text = f"Save all and {what}"

    def _lost(self) -> str:
        w = self.w
        return question(w._modified, w._review.unsaved_paths(), w._terminals.busy_names(), [*w._notebooks.running(), *w._scripts.running()])

    def _ask(self, text: str) -> bool:
        w = self.w
        w.qt_text.value = text
        w.qt_can_save.value = bool(w._modified)
        w.qt_popup.open = True
        return False

    def save_and_quit(self) -> None:
        """Quits once every file is saved. A shell was in the question already: not asked again."""
        w = self.w
        for path in sorted(w._modified):
            try:
                w._write(path)
            except OSError as error:
                w.qt_popup.open = False
                w.status.value = f"cannot save {path}: {error}"
                return
        if w._review.unsaved_paths():
            self.may_close()
        else:
            self._saved()
