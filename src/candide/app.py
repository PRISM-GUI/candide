"""The Candide window: files on the left, editors in the middle, problems below."""

import json
import logging
import os
import pathlib
import tempfile

import prism

from candide.core.core import Core
from candide.ui.files import FileTree
from candide.ui.problems import problems_text
from candide.ui.quick_open import rank

_LOGGER = logging.getLogger(__name__)
_LAYOUT_VERSION = 2

_EXTENSIONS = {
    ".c": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".toml": "toml",
    ".ini": "toml",
}


def status_line(path: str, saved: bool) -> str:
    return f"{path}" + ("" if saved else " (modified)")


def highlight_of(core: Core, path: str) -> str:
    language = core.languages.for_path(path)
    if language is not None and language.highlight:
        return language.highlight
    return _EXTENSIONS.get(pathlib.Path(path).suffix.lower(), "")


def _valid_layout(node, panels: set[str]) -> bool:
    if not isinstance(node, dict):
        return False
    if not isinstance(node.get("panels"), list) or not all(
        isinstance(name, str) and name in panels for name in node["panels"]
    ):
        return False
    if not isinstance(node.get("active"), int):
        return False
    if not isinstance(node.get("vertical"), bool):
        return False
    if not isinstance(node.get("sizes"), list):
        return False
    parts = node.get("parts")
    return isinstance(parts, list) and all(
        _valid_layout(part, panels) for part in parts
    )


