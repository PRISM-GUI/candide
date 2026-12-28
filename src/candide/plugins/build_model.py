"""A build folder whatever made it (Meson, CMake): its targets, tests, options and last results."""

import importlib.machinery
import json
import logging
import os
import pathlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from candide.core.workspace import BuildFolder

_LOGGER = logging.getLogger(__name__)
_EXTENSION_SUFFIXES = tuple(importlib.machinery.EXTENSION_SUFFIXES)
MAX_OUTPUT_CHARS = 4_000  # kept of what a failed test said

ReadText = Callable[[pathlib.Path], str | None]


EMULATED = "emulated program"  # the type of a target that runs in an emulator, by a command
SCRIPT = "script"  # the type of a target that is a script of package.json
GOAL = "goal"  # of what a Makefile does that is no program nor library: clean, install


@dataclass(frozen=True)
class Target:
    name: str
    type: str
    id: str
    filenames: tuple[str, ...]
    source: str = ""  # the file of the project it is made from, where there is one that says it all
    folder: str = ""  # where it runs; "" for the build folder
    command: tuple[str, ...] = ()  # what runs it in `folder`, for one that is no program: a script of package.json, a benchmark
    environment: tuple[tuple[str, str], ...] = ()  # what is set for that command beside the usual
    declared: str = ""  # the build file that makes it, in full
    line: int | None = None  # where in it, 0-based; None when only the file is known
    sources: tuple[str, ...] = ()  # in full
    uses: tuple[str, ...] = ()  # the ids of the targets it needs, where the build system tells them with the rest
    part: str = ""  # the project inside the project it belongs to: a library that was fetched

    @property
    def runs(self) -> bool:
        return self.type == "executable" or bool(self.command)


PROGRAMS_AND_LIBRARIES = {"executable", "static library", "shared library", "shared module", "object library"}  # of Meson and CMake

LANGUAGES = {"c": "C", "cpp": "C++", "objc": "Objective-C", "objcpp": "Objective-C++", "cs": "C#", "cuda": "CUDA", "cython": "Cython", "nasm": "NASM"}

FAILED = ("FAIL", "TIMEOUT", "ERROR", "UNEXPECTEDPASS")
PASSED = ("OK", "EXPECTEDFAIL")


@dataclass(frozen=True)
class Test:
    __test__ = False  # a Meson or CMake test, not a pytest class
    name: str
    suites: tuple[str, ...] = ()
    path: str = ""  # where it is declared, relative to the project; CMake alone says it
    line: int = 0  # 0-based
    command: tuple[str, ...] = ()  # what runs it; empty when it is not known before a build
    folder: str = ""  # where it runs; "" for the build folder
    environment: tuple[tuple[str, str], ...] = ()  # what is set for it beside the usual
    brings_others: bool = False  # tests that run before or after it, whose programs it does not name
    typed: str = ""  # what a user types to run it, where its build system alone does not tell


@dataclass(frozen=True)
class TestResult:
    __test__ = False
    name: str  # as Test.name
    result: str  # OK FAIL SKIP TIMEOUT EXPECTEDFAIL UNEXPECTEDPASS ERROR
    duration: float
    output: str = ""  # the end of what a failed test said
    message: str = ""  # that in a line, when the tool says which it is
    failed_at: tuple[str, int] | None = None  # the line of the project (from 0), when the tool says it
    written_at: tuple[str, int] | None = None  # the same, of the test itself
    started: float = 0.0  # when, in seconds since 1970; 0 when the tool does not say it
    runs: int = 1  # how many times it ran, one after another


@dataclass(frozen=True)
class Option:
    name: str
    section: str        # "core", "base", "compiler", "directory", "user", "backend", "test", ...
    type: str           # "boolean", "combo", "integer", "string", "array", "feature"
    value: object       # bool, int, str, or a tuple of str for an array (never a list: frozen)
    choices: tuple[str, ...] = ()   # combo and feature: the allowed values as strings; else ()
    description: str = ""


@dataclass(frozen=True)
class Compiler:
    language: str  # as people say it
    name: str  # "gcc"
    version: str


@dataclass(frozen=True)
class Library:
    """One that was looked for on the computer, or among the parts of the project."""

    name: str
    version: str
    found_by: str  # "pkgconfig", "internal"...


