import pathlib
from dataclasses import dataclass

from candide.ui.file_icons import FOLDER, icon_for
from candide.ui.git_view import letter_tone


ATTACH = "Attach to Agent Prompt"


@dataclass(frozen=True)
class DraggedFiles:
    """What a row of the file tree carries when dragged: the prompt of an agent takes it."""

    paths: tuple[pathlib.Path, ...]


def menu_items(is_file: bool, letter: str | None = None) -> list[str]:
    """The right-click items of a tree node; a file git shows changed also gets diff and stage."""
    items = [
        "New file",
        "New folder",
        "Rename",
        "Move to\u2026",
        "Delete",
        "-",
        "Copy path",
        "Copy relative path",
    ]
    if not is_file:
        items += ["Find in this folder\u2026", "Show in module map"]
    else:
        items += ["Compare with\u2026", "History of this file", ATTACH]
    if is_file and letter is not None:
        items += ["-", "Open diff", "Stage"]
    return items


def _with_folders(by_file: dict[tuple, tuple[int, int]]) -> dict[tuple, tuple[int, int]]:
    """Adds, for each folder up to the root, the sums of the files in it."""
    totals = dict(by_file)
    for file, (ran, missed) in by_file.items():
        for length in range(len(file)):
            before = totals.get(file[:length], (0, 0))
            totals[file[:length]] = (before[0] + ran, before[1] + missed)
    return totals


class FileTree:
    """The workspace files as a PRISM TreeSource.

    Folders come first, then files, each sorted by name. Folders expand
    lazily; ``set_files`` rebuilds the tree after the watcher reports changes.
    """

    def __init__(self, root: pathlib.Path, files=(), folders=()):
        self.root = pathlib.Path(root).resolve()
        self._ids = {(): 0}
        self._paths = {0: ()}
        self._next_id = 1
        self._files = set()
        self._folders: set[tuple] = set()
        self._children: dict[tuple, list[tuple]] = {}
        self._sorted: set[tuple] = set()  # the folders whose children are in order
        self._letters: dict[tuple, str] = {}
        self._changed_folders: set[tuple] = set()
        self._ran: dict[tuple, tuple[int, int]] = {}  # by file: the lines the tests ran and missed
        self._totals: dict[tuple, tuple[int, int]] | None = None  # _ran and its folders; None: to count
        self.set_files(files, folders)

    def set_letters(self, letters: dict[str, str]) -> None:
        """Git's status letter per changed file path ("M", "?"...); folders holding one get a dot."""
        self._letters = {
            pathlib.PurePosixPath(path).parts: letter
            for path, letter in letters.items()
        }
        self._changed_folders = {
            parts[:length] for parts in self._letters for length in range(1, len(parts))
        }

    def set_coverage(self, path: str, counts: tuple[int, int] | None) -> bool:
        """The lines of `path` the tests ran and missed (None: not known). Whether that is news."""
        parts = pathlib.PurePosixPath(path).parts
        if self._ran.get(parts) == counts:
            return False
        if counts is None:
            del self._ran[parts]
        else:
            self._ran[parts] = counts
        self._totals = None
        return True

    def _percent(self, parts: tuple) -> str:
        if self._totals is None:
            self._totals = _with_folders({file: n for file, n in self._ran.items() if file in self._files})
        ran, missed = self._totals.get(parts, (0, 0))
        return f"{100 * ran // (ran + missed)} %" if ran + missed else ""

    def set_files(self, files, folders=()) -> None:
        """`folders`: those with no file in them need naming, the others may be."""
        self._totals = None
        self._files = {tuple(str(path).split("/")) for path in files}
        self._folders = {tuple(path.split("/")) for path in folders}
        for parts in [*self._folders, *self._files]:
            while (parts := parts[:-1]) and parts not in self._folders:
                self._folders.add(parts)
        self._children, self._sorted = {}, set()
        for parts in self._folders | self._files:
            self._children.setdefault(parts[:-1], []).append(parts)

    def _below(self, parts: tuple) -> list[tuple]:
        """Sorted when asked: one folder of a large project is looked at, not all, at each file that comes or goes."""
        group = self._children.get(parts, [])
        if parts not in self._sorted:
            self._sorted.add(parts)
            group.sort(key=lambda each: (each not in self._folders, each[-1].lower(), each[-1]))
        return group

    def folders(self) -> list[str]:
        """Every folder but the project's own."""
        return ["/".join(parts) for parts in self._folders]

    def root_count(self) -> int:
        return 1

    def root_at(self, index: int) -> int:
        return 0

    def child_count(self, node: int) -> int:
        return len(self._children.get(self._paths[node], ()))

    def child_at(self, node: int, index: int) -> int:
        return self._id(self._below(self._paths[node])[index])

    def label(self, node: int) -> str:
        parts = self._paths[node]
        if not parts:
            return self.root.name or str(self.root)
        return parts[-1]

    def note(self, node: int) -> str:
        """Git's letter, or a dot on a folder holding a changed file; then the lines the tests ran."""
        parts = self._paths[node]
        changed = self._letters.get(parts, "\u2022" if parts in self._changed_folders else "")
        return "  ".join(filter(None, [changed, self._percent(parts)]))

    def tone(self, node: int) -> str | None:
        parts = self._paths[node]
        if parts in self._changed_folders:
            return "modified"
        return letter_tone(self._letters.get(parts, ""))

    def has_children(self, node: int) -> bool:
        return bool(self._children.get(self._paths[node]))

    def parent(self, node: int) -> int | None:
        """The folder holding it, so that PRISM finds a file in a project of any size."""
        parts = self._paths[node]
        shown = parts in self._files or parts in self._folders
        return self._id(parts[:-1]) if parts and shown else None

    def icon(self, node: int) -> str:
        return icon_for(self._paths[node][-1]) if self.is_file(node) else FOLDER

    def path_of(self, node: int) -> str | None:
        parts = self._paths[node]
        return "/".join(parts) if parts else None

    def drag(self, node: int) -> DraggedFiles | None:
        """A file dragged out of the tree; a folder, none."""
        if not self.is_file(node):
            return None
        return DraggedFiles((self.root.joinpath(*self._paths[node]),))

    def is_file(self, node: int) -> bool:
        return self._paths[node] in self._files

    def letter_of(self, node: int) -> str | None:
        """The git letter of a changed file, or None for a folder, the root or an unchanged file."""
        return self._letters.get(self._paths[node])

    def id_of(self, path: str) -> int | None:
        parts = pathlib.PurePosixPath(str(path)).parts
        return self._id(parts) if parts in self._files or parts in self._folders else self._ids.get(parts)

    def _id(self, parts: tuple) -> int:
        if parts not in self._ids:
            self._ids[parts] = self._next_id
            self._paths[self._next_id] = parts
            self._next_id += 1
        return self._ids[parts]
