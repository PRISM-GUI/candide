import logging
import os
import pathlib
import queue
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import NamedTuple, Protocol

from candide.core.python_choice import chosen, python_in
from candide.core.python_folder import python_folder

_LOGGER = logging.getLogger(__name__)
_SKIPPED = {".git", "__pycache__", ".venv", ".candide", "node_modules", ".pio"}
_VENV_PYTHONS = ("bin/python", "Scripts/python.exe")
_PACKAGE_FOLDERS = {"site-packages", "dist-packages", "node_modules"}


def is_library(root: pathlib.Path, path: str) -> bool:
    """Whether `path` (relative to `root`, or absolute) is somebody else's code: outside the
    root, in a virtualenv folder (found by its pyvenv.cfg) or among installed packages."""
    if is_network_path(path) and not pathlib.PurePath(path).is_relative_to(root):
        return True  # by its text: asked for a file, that computer would be told who the user is
    try:
        relative = (root / path).resolve().relative_to(root)
    except ValueError:
        return True
    if _PACKAGE_FOLDERS & set(relative.parts):
        return True
    folders = (root.joinpath(*relative.parts[:depth]) for depth in range(1, len(relative.parts)))
    return any((folder / "pyvenv.cfg").is_file() for folder in folders)


_VENDORED = {
    "subprojects", "third_party", "third-party", "thirdparty", "3rdparty", "vendor", "vendored", "extern", "externals",
    *_PACKAGE_FOLDERS,
}


def vendored_folders(root: pathlib.Path) -> list[str]:
    """Those at the top of the project that hold somebody else's code."""
    return sorted(folder.name for folder in root.iterdir() if folder.name.lower() in _VENDORED and folder.is_dir())


def is_vendored(path: str) -> bool:
    """Whether `path`, relative to the project, is somebody else's code kept in it, by the usual names of such folders."""
    return not _VENDORED.isdisjoint(path.lower().split("/")[:-1])


def template_folder(path: str) -> str:
    """The folder of a project's template that `path` is in, named by what it is filled with, as "{{cookiecutter.name}}"; "" for none."""
    parts = path.split("/")
    at = next((index for index, part in enumerate(parts[:-1]) if "{{" in part or "{%" in part), None)
    return "" if at is None else "/".join(parts[:at + 1])


def vendored_part(path: str) -> str:
    """The name of what is_vendored() tells, as its folder has it: "fmt" for subprojects/fmt/src/a.cc; else ""."""
    parts = path.split("/")
    at = next((index for index, part in enumerate(parts[:-1]) if part.lower() in _VENDORED), len(parts))
    return parts[at + 1] if at + 2 < len(parts) else ""


def worktree_owner(root: pathlib.Path) -> pathlib.Path | None:
    """The project an agent's worktree was made from; None when `root` is not in one."""
    for folder in root.parents:
        if folder.name == "worktrees" and folder.parent.name == ".candide":
            return folder.parent.parent
    return None


def project_python(root: pathlib.Path) -> pathlib.Path:
    """The Python of the environment the user picked for `root`, else of the virtualenv directly in it (any
    name, found by its pyvenv.cfg; `.venv` first) or in its Python project's folder, else of the project `root` is a worktree of, else the one Candide runs on."""
    return environment_python(root) or pathlib.Path(sys.executable)


def environment_python(root: pathlib.Path) -> pathlib.Path | None:
    """The same, None when the project has no environment."""
    picked = chosen(root)
    owner = worktree_owner(root)
    found = (python_in(picked) if picked else None) or _venv_python(root) or _venv_python(python_folder(root))
    return found or (environment_python(owner) if owner else None)


def _venv_python(root: pathlib.Path) -> pathlib.Path | None:
    folders = sorted(
        (folder for folder in root.iterdir() if (folder / "pyvenv.cfg").is_file()),
        key=lambda folder: (folder.name != ".venv", folder.name),
    )
    pythons = (folder / relative for folder in folders for relative in _VENV_PYTHONS)
    return next((python for python in pythons if python.is_file()), None)


@dataclass(frozen=True)
class BuildFolder:
    path: pathlib.Path
    name: str
    compile_commands: pathlib.Path | None
    python_paths: list[pathlib.Path]


@dataclass(frozen=True)
class CompileCommands:
    """How the C++ files are compiled, by a build system that has no folders to choose from: an Arduino sketch's."""

    folder: pathlib.Path  # of its compile_commands.json
    compilers: tuple[str, ...]  # clangd may ask these where their headers are


class BuildSystem(Protocol):
    name: str

    def folders(self) -> list[BuildFolder]: ...


