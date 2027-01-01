"""Renaming a file or a folder: its tabs, breakpoints, bookmarks and place among the recent files follow, and so do
the lines that name it: Python's imports, Rust's `mod` and `use` lines, #include lines, the sources listed for Meson
and CMake."""

from __future__ import annotations

import concurrent.futures
import functools
import logging
import pathlib
import posixpath
import threading
import time

from candide.core.file_moves import moved, naming_edits
from candide.core.files import project_text, when_not_read
from candide.core.imports import PYTHON_SUFFIXES
from candide.core.include_folders import include_folders
from candide.core.languages import Languages
from candide.core.panels import panel_names, with_names
from candide.core.python_moves import import_edits
from candide.core.python_names import string_edits
from candide.core.rust_moves import SUFFIX as RUST, still_named
from candide.ui.editor_lsp import is_outside
from candide.ui.outside_moves import OutsideMoves
from candide.ui.rename import by_file

_LOGGER = logging.getLogger(__name__)
_WAIT_SECONDS = 8.0  # for the language server, its start included; the file is renamed all the same


class _Arranged:
    """Where the tabs are: the dock puts one with a new name last, so what it had is put back with the new names."""

    def __init__(self, layout):
        self._docked, self._floating = layout.value, layout.floating
        self._auto_hidden, self._places = layout.auto_hidden, layout.places

    def names(self) -> list[str]:
        return [*panel_names(self._docked), *self._floating, *(entry["name"] for entry in self._auto_hidden)]

    def put_back(self, layout, names: dict[str, str]) -> None:
        def renamed(entries: list[dict]) -> list[dict]:
            return [{**entry, "name": names.get(entry["name"], entry["name"])} for entry in entries]

        layout.value = with_names(self._docked, names)
        layout.floating = [names.get(name, name) for name in self._floating]
        layout.auto_hidden, layout.places = renamed(self._auto_hidden), renamed(self._places)


