"""A Meson build folder as Meson describes it to IDEs: its `meson-info/` files, the machine files
it was set up with and its last test results. Pure: files are read through `read_text`."""

import ast
import configparser
import importlib.machinery
import json
import logging
import os
import pathlib
from collections.abc import Callable
from dataclasses import dataclass

_LOGGER = logging.getLogger(__name__)
_EXTENSION_SUFFIXES = tuple(importlib.machinery.EXTENSION_SUFFIXES)

ReadText = Callable[[pathlib.Path], str | None]


@dataclass(frozen=True)
class Target:
    name: str
    type: str
    id: str
    filenames: tuple[str, ...]


FAILED = ("FAIL", "TIMEOUT", "ERROR", "UNEXPECTEDPASS")
_MAX_OUTPUT_CHARS = 4_000


@dataclass(frozen=True)
class Test:
    __test__ = False  # a Meson test, not a pytest class
    name: str
    suites: tuple[str, ...]


@dataclass(frozen=True)
class TestResult:
    __test__ = False
    name: str  # without the "project:" prefix the log gives it
    result: str  # OK FAIL SKIP TIMEOUT EXPECTEDFAIL UNEXPECTEDPASS ERROR
    duration: float
    output: str = ""  # the end of what a failed test said


@dataclass(frozen=True)
class Option:
    name: str
    section: str        # "core", "base", "compiler", "directory", "user", "backend", "test", ...
    type: str           # "boolean", "combo", "integer", "string", "array", "feature"
    value: object       # bool, int, str, or a tuple of str for an array (never a list: frozen)
    choices: tuple[str, ...] = ()   # combo and feature: the allowed values as strings; else ()
    description: str = ""


@dataclass(frozen=True)
class MesonModel:
    folder: pathlib.Path
    targets: tuple[Target, ...] = ()
    tests: tuple[Test, ...] = ()
    native_files: tuple[str, ...] = ()
    cross_files: tuple[str, ...] = ()
    results: tuple[TestResult, ...] = ()
    options: tuple[Option, ...] = ()


def read_model(folder: pathlib.Path, read_text: ReadText) -> MesonModel:
    """What can be read of `folder`; a file Meson has not (fully) written yet counts as empty."""
    info = folder / "meson-info"
    machines = _machine_files(read_text(folder / "meson-private" / "cmd_line.txt"))
    return MesonModel(
        folder=folder,
        targets=tuple(_targets(_json_list(read_text, info / "intro-targets.json"))),
        tests=tuple(_tests(_json_list(read_text, info / "intro-tests.json"))),
        native_files=machines.get("native_file", ()),
        cross_files=machines.get("cross_file", ()),
        results=_results(read_text(folder / "meson-logs" / "testlog.json")),
        options=tuple(_options(_json_list(read_text, info / "intro-buildoptions.json"))),
    )


def python_paths(model: MesonModel) -> list[pathlib.Path]:
    """The folders holding the Python extension modules the build makes."""
    paths: list[pathlib.Path] = []
    for target in model.targets:
        if target.type != "shared module":
            continue
        for output in target.filenames:
            path = pathlib.Path(output)
            if not path.is_absolute():
                path = model.folder / path
            if path.name.endswith(_EXTENSION_SUFFIXES) and path.parent not in paths:
                paths.append(path.parent)
    return paths


def compiled_files(folder: pathlib.Path, root: pathlib.Path, read_text: ReadText) -> dict[str, str]:
    """Object file (as ninja names it) -> its source, relative to `root` when it is inside."""
    return {
        str(item["output"]): _shown_path(folder / item["file"], root)
        for item in _json_list(read_text, folder / "compile_commands.json")
        if isinstance(item, dict) and "output" in item and "file" in item
    }


def _shown_path(path: pathlib.Path, root: pathlib.Path) -> str:
    whole = pathlib.Path(os.path.normpath(path))
    return whole.relative_to(root).as_posix() if whole.is_relative_to(root) else whole.as_posix()


def option_text(option: Option) -> str:
    """The value as `meson configure -D` takes it."""
    if isinstance(option.value, bool):
        return "true" if option.value else "false"
    if isinstance(option.value, tuple):
        return ",".join(option.value)
    return str(option.value)


def _json_list(read_text: ReadText, path: pathlib.Path) -> list:
    text = read_text(path)
    if text is None:
        return []
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as error:
        # A build folder Meson has not finished configuring is normal: one line, no traceback.
        _LOGGER.warning("meson: cannot read %s: %s", path, error)
        return []
    return data if isinstance(data, list) else []


def _targets(items: list) -> list[Target]:
    return [
        Target(
            str(item["name"]),
            str(item.get("type", "")),
            str(item.get("id", "")),
            tuple(str(name) for name in item.get("filename", [])),
        )
        for item in items
        if isinstance(item, dict) and "name" in item
    ]


def _tests(items: list) -> list[Test]:
    return [
        Test(str(item["name"]), tuple(str(suite) for suite in item.get("suite", [])))
        for item in items
        if isinstance(item, dict) and "name" in item
    ]


def _options(items: list) -> list[Option]:
    return [
        Option(
            str(item["name"]),
            str(item.get("section", "")),
            str(item.get("type", "")),
            _option_value(item.get("value")),
            tuple(str(choice) for choice in item.get("choices", [])),
            str(item.get("description", "")),
        )
        for item in items
        if isinstance(item, dict) and "name" in item and item.get("machine") != "build"
    ]


def _option_value(value: object) -> object:
    """A JSON value as the model keeps it: an array is a tuple of strings, the rest as is."""
    if isinstance(value, list):
        return tuple(str(entry) for entry in value)
    return value


def _machine_files(text: str | None) -> dict[str, tuple[str, ...]]:
    """`[properties] native_file = ['a.ini']` as Meson records its setup command."""
    if text is None:
        return {}
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return {}
    found = {}
    for key in ("native_file", "cross_file"):
        raw = parser.get("properties", key, fallback=None)
        if raw is None:
            continue
        try:
            value = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            continue
        if isinstance(value, list):
            found[key] = tuple(str(path) for path in value)
    return found


def _said(item: dict) -> str:
    if item.get("result") not in FAILED:
        return ""
    said = [str(item.get(stream) or "").strip() for stream in ("stdout", "stderr")]
    return "\n".join(filter(None, said))[-_MAX_OUTPUT_CHARS:]


def _results(text: str | None) -> tuple[TestResult, ...]:
    """One JSON object a line, as `meson test` writes `testlog.json`; broken lines skipped."""
    results = []
    for line in (text or "").splitlines():
        try:
            item = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(item, dict) or "name" not in item:
            continue
        name = str(item["name"]).partition(":")[2] or str(item["name"])
        results.append(
            TestResult(name, str(item.get("result", "")), float(item.get("duration", 0.0)), _said(item))
        )
    return tuple(results)
