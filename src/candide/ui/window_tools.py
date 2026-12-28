"""What an agent can ask of the window: what the user looks at, to be shown a file, and what the
output panels hold. A command runs on any thread; the fields are read on the logic thread."""

from __future__ import annotations

import concurrent.futures

from candide.core.core import NoWindow
from candide.core.workspace import is_network_path
from candide.ui.context_menus import selected_text

_ANSWER_SECONDS = 5.0
_MOST_SELECTED = 20_000
_LINE_MOST = 500


class WindowTools:
    """Held by the window, `w`."""

    def __init__(self, window):
        self.w = window

    def context(self) -> dict:
        """What the user looks at now: the shown file with the caret's 1-based line, the text they
        selected, the open files and those with unsaved edits. Ask it when they say "this", "here"
        or "the selected code"."""
        return self.read(self._context)

    def show_file(self, path: str, line: int = 0) -> str:
        """Opens a file of the project in the user's editor, at a 1-based line (0: where it was):
        to show them the place you speak of. It takes the place of what they look at, so not for
        each file you read."""
        if is_network_path(path):
            return f"no file {path} in the project"
        root = self.w.core.workspace.root.resolve()
        target = (root / path).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return f"no file {path} in the project"
        key = target.relative_to(root).as_posix()

        def show() -> None:  # the user may be typing to the agent: the keyboard stays where it is
            if line > 0:
                self.w._go_to_line(key, line - 1, focus=False)
            else:
                self.w._open(key, focus=False)

        if not self.w._post(show):
            raise NoWindow
        return "shown"

    def output(self, panel: str = "run", lines: int = 100) -> str:
        """The last lines of an output panel the user sees: "run" (programs and tests), "build",
        "console" (the Python console that scripts Candide) or "debug_console"."""
        fields = {"run": "run_lines", "build": "build_lines", "console": "console_lines", "debug_console": "debug_console_lines"}
        if panel not in fields:
            return f"no panel {panel!r}: one of {', '.join(fields)}"
        return _last(self.read(lambda: getattr(self.w, fields[panel]).text), lines) or "empty"

    def terminal_text(self, lines: int = 100) -> str:
        """The last lines of the terminal the user has in front."""

        def front() -> str | None:
            term = self.w._terminals.in_front()
            return None if term is None else _last(term.text, lines)

        text = self.read(front)
        return "no terminal is open" if text is None else text or "empty"

    def _context(self) -> dict:
        w = self.w
        path = w.current_path
        document = w._documents.get(path) if path is not None else None
        here = {"file": path or "", "line": 0, "selected": ""}
        if document is not None:
            start, end = document.selection
            chosen = "" if start == end else selected_text(document.text, (start, end))
            here |= {"line": document.caret[0] + 1, "selected": chosen[:_MOST_SELECTED]}
        return here | {"open_files": sorted(path for path in w.open_files.to_list() if path in w._documents), "unsaved": sorted(w._modified)}

    def read(self, read):
        answer: concurrent.futures.Future = concurrent.futures.Future()

        def run() -> None:
            try:
                answer.set_result(read())
            except Exception as error:
                answer.set_exception(error)

        if not self.w._post(run, owed=True):
            raise NoWindow
        return answer.result(_ANSWER_SECONDS)


def _last(text: str, lines: int) -> str:
    kept = text.rstrip().splitlines()[-max(1, min(lines, _LINE_MOST)) :]
    return "\n".join(kept)