class _Window(prism.Model):
    def __init__(self, core: Core, tree_source: FileTree, initial=None):
        super().__init__()
        self.core = core
        self.tree_source = tree_source
        self._path: str | None = None
        self._modified: set[str] = set()
        self._documents: dict[str, object] = {}
        self._open_paths: set[str] = set()
        self._recent: list[str] = []
        self._quick_paths: list[str] = []
        self._reloading: str | None = None
        self._closed = False
        self._unsubscribers = []
        core.panels.add("files", "Files", self._build_files, area="left")
        core.panels.add("editor", "Editor", self._build_editor, area="center")
        core.panels.add("problems", "Problems", self._build_problems, area="bottom")
        self.layout.value = self._initial_layout()
        self._unsubscribers.append(core.workspace.observe(self._workspace_changed))
        self._unsubscribers.append(core.facts.observe(self._facts_changed))
        self._unsubscribers.append(core.observe_status(self._server_status))
        self.tree_events.observe(lambda _value: self._apply_workspace_change())
        self.facts_events.observe(self._apply_facts_change)
        self.status_events.observe(self._apply_status)
        self.shown.observe(self._shown_changed)
        self.open_files.observe_remove(self._tab_removed)
        self.file_menu.on_choice(self._menu_chosen)
        self.files.observe_selection(self._selected)
        self.quick_query.observe(lambda _text: self._refresh_quick_open())
        self.quick_results.observe_selected(self._quick_selected)
        self._refresh_status()
        if initial is not None:
            self._open(str(initial))

    @property
    def current_path(self) -> str | None:
        return self._path

    @property
    def current_text(self) -> str:
        document = self._documents.get(self._path) if self._path is not None else None
        return document.text if document is not None else ""

    @property
    def current_language(self) -> str:
        document = self._documents.get(self._path) if self._path is not None else None
        return document.language if document is not None else ""

    @property
    def modified(self) -> bool:
        return self._path is not None and self._path in self._modified

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.hstack(lambda: vb.widget(self.file_menu)),
                vb.popup(self.quick_open, self._build_quick_open),
                vb.dock(self.layout, self.core.panels.entries()),
                vb.status_bar(lambda: (vb.widget(self.status), vb.widget(self.server))),
            )
        )

    def save_current(self) -> None:
        self._save()

    def _menu_chosen(self, label: str) -> None:
        if label == "Save":
            self._save()
        elif label == "Go to File\u2026":
            self._show_quick_open()

    def _build_quick_open(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.quick_query),
                vb.list(self.quick_results, selectable=True),
            )
        )

    def _show_quick_open(self) -> None:
        self.quick_query.value = ""
        self._refresh_quick_open()
        self.quick_open.open = True

    def _refresh_quick_open(self) -> None:
        self._quick_paths = rank(
            self.core.workspace.files(), self.quick_query.value, self._recent
        )
        self.quick_results.replace_all(self._quick_paths)

    def _quick_selected(self, index) -> None:
        if index is None or index >= len(self._quick_paths):
            return
        self.quick_open.open = False
        self._open(self._quick_paths[index])

    def accept_quick_open(self) -> None:
        """Opens the selected result, or the best one; what Enter in the field should call."""
        selected = self.quick_results.selected
        self._quick_selected(0 if selected is None else selected)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        try:
            self._save_layout()
        except Exception:
            _LOGGER.exception("cannot save the layout")
        finally:
            self.core.close()

    def _build_files(self, vb):
        vb.tree(self.files, detail=False)

    def _build_editor(self, vb):
        def page(inner, name):
            document = self._documents.get(name)
            if document is not None:
                inner.code_editor(document)

        vb.document_tabs(self.open_files, self.shown, page)

    def _build_problems(self, vb):
        vb.text_view(self.problems)

    def _initial_layout(self):
        persist_dir = self.core.persist_dir
        if persist_dir is not None:
            path = persist_dir / "layout.json"
            if path.is_file():
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    payload = None
                panels = {name for name, _title, _build in self.core.panels.entries()}
                if (
                    isinstance(payload, dict)
                    and payload.get("version") == _LAYOUT_VERSION
                    and _valid_layout(payload.get("layout"), panels)
                ):
                    return payload["layout"]
        return self.core.panels.default_layout()

    def _save_layout(self) -> None:
        persist_dir = self.core.persist_dir
        if persist_dir is None:
            return
        path = persist_dir / "layout.json"
        descriptor, temporary = tempfile.mkstemp(
            dir=persist_dir, prefix="layout-", suffix=".json"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(
                    {"version": _LAYOUT_VERSION, "layout": self.layout.value}, file
                )
            os.replace(temporary, path)
        except Exception:
            pathlib.Path(temporary).unlink(missing_ok=True)
            raise

    def _open(self, path: str) -> None:
        was_open = self.core.documents.get(path) is not None
        try:
            document = self.core.documents.open(path)
        except FileNotFoundError:
            self.status.value = f"{path} is gone"
            return
        key = document.path
        source = self._documents.get(key)
        if source is None:
            source = self._new_document(key, document.text)
        elif (
            not was_open and key not in self._modified and source.text != document.text
        ):
            self._reload(key, document.text)
        names = self.open_files.to_list()
        if key in names:
            index = names.index(key)
        else:
            index = len(names)
            self.open_files.push(key)
        self._open_paths.add(key)
        self._recent = [key] + [path for path in self._recent if path != key]
        self.shown.value = index
        self._path = key
        self._refresh_status()
        self._refresh_problems()

    def _new_document(self, path: str, text: str):
        source = self.new_document(text)
        source.set_language(highlight_of(self.core, path))
        source.observe(lambda *_, name=path: self._edited(name))
        self._documents[path] = source
        return source

    def _reload(self, path: str, text: str) -> None:
        self._reloading = path
        try:
            self._documents[path].set_text(text)
        finally:
            self._reloading = None

    def _selected(self, nodes) -> None:
        if not nodes:
            return
        path = self.tree_source.path_of(nodes[-1])
        if path is not None and self.tree_source.is_file(nodes[-1]):
            self._open(path)

    def _shown_changed(self, _index) -> None:
        self._sync_shown()

    def _sync_shown(self) -> None:
        names = self.open_files.to_list()
        if not names:
            self._path = None
        else:
            self._path = names[min(self.shown.value, len(names) - 1)]
        self._refresh_status()
        self._refresh_problems()

    def _tab_removed(self, _index: int) -> None:
        names = set(self.open_files.to_list())
        gone = self._open_paths - names
        self._open_paths = names
        kept = gone & self._modified
        for path in gone - kept:
            self.core.documents.close(path)
        self._sync_shown()
        for path in kept:
            self.status.value = f"{path} has unsaved edits; buffer kept"

    def _edited(self, path: str) -> None:
        if path == self._reloading:
            return
        document = self._documents[path]
        self.core.documents.change(path, document.text)
        self._modified.add(path)
        if path == self._path:
            self._refresh_status()

    def _save(self) -> None:
        if self._path is None:
            return
        document = self._documents[self._path]
        (self.core.workspace.root / self._path).write_text(
            document.text, encoding="utf-8"
        )
        self._modified.discard(self._path)
        self._refresh_status()

    def _workspace_changed(self, paths) -> None:
        self.tree_events.send(1)

    def _apply_workspace_change(self) -> None:
        self.tree_source.set_files(self.core.workspace.files())
        self.files.refresh()

    def _facts_changed(self, path: str) -> None:
        self.facts_events.send(path)

    def _apply_facts_change(self, path: str) -> None:
        if self._path is None or path == self._path:
            self._refresh_problems()

    def _server_status(self, message: str) -> None:
        self.status_events.send(message)

    def _apply_status(self, message: str) -> None:
        self.server.value = message

    def _refresh_status(self) -> None:
        if self._path is None:
            self.status.value = "No file open"
        else:
            self.status.value = status_line(self._path, not self.modified)

    def _refresh_problems(self) -> None:
        rows = []
        if self._path is not None:
            for fact in self.core.facts.of(self._path, "diagnostic"):
                rows.append(
                    {
                        "line": fact.location.range.start.line,
                        "col": fact.location.range.start.character,
                        "severity": (fact.data or {}).get("severity", ""),
                        "message": fact.message,
                    }
                )
        self.problems.set_text(problems_text(rows))


def build_window(core: Core, initial=None) -> prism.Model:
    source = FileTree(core.workspace.root, core.workspace.files())

    class Window(_Window):
        layout = prism.dock_layout(prism.dock_split())
        open_files = prism.list_field([])
        shown = prism.tabs()
        files = prism.tree_field(source)
        file_menu = prism.menu(
            "&File",
            [
                {"text": "&Save", "shortcut": "Ctrl+S"},
                {"text": "Go to File\u2026", "shortcut": "Ctrl+P"},
            ],
        )
        quick_open = prism.popup(modal=True)
        quick_query = prism.text_field("", placeholder="Go to file")
        quick_results = prism.list_field([])
        status = prism.label("")
        server = prism.label("")
        problems = prism.document("")
        tree_events = prism.channel(0)
        facts_events = prism.channel("")
        status_events = prism.channel("")

    return Window(core, source, initial)
