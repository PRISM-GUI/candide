"""The editor window: one file in a code editor, saved with Ctrl+S."""

import pathlib

import prism


def load(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def language_of(path: pathlib.Path) -> str:
    # PRISM's highlighter takes file extensions as language names ("py", "hpp", "toml").
    return path.suffix.lstrip(".")


def status_line(path: pathlib.Path, saved: bool) -> str:
    return f"{path}" + ("" if saved else " (modified)")


class Editor(prism.Model):
    source = prism.document("")
    save = prism.button("Save", shortcut="Ctrl+S")
    status = prism.label("")

    def __init__(self, path: pathlib.Path):
        super().__init__()
        self.path = path
        self.source.set_text(load(path))
        self.status.value = status_line(path, saved=True)
        self.source.observe(lambda: self._mark(saved=False))
        self.save.observe(lambda _: self.write())

    def write(self):
        self.path.write_text(self.source.text, encoding="utf-8")
        self._mark(saved=True)

    def _mark(self, saved: bool):
        self.status.value = status_line(self.path, saved)

    def view(self, vb):
        vb.widget(self.save)
        vb.code_editor(self.source, language_of(self.path))
        vb.widget(self.status)