def names_a_project_file(path: str) -> bool:
    """Whether a stored path stays inside the project by its text alone. The disk is not touched:
    on Windows, looking at `\\\\server\\share` already sends the user's credentials there."""
    windows = pathlib.PureWindowsPath(path)
    return bool(path) and not windows.anchor and ".." not in windows.parts and "\0" not in path


def is_network_path(path: str) -> bool:
    """Whether `path` names another computer or a device of Windows, by its text alone: see names_a_project_file.
    To ask before the disk is, of any path a program, a page or the clipboard gives."""
    return path.replace("\\", "/").startswith(("//", "/??/"))


# In a folder nobody looks into: a Meson build folder, a CMake one, an Arduino one, a virtualenv, whatever their names, and
# a cache as pytest, ruff and cargo mark theirs.
_MARKS = ("meson-info", "CMakeCache.txt", "build.options.json", "pyvenv.cfg", "CACHEDIR.TAG")
# What Vivado and Quartus write beside their project's file: "{}" is its name.
_BESIDE = {
    ".xpr": ("{}.runs", "{}.cache", "{}.hw", "{}.sim", "{}.ip_user_files", "{}.gen"),
    ".qpf": ("db", "incremental_db", "output_files"),
}
_CMAKE_SOURCES = "CMakeLists.txt"  # beside its cache: sources built in place, which stay in the project


def _nobody_looks_into(folder: str) -> bool:
    """Asked by the watcher for each folder, and again when something comes in one: it may become a build folder."""
    above, name = os.path.split(folder)
    return name in _SKIPPED or _is_skipped(lambda mark: os.path.exists(os.path.join(folder, mark))) or name in _written_beside(_names_in(above, name))


def _names_in(folder: str, wanted: str) -> list[str]:
    """Nothing when no maker's program writes a folder called `wanted`."""
    if not any(wanted == each or each.startswith("{}") and wanted.endswith(each[2:]) for folders in _BESIDE.values() for each in folders):
        return []
    try:
        return os.listdir(folder)
    except OSError:
        return []


def _written_beside(names: Iterable[str]) -> set[str]:
    """The folders that the makers' programs write, among those beside files with these `names`."""
    projects = (os.path.splitext(name) for name in names if name.endswith(tuple(_BESIDE)))
    return {folder.format(name) for name, end in projects for folder in _BESIDE[end]}


def _is_skipped(has: Callable[[str], bool]) -> bool:
    """Whether a folder that `has` these names is one nobody looks into."""
    return any(has(mark) for mark in _MARKS if mark != "CMakeCache.txt" or not has(_CMAKE_SOURCES))


Change = tuple[str, str]  # an absolute path, and "created", "modified", "removed" or "rescan" (its changes were lost)
_QUIET_SECONDS = 0.05
_MOST_SECONDS = 1.6  # changes that never stop are told at least this often


class _Listing(NamedTuple):
    files: list[str]
    folders: list[str]  # those with no file too, not the project's own


def _walk(root: pathlib.Path) -> _Listing:
    """os.walk asks the disk about each folder once more: with thousands, that is most of the time a project takes to open."""
    files, kept, left = [], [], [""]
    while left:
        above = left.pop()
        try:
            names, folders, links = _inside(f"{root}/{above}")
        except OSError:
            continue
        if above and _is_skipped({*names, *folders, *links}.__contains__):
            continue
        if above:
            kept.append(above.removesuffix("/"))
        files.extend(above + name for name in names)
        passed = _SKIPPED | _written_beside(names)
        left.extend(f"{above}{name}/" for name in folders if name not in passed)
    return _Listing(sorted(files), sorted(kept))


def _inside(folder: str) -> tuple[list[str], list[str], list[str]]:
    """The files of a folder, the folders in it, and the links to folders, which nobody follows."""
    names, folders, links = [], [], []
    with os.scandir(folder) as entries:
        for entry in entries:
            (names if not _is_folder(entry) else links if entry.is_symlink() else folders).append(entry.name)
    return names, folders, links


