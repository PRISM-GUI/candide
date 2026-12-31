"""The file tree's right-click menu: new files and folders, rename, delete, copy a path."""

from __future__ import annotations

import functools
import pathlib
import shutil

from candide.core.project_changes import is_ours
from candide.ui.clipboard import copy_text
from candide.ui.files import ATTACH, menu_items


_TOP = "(the project's folder)"


class FilesSide:
    """Held by the window, `w`: its files_menu, file_name_* and delete_* fields."""

    def __init__(self, window):
        self.w = window
        self._name_kind: str | None = None
        self._name_folder: tuple[str, ...] = ()
        self._name_current = ""
        self._delete_path: str | None = None
        self._made: str | None = None  # to show in the tree once it is listed
        window.files_menu.on_open(self.menu_items)
        window.files_menu.on_choice(self.menu_choice)
        window.file_name.on_submit(self.name_submitted)
        window.delete_yes.observe(lambda _clicks: self._delete_confirmed())
        window.delete_no.observe(lambda _clicks: setattr(window.delete_confirm, "open", False))

    def build_name(self, vb):
        vb.vstack(lambda: (vb.widget(self.w.file_name_title), vb.widget(self.w.file_name)))

    def build_delete(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.w.delete_text),
                vb.hstack(lambda: (vb.spacer(), vb.widget(self.w.delete_no), vb.widget(self.w.delete_yes))),
            )
        )

    def menu_items(self) -> list[str] | None:
        node = self.w.files.selected
        if node is None:
            return None
        path = self.w.tree_source.path_of(node)
        if path is None:
            return ["New file", "New folder", "Show in module map"]
        return menu_items(
            self.w.tree_source.is_file(node), self.w.tree_source.letter_of(node)
        )

    def _folder_of(self, node: int) -> tuple[str, ...]:
        parts = self.w.tree_source.path_of(node).split("/")
        return tuple(parts) if not self.w.tree_source.is_file(node) else tuple(parts[:-1])

    def menu_choice(self, label: str) -> None:
        node = self.w.files.selected
        if node is None:
            return
        path = self.w.tree_source.path_of(node)
        if path is None:
            if label in ("New file", "New folder"):
                self._ask_name(label, ())
            elif label == "Show in module map":
                self.w._show_module_map()
            return
        if label in ("New file", "New folder", "Rename"):
            *above, name = path.split("/")
            if label == "Rename":
                self._ask_name(label, tuple(above), name)
            else:
                self._ask_name(label, self._folder_of(node))
            return
        if label == "Move to\u2026":
            self._ask_folder(path)
        elif label == "Delete":
            self._delete_path = path
            self.w.delete_text.value = f"Delete {path}? {self._after_deleting()}"
            self.w.delete_confirm.open = True
        elif label == "Copy path":
            copy_text(str(self.w.core.workspace.root / path))
        elif label == "Copy relative path":
            copy_text(path)
        elif label == ATTACH:
            self.w._reveal_panel("agents")
            self.w._agents.attach([self.w.core.workspace.root / path])
        elif label == "Find in this folder\u2026":
            self.w._search.show(where=f"./{path}")
        elif label == "Show in module map":
            self.w._show_module_map(path)
        elif label == "Compare with\u2026":
            self.w._comparison.ask(path)
        elif label == "History of this file":
            self.w._show_history(path)
        elif label == "Open diff":
            self.w._git._open_diff(("file", path, False))
        elif label == "Stage":
            self.w._git._act_named("stage", path)

    def _ask_folder(self, path: str) -> None:
        """The quick-open popup, picking among the project's folders."""
        *above, name = path.split("/")
        own = "/".join(above)
        inside = {folder for folder in self.w.tree_source.folders() if folder == path or folder.startswith(f"{path}/")}
        folders = sorted({"", *self.w.tree_source.folders()} - inside - {own})
        self.w._choose([folder or _TOP for folder in folders], lambda label: self._move(path, "" if label == _TOP else label, name), f"Move {name} to which folder?")

    def _move(self, path: str, folder: str, name: str) -> None:
        new = f"{folder}/{name}" if folder else name
        if (self.w.core.workspace.root / new).exists():
            self.w.status.value = f"{new} already exists"
            return
        self.w._moves.rename(path, new)

    def _ask_name(self, kind: str, folder: tuple[str, ...], current: str = "") -> None:
        self._name_kind = kind
        self._name_folder = folder
        self._name_current = current
        self.w.file_name_title.value = f"{kind} in {'/'.join(folder)}" if folder and not current else kind
        self.w.file_name.value = current
        self.w.file_name_popup.open = True
        self.w.file_name.focus()

    def new_file(self) -> None:
        """In the folder of the file shown."""
        path = self.w.current_path
        shown = path is not None and path not in self.w._library
        self._ask_name("New file", tuple(path.split("/")[:-1]) if shown else ())

    def name_submitted(self, text: str) -> None:
        name = text.strip()
        self.w.file_name_popup.open = False
        if not name or name in (".", ".."):
            return
        root = self.w.core.workspace.root
        target = root.joinpath(*self._name_folder, name)
        if "/" in name and not (self._name_kind == "New file" and self._folders_made(target, name)):
            return
        if self._name_kind == "Rename" and name == self._name_current:
            return
        source = root.joinpath(*self._name_folder, self._name_current)
        renamed = self._name_kind == "Rename"
        if target.exists() and not (renamed and target.samefile(source)):  # macOS: a.py and A.py are one file
            self.w.status.value = f"{name} already exists"
            return
        if renamed:
            self.w._moves.rename(source.relative_to(root).as_posix(), target.relative_to(root).as_posix())
        else:
            self._make(target, target.relative_to(root).as_posix(), name)

    def _folders_made(self, target: pathlib.Path, name: str) -> bool:
        """`new/folder/a.py` makes the folders on its way."""
        path = "/".join((*self._name_folder, name))
        if not is_ours(self.w.core.workspace.root, path):
            self.w.status.value = f"{path} is not a place in the project"
            return False
        return self._on_disk(lambda: target.parent.mkdir(parents=True, exist_ok=True), "", f"Could not create {path}")

    def _make(self, target: pathlib.Path, path: str, name: str) -> None:
        is_file = self._name_kind == "New file"
        make = target.touch if is_file else target.mkdir
        if self._on_disk(make, f"Created {name}", f"Could not create {name}"):
            self._made = path
            if is_file:
                self.w._open(path)

    def listed(self) -> None:
        """The tree was read again: what was just made is shown in it."""
        node = self.w.tree_source.id_of(self._made) if self._made is not None else None
        if node is not None:
            self._made = None
            self.w.files.reveal(node)

    def _after_deleting(self) -> str:
        return "Its text files can come back: File, Deleted Files." if self.w._kept.there else "This cannot be undone."

    def _delete_confirmed(self) -> None:
        self.w.delete_confirm.open = False
        if self._delete_path is None:
            return
        path = self._delete_path
        self._delete_path = None
        target = self.w.core.workspace.root / path
        remove = functools.partial(shutil.rmtree, target) if target.is_dir() else target.unlink
        self._on_disk(remove, f"Deleted {path}", f"Could not delete {path}")

    def _on_disk(self, change, done: str, failed: str) -> bool:
        """Runs a file or folder change, says in the status bar how it went; whether it did."""
        try:
            change()
        except OSError as error:
            self.w.status.value = f"{failed}: {error.strerror or error}"
            return False
        self.w.status.value = done
        return True