class FileMoves:
    """Held by the window, `w`."""

    def __init__(self, window):
        self.w = window
        self.outside = OutsideMoves(window, self)

    def rename(self, old: str, new: str) -> None:
        """Logic thread. What names the file is looked for first: afterwards the language server
        knows no file of that name."""
        self.w.status.value = f"Renaming {old}\u2026"
        texts = self.w.core.documents.texts()
        threading.Thread(target=self._look, args=(old, new, texts), daemon=True).start()

    def _look(self, old: str, new: str, texts: dict[str, str]) -> None:
        try:
            edits, left = self._edits(old, new, texts)
        except Exception:
            _LOGGER.exception("what names %s was not found", old)
            edits, left = None, []
        self.w._post(functools.partial(self._rename, old, new, texts, edits, left))

    def _edits(self, old: str, new: str, texts: dict[str, str]) -> tuple[list, list[str]]:
        """The edits, and the files left to change by hand."""
        files = self.w.core.workspace.files()
        read = functools.partial(project_text, self.w.core.workspace.root, texts)
        named, left = self._named_in(files, read, old, new)
        # basedpyright follows a new name, in the code below the imports too, but not another folder.
        asked = self._server_edits(files, old, new)
        edits = named + [edit for some in asked.values() for edit in some]
        if not asked.get("python"):  # nothing else knows the imports of a Python file
            imports, others = import_edits(files, read, old, new)
            edits, left = edits + imports, _once(left + others)
        if any(moved(path, old, new) for path in files if path.endswith(RUST)):
            left = _once(left + still_named(files, read, asked.get("rust", []), old, new))
        return edits, left

    def edits_after(self, old: str, new: str, texts: dict[str, str]) -> tuple[list, list[str]]:
        """The same once `old` is `new` on disk and in `texts`: no language server can be asked any more."""
        workspace = self.w.core.workspace

        def read(path: str) -> str | None:
            return project_text(workspace.root, texts, moved(path, old, new) or path)

        files = [moved(path, new, old) or path for path in workspace.files()]
        named, left = self._named_in(files, read, old, new)
        edits, others = import_edits(files, read, old, new)
        return named + edits, _once(left + others)

    def _named_in(self, files: list[str], read, old: str, new: str) -> tuple[list, list[str]]:
        """What names it but Python's imports."""
        workspace = self.w.core.workspace
        named, left = naming_edits(files, read, old, new, include_folders(workspace.active_build, workspace.root))
        strings, others = string_edits(files, read, old, new)
        return named + strings, _once(left + others)

    def _server_edits(self, files: list[str], old: str, new: str) -> dict[str, list]:
        """What each language server says of the new name, by language: nothing for a language that is not asked,
        none of them for a file that goes to another folder."""
        if posixpath.dirname(old) != posixpath.dirname(new):
            return {}
        return {language: self._asked(language, path, old, new) for language, path in self._to_ask(files, old, new).items()}

    def _to_ask(self, files: list[str], old: str, new: str) -> dict[str, str]:
        """Each language of the project that may name it, and one of its files to open: which starts its server."""
        asked: dict[str, str] = {}
        sources = [path for path in files if _is_python(path)]
        python = next((path for path in sources if moved(path, old, new)), None)
        if python is not None and len(sources) > 1:  # nothing else could import it
            asked[_language_name(self.w.core.languages, python)] = python
        rust = next((path for path in files if path.endswith(RUST) and moved(path, old, new)), None)
        if rust is not None:
            asked[_language_name(self.w.core.languages, rust)] = rust
        return asked

    def _asked(self, language: str, path: str, old: str, new: str) -> list:
        core, give_up = self.w.core, time.monotonic() + _WAIT_SECONDS
        core.documents.open(path, lease=True)  # which starts its language server
        try:
            provider = core.code_model.provider_of(language)
            ready = getattr(provider, "wait_ready", None)
            if ready is not None and not ready(max(0.0, give_up - time.monotonic())):
                return []
            return core.code_model.file_moved_async(language, old, new).result(max(0.0, give_up - time.monotonic()))
        except concurrent.futures.TimeoutError:
            _LOGGER.warning("the language server of %s did not say in time what names %s", language, old)
            return []
        finally:
            core.documents.release(path)

    def _rename(self, old: str, new: str, asked_on: dict[str, str], edits: list | None, by_hand: list[str]) -> None:
        root = self.w.core.workspace.root
        try:
            when_not_read(lambda: (root / old).rename(root / new))
        except OSError as error:
            self.w.status.value = f"Could not rename {old}: {error.strerror or error}"
            return
        self.follow(old, new)
        self.w.status.value = f"Renamed to {new}{self.change_names(old, new, asked_on, edits, by_hand)}"

    def change_names(self, old: str, new: str, asked_on: dict[str, str], edits: list | None, by_hand: list[str]) -> str:
        """Edits the files that name `old`, which is `new` by now; what to say of it."""
        if edits is None:
            return "; what names it was not changed"
        done, left = [], []
        for path, some in by_file(edits).items():
            now = moved(path, old, new) or path
            (done if self._edit(path, now, some, asked_on) else left).append(now)
        by_hand = [moved(path, old, new) or path for path in by_hand]
        done = [path for path in done if path not in by_hand]
        left += [path for path in by_hand if path not in left]
        said = f", and in {_named(done)}" if done else ""
        return f"{said}; still named in {_named(left)}" if left else said

    def _edit(self, before: str, path: str, edits: list, asked_on: dict[str, str]) -> bool:
        document = self.w._documents.get(path)
        if document is not None and before in asked_on and document.text != asked_on[before]:
            return False  # typed in meanwhile: the places are not the same any more
        return not is_outside(path) and self.w._changing.could_apply(path, edits)

    def follow(self, old: str, new: str) -> None:
        """Logic thread, once `old` is `new` on disk."""
        self.outside.followed(old, new)
        self.follow_tabs(old, new)

    def follow_tabs(self, old: str, new: str) -> None:
        w = self.w
        w._kept.moved(old, new)
        for marks in (w.core.breakpoints, w.core.bookmarks):
            for path in marks.paths():
                if now := moved(path, old, new):
                    marks.move(path, now)
        for path in w._recent_files.paths_kept():
            if now := moved(path, old, new):
                w._recent_files.move(path, now)
        for path in w.core.run_options.programs():
            if now := moved(path, old, new):
                w.core.run_options.move(path, now)
        files = {*w._documents.keys() - w._library, *w._folded.paths()}
        w._folded.moved({path: now for path in files if (now := moved(path, old, new))})
        shown, arranged = w.current_file.value, _Arranged(w.layout)
        for path in [path for path in w._documents if moved(path, old, new)]:
            self._open_again(path, moved(path, old, new))
        for path in w._notebooks.paths():
            if now := moved(path, old, new):
                w._notebooks.moved(path, now)
        for path in w._scripts.paths():
            if now := moved(path, old, new):
                w._scripts.moved(path, now)
        for path in w._http.paths():
            if now := moved(path, old, new):
                w._http.moved(path, now)
        diffs = w._git.renamed(old, new)
        tabs = set(w.open_files.to_list())
        names = {name: now for name in arranged.names() if (now := moved(name, old, new) or diffs.get(name)) in tabs}
        if names:
            arranged.put_back(w.layout, names)
        w.current_file.value = moved(shown, old, new) or diffs.get(shown, shown)

    def _open_again(self, old: str, new: str) -> None:
        w = self.w
        tabs, was_open = w.open_files.to_list(), w.core.documents.get(old) is not None
        w.core.documents.close(old)
        w.document_renamed(old, new)
        if old in tabs:
            w._open(new, recent=False, focus=False)
            w.open_files.erase(tabs.index(old))
        elif was_open:
            w.core.documents.open(new)
        if new in w._modified and w.core.documents.get(new) is not None:
            w.core.documents.change(new, w._documents[new].text)


def _once(paths: list[str]) -> list[str]:
    return list(dict.fromkeys(paths))


def _is_python(path: str) -> bool:
    return pathlib.PurePosixPath(path).suffix.lower() in PYTHON_SUFFIXES


def _language_name(languages: Languages, path: str) -> str:
    language = languages.for_path(path)
    return language.name if language is not None else ""


def _named(paths: list[str]) -> str:
    return paths[0] if len(paths) == 1 else f"{len(paths)} files"
