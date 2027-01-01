"""The folders of a project that Meson or CMake can set up: its top; or, when nothing builds the top, those below that are a
project by themselves (`firmware/`, `simulator/`, `lessons/1/`)."""

from __future__ import annotations

import pathlib
import re
import sys
from collections.abc import Collection
from itertools import filterfalse

from candide.core.files import project_text
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, Workspace, is_network_path, is_vendored

# One of them at the top says how the project is built.
PROJECT_FILES = (
    "meson.build", "CMakeLists.txt", "Cargo.toml", "go.mod", "go.work", "package.json", "pyproject.toml", "setup.py", "sketch.yaml", "platformio.ini",
    "fpga.toml", "Makefile", "makefile", "GNUmakefile", "configure",
)
_DESIGN = "fpga.toml"
_MAKEFILES = ("Makefile", "makefile", "GNUmakefile")
_COMPILES = re.compile(r"\$[({](?:CC|CXX|LD|AR|MAKE|CROSS_COMPILE)[)}]|\.(?:o|c|cc|cpp|cxx|ino|mk)\b|\b(?:g?cc|clang|c?make)\b|\w\+\+|^-?include\b", re.MULTILINE)
_COMMENT = re.compile(r"#.*")
TOP = "."
_HARDWARE = (".v", ".sv", ".vhd", ".vhdl")  # a design; what is below simulates it
_IS_A_PROJECT = re.compile(r"^[ \t]*project[ \t]*\(", re.MULTILINE | re.IGNORECASE)
_OF_ESP_IDF = re.compile(r"\b(?:idf_component_register|register_component)[ \t]*\(")  # and as it was before 4.0
_DEEPEST, _DEEPEST_ALONE = 2, 4  # and when none is nearer: `code/samples/blinky`
_NOT_WORKED_ON = {"cmsis", "test", "tests", "testing", "testdata", "fixtures", "resources", "template", "templates"}  # that deep
_OF_ZEPHYR = "zephyr/"  # the folder of a module that is there for Zephyr alone
_TRIALS = ("tests/", "samples/", f"{_OF_ZEPHYR}tests/", f"{_OF_ZEPHYR}samples/")  # of a Zephyr module: programs of their own, built only when it has no other
_MOST = 40
_SYSTEMS = {"win32": {"windows", "win32", "uwp"}, "darwin": {"macos", "osx", "apple"}, "linux": {"linux"}}
_CROSS = {"android", "ios", "emscripten", "wasm"}  # built with another compiler than this computer's


def sources_of(root: pathlib.Path, files: Collection[str], file: str) -> tuple[str, ...]:
    """By their paths in the project; `file` is "meson.build" or "CMakeLists.txt". Not another repository's checkout."""
    if _is_a_module_of_zephyr(root, file):
        below = _projects_below(root, [path for path in files if path != f"{_OF_ZEPHYR}{file}"], file)  # which Zephyr reads, too
        return tuple(folder for folder in below if not folder.startswith(_TRIALS)) or below
    part = is_a_part_of_esp_idf(root, file)
    if (root / file).is_file() and not part:
        return (TOP,)
    if (root / _DESIGN).is_file():
        return _projects_below(root, files, file)  # a part of it, as the firmware of a processor in the FPGA
    if any((root / other).is_file() and not _only_runs_scripts(root, other) for other in PROJECT_FILES if not (part and other == file)) or any(path.endswith((*_HARDWARE, ".ino")) for path in files):
        return ()
    return _projects_below(root, files, file)


def _only_runs_scripts(root: pathlib.Path, file: str) -> bool:
    """A Makefile that compiles nothing, as one that packs a release: what is below says how the project is built."""
    return file in _MAKEFILES and (text := project_text(root, {}, file)) is not None and _COMPILES.search(_COMMENT.sub("", text)) is None and "\n\t" in text


def _is_a_module_of_zephyr(root: pathlib.Path, file: str) -> bool:
    """The usual repository of a Zephyr application: Zephyr's own build reads the file at the top, and what is built is in `app/`."""
    return file == "CMakeLists.txt" and (root / "zephyr" / "module.yml").is_file() and (root / file).is_file() and not _says_project(root, file)