@dataclass(frozen=True)
class BuildModel:
    folder: pathlib.Path
    targets: tuple[Target, ...] = ()
    tests: tuple[Test, ...] = ()
    native_files: tuple[str, ...] = ()
    cross_files: tuple[str, ...] = ()
    results: tuple[TestResult, ...] = ()
    options: tuple[Option, ...] = ()
    compilers: tuple[Compiler, ...] = ()
    libraries: tuple[Library, ...] = ()
    printed_from: pathlib.Path | None = None  # where the paths its programs print start; None: `folder`

    @property
    def paths_from(self) -> pathlib.Path:
        return self.printed_from or self.folder


def targets_of(model: BuildModel, test: Test) -> list[str]:
    """The executables of the build folder that its command names."""
    words = {pathlib.Path(word) for word in test.command}
    return [target.name for target in model.targets if target.type == "executable" and words & {model.folder / name for name in target.filenames}]


def python_modules(model: BuildModel) -> list[pathlib.Path]:
    """The Python extension modules that the build makes."""
    outputs = [output for target in model.targets if target.type == "shared module" for output in target.filenames]
    return [model.folder / output for output in outputs if output.endswith(_EXTENSION_SUFFIXES)]


def python_paths(model: BuildModel) -> list[pathlib.Path]:
    """The folders holding the Python extension modules the build makes, then those its tests import from."""
    paths = [module.parent for module in python_modules(model)]
    said = [value for test in model.tests for name, value in test.environment if name == "PYTHONPATH"]
    imported = [pathlib.Path(folder) for value in dict.fromkeys(said) for folder in value.split(os.pathsep) if folder]
    return list(dict.fromkeys([*paths, *filter(pathlib.Path.is_absolute, imported)]))


def folder_of(path: pathlib.Path, root: pathlib.Path, model: BuildModel) -> BuildFolder:
    """The build folder at `path` of `root`, with what `model` says its commands and Python paths are."""
    commands = path / "compile_commands.json"
    return BuildFolder(
        path=path,
        name=path.relative_to(root).as_posix(),
        compile_commands=commands if commands.is_file() else None,
        python_paths=python_paths(model),
    )


def importable_from(paths: Iterable[pathlib.Path]) -> list[pathlib.Path]:
    """`paths` holds extension modules; one that lies in a whole package that the build puts together is imported from above it."""
    return list(dict.fromkeys(map(_above_its_package, paths)))


def _above_its_package(folder: pathlib.Path) -> pathlib.Path:
    return next(each for each in (folder, *folder.parents) if not (each / "__init__.py").is_file())


def runs_pytest(model: BuildModel) -> bool:
    """Whether one of the build's own tests is pytest."""
    return any(pathlib.PurePath(word).stem in ("pytest", "py.test") for test in model.tests for word in test.command)


def compiled_files(folder: pathlib.Path, root: pathlib.Path, read_text: ReadText) -> dict[str, str]:
    """Object file (as ninja names it) -> its source, relative to `root` when it is inside."""
    return {
        _in_folder(str(item["output"]), folder): shown_path(folder / item["file"], root)
        for item in json_list(read_text, folder / "compile_commands.json")
        if isinstance(item, dict) and "output" in item and "file" in item
    }


def _in_folder(output: str, folder: pathlib.Path) -> str:
    """As ninja names it: CMake writes the whole path."""
    path = pathlib.PurePath(output)
    return path.relative_to(folder).as_posix() if path.is_relative_to(folder) else output


def shown_path(path: pathlib.Path, root: pathlib.Path) -> str:
    whole = pathlib.Path(os.path.normpath(path))
    return whole.relative_to(root).as_posix() if whole.is_relative_to(root) else whole.as_posix()


def option_text(option: Option) -> str:
    """The value as `meson configure -D` takes it."""
    if isinstance(option.value, bool):
        return "true" if option.value else "false"
    if isinstance(option.value, tuple):
        return ",".join(option.value)
    return str(option.value)


def json_of(read_text: ReadText, path: pathlib.Path):
    """The file's JSON, None when it is missing or not (fully) written yet."""
    text = read_text(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as error:
        # A build folder not configured yet is normal: one line, no traceback.
        _LOGGER.warning("cannot read %s: %s", path, error)
        return None


def json_list(read_text: ReadText, path: pathlib.Path) -> list:
    data = json_of(read_text, path)
    return data if isinstance(data, list) else []