def _is_folder(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir()
    except OSError:  # a link that goes round
        return False


class Workspace:
    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root).resolve()
        self.build_systems: list[BuildSystem] = []
        self.active_build: BuildFolder | None = None
        self._observers: list[Callable[[set[str]], None]] = []
        self._build_observers: list[Callable[[BuildFolder | None], None]] = []
        self._model_observers: list[Callable[[], None]] = []
        self._repository_observers: list[Callable[[], None]] = []
        self._stop = threading.Event()
        self._told: queue.SimpleQueue[list[Change]] = queue.SimpleQueue()
        self._told_at = 0.0
        self._thread: threading.Thread | None = None
        self._listed: _Listing | None = None  # while watching: the last walk, until a change
        self._walking = threading.Lock()  # one walks, the others wait for what it finds

    def files(self) -> list[str]:
        return list(self._listing().files)

    def folders(self) -> list[str]:
        """Every folder below the project's own, whether it holds a file or not."""
        return list(self._listing().folders)

    def _listing(self) -> _Listing:
        if self._thread is None:
            return _walk(self.root)  # nothing would say it is stale
        listed = self._listed
        if listed is None:
            with self._walking:
                listed = self._listed = self._listed or _walk(self.root)
        return listed

    def watch(self) -> None:
        if self._thread is not None:
            return
        self._stop, self._told, self._told_at = threading.Event(), queue.SimpleQueue(), time.time()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._told.put([])  # to wake it
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
            self._listed = None

    def observe(self, callback: Callable[[set[str]], None]) -> Callable[[], None]:
        return self._observe(self._observers, callback)

    def set_active_build(self, folder: BuildFolder | None) -> None:
        self.active_build = folder
        for callback in list(self._build_observers):
            callback(folder)
        self.tell_model()

    def tell_model(self) -> None:
        """What the active build folder has changed (targets, tests, results), or it is another one."""
        for callback in list(self._model_observers):
            callback()

    def observe_model(self, callback: Callable[[], None]) -> Callable[[], None]:
        return self._observe(self._model_observers, callback)

    def observe_build(
        self, callback: Callable[[BuildFolder | None], None]
    ) -> Callable[[], None]:
        return self._observe(self._build_observers, callback)

    def observe_repository(self, callback: Callable[[], None]) -> Callable[[], None]:
        """A `.git` came or went in the folder or below, as `git init` makes one: no file of the project did."""
        return self._observe(self._repository_observers, callback)

    def _observe(self, listeners: list, callback: Callable[..., None]) -> Callable[[], None]:
        listeners.append(callback)

        def unsubscribe() -> None:
            if callback in listeners:
                listeners.remove(callback)

        return unsubscribe

    def _watch(self) -> None:
        import prism  # not at the top: a program that only lists files has no use for it

        try:
            watcher = prism.watch(self.root, self._told.put, skip=_nobody_looks_into)
        except OSError:
            _LOGGER.exception("%s is not watched", self.root)
            self._thread = None
            return
        try:
            self._tell([])  # what came or went between the first list and now
            while (changes := _gathered(self._told, self._stop)) is not None:
                self._tell(changes)
        finally:
            watcher.stop()

    def _tell(self, changes: list[Change]) -> None:
        if any(os.path.basename(path) == ".git" for path, _kind in changes):
            _call_each(self._repository_observers)
        named = {self._relative(path): kind for path, kind in changes if os.path.basename(path) not in _SKIPPED}
        with self._walking:
            before = self._listed
            if before is None and not named:
                return
            now = self._listed = _walk(self.root)  # here: those told, the window first, must not walk the project
        paths = {path for path, kind in named.items() if kind != "rescan"}
        if before is not None:  # a folder that goes is told alone, without what it held
            paths |= (set(before.files) ^ set(now.files)) | (set(before.folders) ^ set(now.folders))
        for folder in (path for path, kind in named.items() if kind == "rescan"):
            paths |= self._written_since([path for path in now.files if not folder or path.startswith(f"{folder}/")])
        self._told_at = time.time()
        if not paths:
            return
        _call_each(self._observers, paths)

    def _relative(self, path: str) -> str:
        return path[len(str(self.root)) :].strip(os.sep).replace(os.sep, "/")

    def _written_since(self, files: list[str]) -> set[str]:
        """Those written since the last changes were told: for a folder whose changes the system lost."""
        moment = self._told_at - 2 * _MOST_SECONDS
        return {path for path in files if written_at(self.root / path) >= moment}


def _call_each(observers: list[Callable[..., None]], *told) -> None:
    for callback in list(observers):
        try:
            callback(*told)
        except Exception:
            _LOGGER.exception("workspace observer failed")


def written_at(path: pathlib.Path) -> float:
    """When it was last written; 0.0 for one that is not there."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _gathered(told: queue.SimpleQueue, stop: threading.Event) -> list[Change] | None:
    """Waits for changes, then until no more come: a checkout tells of thousands. None once stopped."""
    changes = told.get()
    until = time.monotonic() + _MOST_SECONDS
    while not stop.is_set() and time.monotonic() < until:
        try:
            changes = changes + told.get(timeout=_QUIET_SECONDS)
        except queue.Empty:
            break
    return None if stop.is_set() else changes
