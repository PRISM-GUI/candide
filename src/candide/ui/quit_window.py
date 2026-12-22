"""The question asked before Candide closes and something would be lost."""

from __future__ import annotations

from collections.abc import Collection

import prism

_SHOWN_NAMES = 8


def question(files: Collection[str], reviewed: Collection[str], shells: Collection[str]) -> str:
    """What closing now would lose; empty when nothing."""
    parts = [
        ("Not saved:", files),
        ("Not saved, in a review (Ctrl+S in its tab saves it):", reviewed),
        ("Still running in a terminal:", shells),
    ]
    return "\n\n".join(f"{title}\n{_listed(sorted(names))}" for title, names in parts if names)


def _listed(names: list[str]) -> str:
    more = [f"and {len(names) - _SHOWN_NAMES} more"] if len(names) > _SHOWN_NAMES else []
    return "\n".join([*names[:_SHOWN_NAMES], *more])


class QuitSide:
    """Held by the window, `w`: its qt_* fields."""

    def __init__(self, window, quit=None):
        self.w = window
        self._quit = quit or prism.quit
        window.qt_save.observe(lambda _clicks: self.save_and_quit())
        window.qt_quit.observe(lambda _clicks: self._quit())
        window.qt_cancel.observe(lambda _clicks: setattr(window.qt_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.qt_text),
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.qt_can_save, lambda: vb.widget(w.qt_save)),
                        vb.widget(w.qt_quit),
                        vb.widget(w.qt_cancel),
                    )
                ),
            )
        )

    def may_close(self) -> bool:
        """The user closes the window: False when something would be lost, and the question shows."""
        w = self.w
        text = question(w._modified, w._review.unsaved_paths(), w._terminals.busy_names())
        if text:
            w.qt_text.value = text
            w.qt_can_save.value = bool(w._modified)
            w.qt_popup.open = True
        return not text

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
            self._quit()
