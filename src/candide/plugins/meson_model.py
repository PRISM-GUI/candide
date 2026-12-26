"""A Meson build folder as Meson describes it to IDEs: its `meson-info/` files, the machine files
it was set up with and its last test results. Pure: files are read through `read_text`."""

import ast
import configparser
import json
import pathlib

from candide.plugins.build_model import (
    FAILED,
    MAX_OUTPUT_CHARS,
    BuildModel,
    Option,
    ReadText,
    Target,
    Test,
    TestResult,
    json_list,
)


def read_model(folder: pathlib.Path, read_text: ReadText) -> BuildModel:
    """What can be read of `folder`; a file Meson has not (fully) written yet counts as empty."""
    info = folder / "meson-info"
    machines = _machine_files(read_text(folder / "meson-private" / "cmd_line.txt"))
    return BuildModel(
        folder=folder,
        targets=tuple(_targets(json_list(read_text, info / "intro-targets.json"))),
        tests=tuple(_tests(json_list(read_text, info / "intro-tests.json"))),
        native_files=machines.get("native_file", ()),
        cross_files=machines.get("cross_file", ()),
        results=_results(read_text(folder / "meson-logs" / "testlog.json")),
        options=tuple(_options(json_list(read_text, info / "intro-buildoptions.json"))),
    )


def files_of_tests(folder: pathlib.Path, names: list[str], read_text: ReadText) -> list[str]:
    """What ninja has to make before the tests `names` run, by its paths in the folder."""
    info = folder / "meson-info"
    made = {target.id: target.filenames for target in _targets(json_list(read_text, info / "intro-targets.json"))}
    tests = [item for item in json_list(read_text, info / "intro-tests.json") if isinstance(item, dict) and item.get("name") in names]
    files = [pathlib.Path(file) for test in tests for id in test.get("depends", []) for file in made.get(str(id), ())]
    return sorted({file.relative_to(folder).as_posix() for file in files if file.is_relative_to(folder)})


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
        Test(
            str(item["name"]),
            tuple(str(suite) for suite in item.get("suite", [])),
            command=tuple(map(str, item.get("cmd") or [])),
            folder=str(item.get("workdir") or ""),
            environment=tuple((str(name), str(value)) for name, value in (item.get("env") or {}).items()),
        )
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
    return "\n".join(filter(None, said))[-MAX_OUTPUT_CHARS:]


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
            TestResult(name, str(item.get("result", "")), float(item.get("duration", 0.0)), _said(item), started=float(item.get("startTime") or 0.0))
        )
    return tuple(results)
