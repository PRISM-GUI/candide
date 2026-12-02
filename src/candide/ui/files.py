import pathlib

from candide.ui.file_icons import FOLDER, icon_for


class FileTree:
    """The workspace files as a PRISM TreeSource.

    Folders come first, then files, each sorted by name. Folders expand
    lazily; ``set_files`` rebuilds the tree after the watcher reports changes.
    """

    def __init__(self, root: pathlib.Path, files=()):
        self.root = pathlib.Path(root).resolve()
        self._ids = {(): 0}
        self._paths = {0: ()}
        self._next_id = 1
        self._files = set()
        self._children = {}
        self.set_files(files)

    def set_files(self, files) -> None:
        self._files = {pathlib.PurePosixPath(str(path)).parts for path in files}
        directories = set()
        for parts in self._files:
            for length in range(1, len(parts)):
                directories.add(parts[:length])
        nodes = directories | self._files
        children: dict[tuple, set[tuple]] = {}
        for parts in nodes:
            children.setdefault(parts[:-1], set()).add(parts)
        self._children = {
            parent: sorted(
                group, key=lambda parts: (parts not in directories, parts[-1].lower())
            )
            for parent, group in children.items()
        }
        for parts in nodes:
            self._id(parts)

    def root_count(self) -> int:
        return 1

    def root_at(self, index: int) -> int:
        return 0

    def child_count(self, node: int) -> int:
        return len(self._children.get(self._paths[node], ()))

    def child_at(self, node: int, index: int) -> int:
        parts = self._children[self._paths[node]][index]
        return self._id(parts)

    def label(self, node: int) -> str:
        parts = self._paths[node]
        if not parts:
            return self.root.name or str(self.root)
        return parts[-1]

    def has_children(self, node: int) -> bool:
        return bool(self._children.get(self._paths[node]))

    def icon(self, node: int) -> str:
        return icon_for(self._paths[node][-1]) if self.is_file(node) else FOLDER

    def path_of(self, node: int) -> str | None:
        parts = self._paths[node]
        return "/".join(parts) if parts else None

    def is_file(self, node: int) -> bool:
        return self._paths[node] in self._files

    def id_of(self, path: str) -> int | None:
        parts = pathlib.PurePosixPath(str(path)).parts
        node = self._ids.get(parts)
        return node

    def _id(self, parts: tuple) -> int:
        if parts not in self._ids:
            self._ids[parts] = self._next_id
            self._paths[self._next_id] = parts
            self._next_id += 1
        return self._ids[parts]
