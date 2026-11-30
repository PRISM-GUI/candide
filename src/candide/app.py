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
        self._tab_paths: list[str] = []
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
        self.open_files.observe_insert(self._tab_inserted)
        self.open_files.observe_update(self._tab_updated)
        self.open_files.observe_remove(self._tab_removed)
        self.save.observe(lambda _value: self._save())
        self.files.observe_selection(self._selected)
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
        if document is not None:
            return document.language
        return highlight_of(self.core, self._path) if self._path is not None else ""

    @property
    def modified(self) -> bool:
        return self._path is not None and self._path in self._modified

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.status_bar(lambda: (vb.widget(self.status), vb.widget(self.server))),
                vb.dock(self.layout, self.core.panels.entries()),
            )
        )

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
        vb.tree(self.files)

    def _build_editor(self, vb):
        def page(inner, name):
            document = self._documents.get(name)
            if document is not None:
                inner.code_editor(document)

        vb.vstack(
            lambda: (
                vb.widget(self.save),
                vb.document_tabs(self.open_files, self.shown, page),
            )
        )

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
        try:
            document = self.core.documents.open(path)
        except FileNotFoundError:
            self.status.value = f"{path} is gone"
            return
        key = document.path
        if key not in self._documents:
            source = self.new_document(document.text)
            source.set_language(highlight_of(self.core, key))
            source.observe(lambda *_, name=key: self._edited(name))
            self._documents[key] = source
        names = self.open_files.to_list()
        if key in names:
            index = names.index(key)
        else:
            index = len(names)
            self.open_files.push(key)
        self.shown.value = index
        self._path = key
        self._refresh_status()
        self._refresh_problems()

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
            index = min(max(int(self.shown.value or 0), 0), len(names) - 1)
            self._path = names[index]
        self._refresh_status()
        self._refresh_problems()

    def _tab_inserted(self, index: int, name: str) -> None:
        self._tab_paths.insert(index, name)

    def _tab_updated(self, index: int, name: str) -> None:
        if index < len(self._tab_paths):
            self._tab_paths[index] = name
        else:
            self._tab_paths.append(name)

    def _tab_removed(self, index: int) -> None:
        path = self._tab_paths.pop(index) if index < len(self._tab_paths) else None
        if path is not None and path not in self._modified:
            self.core.documents.close(path)
        names = self.open_files.to_list()
        if not names:
            target = 0
        else:
            target = self.shown.value - (1 if index < self.shown.value else 0)
            target = min(max(target, 0), len(names) - 1)
        self.shown.value = target
        self._sync_shown()
        if path is not None and path in self._modified:
            self.status.value = f"{path} has unsaved edits; buffer kept"

    def _edited(self, path: str) -> None:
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
        save = prism.button("Save", shortcut="Ctrl+S")
        status = prism.label("")
        server = prism.label("")
        problems = prism.document("")
        tree_events = prism.channel(0)
        facts_events = prism.channel("")
        status_events = prism.channel("")

    return Window(core, source, initial)