def is_a_part_of_esp_idf(root: pathlib.Path, file: str) -> bool:
    """A component, which the projects that use it build: its own are its examples. Many an Arduino library is one too."""
    return file == "CMakeLists.txt" and _OF_ESP_IDF.search(project_text(root, {}, file) or "") is not None


def _projects_below(root: pathlib.Path, files: Collection[str], file: str) -> tuple[str, ...]:
    found: list[str] = []
    apart = Trust().needs_its_own(root)
    near = False  # whether one of `found` is
    for folder in filterfalse(apart, _folders_with(files, file)):
        if _depth(folder) > _DEEPEST and (near or not _NOT_WORKED_ON.isdisjoint(folder.lower().split("/"))):
            continue
        if len(found) == _MOST:
            break
        if not any(folder.startswith(f"{above}/") for above in found) and _is_a_project(root, folder, file):
            found.append(folder)
            near = near or _depth(folder) <= _DEEPEST
    return tuple(found)


def _folders_with(files: Collection[str], file: str) -> list[str]:
    """The nearest to the top first, those for another system last. None that a program would read as an option,
    nor what a project keeps for its CI."""
    folders = (path.removesuffix(f"/{file}") for path in files if path.endswith(f"/{file}") and not is_vendored(path))
    return sorted((folder for folder in folders if _depth(folder) <= _DEEPEST_ALONE and not folder.startswith(("-", "."))), key=lambda folder: (_depth(folder) > _DEEPEST, _is_for_another(folder), folder.count("/"), folder))


def _depth(folder: str) -> int:
    return folder.removeprefix(_OF_ZEPHYR).count("/") + 1


def _is_for_another(folder: str, system: str = sys.platform) -> bool:
    """`examples/example_android_opengl3`, by its name."""
    others = _CROSS.union(*(words for name, words in _SYSTEMS.items() if name != system))
    return not others.isdisjoint(re.split(r"[^a-z0-9]+", folder.lower()))


def _is_a_project(root: pathlib.Path, folder: str, file: str) -> bool:
    return not (root / folder / ".git").exists() and _says_project(root, f"{folder}/{file}")


def _says_project(root: pathlib.Path, path: str) -> bool:
    return _IS_A_PROJECT.search(project_text(root, {}, path) or "") is not None


def own_project_of(root: pathlib.Path, files: Collection[str], path: str) -> str | None:
    """The nearest folder above the file, below the top, that Meson or CMake builds as a project: `boards/korvo1`."""
    there = set(files)
    folders = (folder.as_posix() for folder in list(pathlib.PurePosixPath(path).parents)[:-1])
    return next((folder for folder in folders for file in ("meson.build", "CMakeLists.txt") if f"{folder}/{file}" in there and _is_a_project(root, folder, file)), None)


def chosen(sources: Collection[str], asked: str) -> str:
    """The one to set up; raises ValueError when it has to be said, or is none of them."""
    if asked and asked not in sources:
        raise ValueError(f"{asked!r} has no project to set up: there are {', '.join(sources) or 'none'}")
    if not asked and len(sources) > 1:
        raise ValueError(f"say which folder to set up, as source: {', '.join(sources)}")
    return asked or next(iter(sources), TOP)


def made_from(root: pathlib.Path, sources: Collection[str], said: str | None) -> str | None:
    """Which of the sources a build folder says it is made from, by any path to it; None when it is none of them."""
    if not said:
        return None
    if is_network_path(said):  # not asked of the disk: a build folder may name any computer
        there = pathlib.PureWindowsPath(said)
        return next((source for source in sources if pathlib.PureWindowsPath(root / source) == there), None)
    there = pathlib.Path(said).resolve()
    return next((source for source in sources if (root / source).resolve() == there), None)


def source_of(workspace: Workspace, folder: BuildFolder | None) -> str | None:
    """Which folder of the project a build folder is made from; None when it is not known."""
    if folder is None:
        return None
    said = (system.made_from(folder.path) for system in workspace.build_systems if hasattr(system, "made_from"))
    return next(filter(None, said), None)


def named_in(source: str, name: str) -> str:
    """A build folder beside the sources it is made from."""
    return name if source == TOP else f"{source}/{name}"
