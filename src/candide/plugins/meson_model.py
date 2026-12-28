"""A Meson build folder as Meson describes it to IDEs: its `meson-info/` files, the machine files
it was set up with and its last test results. Pure: files are read through `read_text`."""

import ast
import configparser
import dataclasses
import json
import pathlib
import re

from candide.core.memory_reports import shortened
from candide.plugins.build_model import (
    FAILED,
    LANGUAGES,
    MAX_OUTPUT_CHARS,
    PASSED,
    BuildModel,
    Compiler,
    Library,
    Option,
    ReadText,
    Target,
    Test,
    TestResult,
    json_list,
    json_of,
)


_PYTHON = re.compile(r"^Program python\S*(?: \([^)]*\))? found: YES \((?P<path>[^)]+)\)", re.MULTILINE)
_NAMELESS = re.compile(r"\bfind_installation\(\s*(?:\)|\w+\s*:)")
_NAMED = re.compile(r"\b(?:find_installation|find_program)\(\s*['\"]python")


def python_of(folder: pathlib.Path, read_text: ReadText) -> str:
    """The Python that the project looked for by its name, "" when it did not. One it asks for without a name is the one that runs Meson,
    whatever the environment."""
    found = _PYTHON.search(read_text(folder / "meson-logs" / "meson-log.txt") or "")
    if found is None:
        return ""
    files = map(pathlib.Path, map(str, json_list(read_text, folder / "meson-info" / "intro-buildsystem_files.json")))
    texts = [read_text(file) or "" for file in files if file.name == "meson.build" and "subprojects" not in file.parts]
    is_by_name = any(map(_NAMED.search, texts)) and not any(map(_NAMELESS.search, texts))
    return found["path"] if is_by_name else ""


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
        options=tuple(options_of(json_list(read_text, info / "intro-buildoptions.json"))),
        compilers=tuple(_compilers(json_of(read_text, info / "intro-compilers.json"))),
        libraries=tuple(_libraries(json_list(read_text, info / "intro-dependencies.json"))),
    )


def files_of_tests(folder: pathlib.Path, names: list[str], read_text: ReadText) -> list[str]:
    """What ninja has to make before the tests `names` run, by its paths in the folder."""
    info = folder / "meson-info"
    made = {target.id: target.filenames for target in _targets(json_list(read_text, info / "intro-targets.json"))}
    tests = [item for item in json_list(read_text, info / "intro-tests.json") if isinstance(item, dict) and item.get("name") in names]
    files = [_in_folder(folder, file) for test in tests for id in test.get("depends", []) for file in made.get(str(id), ())]
    return sorted({file.relative_to(folder).as_posix() for file in files if file is not None})


def _in_folder(folder: pathlib.Path, file: str) -> pathlib.Path | None:
    """A target's file as a path of the folder: Meson names it from the folder, or in full."""
    path = pathlib.Path(file)
    path = path if path.is_absolute() else folder / path
    return path if path.is_relative_to(folder) else None


def _targets(items: list) -> list[Target]:
    return [
        Target(
            str(item["name"]),
            str(item.get("type", "")),
            str(item.get("id", "")),
            tuple(str(name) for name in item.get("filename", [])),
            declared=str(item.get("defined_in") or ""),
            sources=tuple(dict.fromkeys(str(file) for group in item.get("target_sources", []) for file in group.get("sources", []))),
            part=str(item.get("subproject") or ""),
        )
        for item in items
        if isinstance(item, dict) and "name" in item
    ]


def declared_line(text: str, target: str) -> int | None:
    """Of a meson.build, the one that makes `target`, 0-based; None when its name is worked out."""
    called = re.search(rf"\b(?:\w*executable|\w*library|shared_module|\w*jar|\w*target|\w*extension_module)\s*\(\s*(['\"]){re.escape(target)}\1", text)
    return text.count("\n", 0, called.start()) if called else None


def _compilers(said: object) -> list[Compiler]:
    host = said.get("host") if isinstance(said, dict) else None
    found = host.items() if isinstance(host, dict) else ()
    return [Compiler(LANGUAGES.get(language, language.capitalize()), str(each.get("id", "")), str(each.get("version", ""))) for language, each in found]


def _libraries(items: list) -> list[Library]:
    """A part of the project that overrides a dependency is there too, as "internal"."""
    named = (item for item in items if isinstance(item, dict) and item.get("name"))
    found = (Library(str(item["name"]), _version(item.get("version")), str(item.get("type", ""))) for item in named)
    return sorted(dict.fromkeys(found), key=lambda each: each.name.lower())


def _version(said: object) -> str:
    return "" if said in (None, "unknown", "none") else str(said)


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


def options_of(items: list) -> list[Option]:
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
    recorded = _recorded(text)
    return {} if recorded is None else _machine_paths(recorded)


def setup_arguments(text: str | None) -> list[str]:
    """What `meson setup` was given for the folder whose `meson-private/cmd_line.txt` is `text`: its options, then its machine files."""
    recorded = _recorded(text)
    if recorded is None:
        return []
    options = [f"-D{name}={value}" for name, value in recorded.items("options")] if recorded.has_section("options") else []
    flags = {"native_file": "--native-file", "cross_file": "--cross-file"}
    machines = [f"{flags[key]}={path}" for key, paths in _machine_paths(recorded).items() for path in paths]
    return [*options, *machines]


def _recorded(text: str | None) -> configparser.ConfigParser | None:
    """`cmd_line.txt` as Meson wrote it: a name may hold ":" (`sub:opt`) and a value a "%"."""
    if text is None:
        return None
    parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    parser.optionxform = str
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    return parser


def _machine_paths(recorded: configparser.ConfigParser) -> dict[str, tuple[str, ...]]:
    """The machine files that a setup was given; a value that is no list is ignored."""
    found = {}
    for key in ("native_file", "cross_file"):
        raw = recorded.get("properties", key, fallback=None) if recorded.has_section("properties") else None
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
    return shortened("\n".join(filter(None, said)), MAX_OUTPUT_CHARS)


def _results(text: str | None) -> tuple[TestResult, ...]:
    """One JSON object a line, as `meson test` writes `testlog.json`; broken lines skipped."""
    named: dict[str, list[TestResult]] = {}
    for result in _runs(text):
        named.setdefault(result.name, []).append(result)
    return tuple(map(_as_one, named.values()))


def answer_of_test(text: str | None, name: str) -> bool | None:
    """What `meson test <name>` said at that commit: True when the test passed, False when it failed, None when the log tells nothing
    of it. Its exit code is no help: 1 for all three."""
    said = [result.result for result in _runs(text) if result.name == name]
    if any(result in FAILED for result in said):
        return False
    return True if any(result in PASSED for result in said) else None


def _runs(text: str | None) -> list[TestResult]:
    """A line for each run of a test, the name without its suite."""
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
    return results


def _as_one(runs: list[TestResult]) -> TestResult:
    """The runs of a repeated test: the one that failed, whatever came after. Meson interrupts the others then."""
    ended = [run for run in runs if run.result != "INTERRUPT"] or runs
    told = next((run for run in ended if run.result in FAILED), ended[-1])
    return dataclasses.replace(told, runs=len(ended))
