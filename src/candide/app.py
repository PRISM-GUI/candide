"""The Candide window: files on the left, editors in the middle, problems below."""

import json
import pathlib

import prism

from candide.core.core import Core
from candide.ui.files import FileTree
from candide.ui.problems import problems_text

_EDITORS = (
    ("python", "Python"),
    ("cpp", "C++"),
    ("toml", "TOML"),
    ("", "Plain"),
)
# simplify: one editor per highlight language; PRISM fixes the language at view
# build time, so switching needs doc.set_language (not exposed yet).
_INDEX = {language: index for index, (language, _title) in enumerate(_EDITORS)}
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
    if language is not None and language.highlight in _INDEX:
        return language.highlight
    return _EXTENSIONS.get(pathlib.Path(path).suffix.lower(), "")


class _Window(prism.Model):
    def __init__(self, core: Core, tree_source: FileTree, initial=None):
        super().__init__()
        self.core = core
        self.tree_source = tree_source
        self._path: str | None = None
        self._language = ""
        self._modified = False
        self._loading = False
        self._closed = False
        self._sources = {
            "python": self.python,
            "cpp": self.cpp,
            "toml": self.toml,
            "": self.plain,
        }
        self._unsubscribers = []
        core.panels.add("files", "Files", self._build_files, area="left")
        core.panels.add("editor", "Editor", self._build_editor, area="center")
        core.panels.add("problems", "Problems", self._build_problems, area="bottom")
        self.layout.value = self._initial_layout()
        self._unsubscribers.append(core.workspace.observe(self._workspace_changed))
        self._unsubscribers.append(core.facts.observe(self._facts_changed))
        self._unsubscribers.append(core.observe_status(self._server_status))
        self.save.observe(lambda _value: self._save())
        self.files.observe_selection(self._selected)
        for source in self._sources.values():
            source.observe(self._edited)
        self._refresh_status()
        if initial is not None:
            self._open(str(initial))

    @property
    def source(self):
        return self._sources[self._language]

    @property
    def current_path(self) -> str | None:
        return self._path

    @property
    def current_text(self) -> str:
        return self.source.text if self._path is not None else ""

    @property
    def current_language(self) -> str:
        return self._language

    @property
    def modified(self) -> bool:
        return self._modified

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
        self._save_layout()
        self.core.close()

    def _build_files(self, vb):
        vb.tree(self.files)

    def _build_editor(self, vb):
        pages = [
            (
                title,
                lambda page, doc=self._sources[language], code=language: (
                    page.code_editor(doc, code)
                ),
            )
            for language, title in _EDITORS
        ]
        vb.vstack(lambda: (vb.widget(self.save), vb.tabs(self.pages, pages)))

    def _build_problems(self, vb):
        vb.text_view(self.problems)

    def _initial_layout(self):
        path = self.core.workspace.root / ".candide" / "layout.json"
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return self.core.panels.default_layout()

    def _save_layout(self) -> None:
        path = self.core.workspace.root / ".candide" / "layout.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.layout.value), encoding="utf-8")

    def _open(self, path: str) -> None:
        document = self.core.documents.open(path)
        self._path = document.path
        self._language = highlight_of(self.core, document.path)
        self.pages.value = _INDEX[self._language]
        self._loading = True
        try:
            self.source.set_text(document.text)
        finally:
            self._loading = False
        self._modified = False
        self._refresh_status()
        self._refresh_problems()

    def _selected(self, nodes) -> None:
        if not nodes:
            return
        path = self.tree_source.path_of(nodes[-1])
        if path is not None and self.tree_source.is_file(nodes[-1]):
            self._open(path)

    def _edited(self) -> None:
        if self._loading or self._path is None:
            return
        self.core.documents.change(self._path, self.source.text)
        self._modified = True
        self._refresh_status()

    def _save(self) -> None:
        if self._path is None:
            return
        (self.core.workspace.root / self._path).write_text(
            self.source.text, encoding="utf-8"
        )
        self._modified = False
        self._refresh_status()

    def _workspace_changed(self, paths) -> None:
        self.tree_source.set_files(self.core.workspace.files())
        self.files.refresh()

    def _facts_changed(self, path: str) -> None:
        if path == self._path:
            self._refresh_problems()

    def _server_status(self, message: str) -> None:
        self.server.value = message

    def _refresh_status(self) -> None:
        if self._path is None:
            self.status.value = "No file open"
        else:
            self.status.value = status_line(self._path, not self._modified)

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
        self.problems.value = problems_text(rows)


def build_window(core: Core, initial=None) -> prism.Model:
    source = FileTree(core.workspace.root, core.workspace.files())

    class Window(_Window):
        layout = prism.dock_layout(prism.dock_split())
        pages = prism.tabs()
        files = prism.tree_field(source)
        save = prism.button("Save", shortcut="Ctrl+S")
        status = prism.label("")
        server = prism.label("")
        problems = prism.label("")
        python = prism.document("")
        cpp = prism.document("")
        toml = prism.document("")
        plain = prism.document("")

    return Window(core, source, initial)
