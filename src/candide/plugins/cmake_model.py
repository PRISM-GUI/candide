"""A CMake build folder as CMake describes it to IDEs, through its file API
(https://cmake.org/cmake/help/latest/manual/cmake-file-api.7.html), and what ctest says of its tests.
Pure: files are read through `read_text`."""

from __future__ import annotations

import dataclasses
import datetime
import pathlib
import re
import xml.etree.ElementTree as ElementTree
from typing import NamedTuple

from candide.core.memory_reports import shortened
from candide.core.workspace import vendored_part
from candide.plugins.build_model import (
    EMULATED,
    LANGUAGES,
    MAX_OUTPUT_CHARS,
    BuildModel,
    Compiler, Library,
    Option,
    ReadText,
    Target,
    Test,
    TestResult,
    json_of,
    shown_path,
)

QUERY_FILE = pathlib.PurePath(".cmake/api/v1/query/client-candide/query.json")
QUERY = {"requests": [{"kind": "codemodel", "version": 2}, {"kind": "cache", "version": 2}, {"kind": "toolchains", "version": 1}, {"kind": "cmakeFiles", "version": 1}]}
TESTS_FILE = pathlib.PurePath(".cmake/candide-tests.json")  # what `ctest --show-only=json-v1` said
RESULTS_FILE = pathlib.PurePath(".cmake/candide-results.xml")  # what `ctest --output-junit` wrote
CONFIGURATION = "configuration"
_FOUND = re.compile(r"FIND_PACKAGE_MESSAGE_DETAILS_(\w+)")
_FOUND_VERSION = re.compile(r"\[v(\d[\w.]*)")
_CONFIGURED = re.compile(r"directory containing a CMake configuration file for ([\w.+-]+?)\.?$")
_FETCHED = re.compile(r"(?:^|/)_deps/([^/]+)-src(?:/|$)")
COVERAGE = "--coverage"  # the option that puts this flag among the compilers' own
FLAGS = ("CMAKE_CXX_FLAGS", "CMAKE_C_FLAGS")
_PYTHON = re.compile(r"^(_Python3?_EXECUTABLE|PYTHON_EXECUTABLE):\w+=(.*)$", re.MULTILINE)
FORGET_PYTHON = ("-U", "_Python*", "-U", "Python*_EXECUTABLE", "-U", "PYTHON_EXECUTABLE")  # CMake looks for one once, then keeps it
_REPLY = pathlib.PurePath(".cmake/api/v1/reply")

_NATIVE_ZEPHYR = "native_runner_executable"
_IN_QEMU = "run_qemu"
_EMULATED_ZEPHYR = {"zephyr_final", _IN_QEMU}
# In Meson's words, which the window and the run commands know.
_TYPES = {
    "EXECUTABLE": "executable",
    "STATIC_LIBRARY": "static library",
    "SHARED_LIBRARY": "shared library",
    "MODULE_LIBRARY": "shared module",
    "OBJECT_LIBRARY": "object library",
    "INTERFACE_LIBRARY": "interface library",
    "UTILITY": "custom",
}
_RESULTS = {"run": "OK", "fail": "FAIL", "notrun": "SKIP", "disabled": "SKIP"}
_NAMES = {"GNU": "gcc", "Clang": "clang", "AppleClang": "Apple clang"}
_BUILD_TYPES = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
_HIDDEN = ("INTERNAL", "STATIC", "UNINITIALIZED")  # cache entries nobody sets


def read_model(folder: pathlib.Path, root: pathlib.Path, read_text: ReadText, configuration: str = "", source: pathlib.Path | None = None) -> BuildModel:
    """What can be read of `folder`; what CMake or ctest has not written yet counts as empty. `configuration`: the one
    chosen, for a generator that makes several (Ninja Multi-Config, Visual Studio). `source`: what the folder is made from, when it is not `root`."""
    replies, places = _replies(folder, read_text), _Places(root, source or root)
    return BuildModel(
        folder=folder,
        targets=tuple(_targets(folder, _configuration(replies.get("codemodel"), configuration), places, read_text)),
        tests=tuple(_tests(json_of(read_text, folder / TESTS_FILE), places)),
        results=tuple(_results(read_text(folder / RESULTS_FILE))),
        options=tuple(_made_options(replies.get("codemodel"), configuration) + _options(replies.get("cache"))),
        compilers=tuple(_compilers(replies.get("toolchains"))),
        libraries=tuple(_libraries(replies.get("cache"))),
    )


def python_given(cache: str | None, python: pathlib.Path) -> list[str]:
    """What has CMake use `python` in a folder where it found another. Each finder that looked for one is told the path: that of old
    projects takes python3.15 before python, and the others what `Python3_ROOT_DIR` says before the active environment."""
    finders = dict.fromkeys(name.removeprefix("_") for name, _value in _PYTHON.findall(cache or ""))
    return [*FORGET_PYTHON, *(f"-D{name}={python}" for name in finders)]


def generator_of(cache: str | None) -> list[str]:
    """What tells CMake to make the folder's files as it made them the first time."""
    said = dict(re.findall(r"^CMAKE_(GENERATOR|GENERATOR_PLATFORM|GENERATOR_TOOLSET|MAKE_PROGRAM):\w+=(.+)$", cache or "", re.MULTILINE))
    asked = [part for flag, name in (("-G", "GENERATOR"), ("-A", "GENERATOR_PLATFORM"), ("-T", "GENERATOR_TOOLSET")) if name in said for part in (flag, said[name])]
    return [*asked, *([f"-DCMAKE_MAKE_PROGRAM={said['MAKE_PROGRAM']}"] if "MAKE_PROGRAM" in said else [])]


def python_of(cache: str | None) -> str:
    """The Python that the project's CMake files found, or were given; "" when they look for none."""
    found = {name: value for name, value in _PYTHON.findall(cache or "") if value and not value.endswith("-NOTFOUND")}
    return next((found[name] for name in ("_Python_EXECUTABLE", "_Python3_EXECUTABLE", "PYTHON_EXECUTABLE") if name in found), "")


def source_folder(cache: str | None) -> str | None:
    """The project a CMakeCache.txt was made for."""
    for line in (cache or "").splitlines():
        if line.startswith("CMAKE_HOME_DIRECTORY:"):
            return line.partition("=")[2]
    return None


def last_reply(folder: pathlib.Path) -> pathlib.Path | None:
    """Of the last run of CMake that succeeded; the newest index names the files that belong together."""
    return max((folder / _REPLY).glob("index-*.json"), default=None)


def has_reply(folder: pathlib.Path) -> bool:
    """CMake ran there since it was asked."""
    return last_reply(folder) is not None


def input_files(folder: pathlib.Path, read_text: ReadText) -> list[str]:
    """The files CMake read, but its own modules and those it wrote: absolute, or relative to what the folder is made from."""
    said = _replies(folder, read_text).get("cmakeFiles") or {}
    inputs = [each for each in said.get("inputs", []) if isinstance(each, dict)]
    return [str(each.get("path", "")) for each in inputs if not each.get("isCMake") and not each.get("isGenerated")]


def _replies(folder: pathlib.Path, read_text: ReadText) -> dict[str, dict]:
    """Kind -> its reply."""
    last = last_reply(folder)
    index = json_of(read_text, last) if last is not None else None
    if not isinstance(index, dict):
        return {}
    asked = index.get("reply", {}).get("client-candide", {}).get("query.json", {}).get("responses", [])
    found = {}
    for response in asked:
        if isinstance(response, dict) and "jsonFile" in response:
            reply = json_of(read_text, folder / _REPLY / str(response["jsonFile"]))
            if isinstance(reply, dict):
                found[str(response.get("kind"))] = reply
    return found


def configuration_of(folder: pathlib.Path, read_text: ReadText, chosen: str) -> str:
    """The configuration to build and test: `chosen`, else the first; "" when the folder has a single one."""
    codemodel = _replies(folder, read_text).get("codemodel")
    return str(_configuration(codemodel, chosen).get("name", "")) if len(_configurations(codemodel)) > 1 else ""


def compiler_of(folder: pathlib.Path, read_text: ReadText) -> tuple[str, str]:
    """The id and the program of its C++ compiler, else of its C one."""
    said = {
        str(each.get("language")): each.get("compiler", {})
        for each in (_replies(folder, read_text).get("toolchains") or {}).get("toolchains", [])
    }
    compiler = said.get("CXX") or said.get("C") or {}
    return str(compiler.get("id", "")), str(compiler.get("path", ""))


def _configurations(codemodel: dict | None) -> list[dict]:
    return (codemodel or {}).get("configurations") or [{}]


def _configuration(codemodel: dict | None, chosen: str) -> dict:
    there = _configurations(codemodel)
    return next((each for each in there if each.get("name") == chosen), there[0])


def _made_options(codemodel: dict | None, chosen: str) -> list[Option]:
    """Of Candide, not in CMake's cache: which configuration is built."""
    names = tuple(str(each.get("name", "")) for each in _configurations(codemodel))
    now = str(_configuration(codemodel, chosen).get("name", ""))
    about = "What is built and tested: this folder holds several"
    return [Option(CONFIGURATION, "core", "combo", now, names, about)] if len(names) > 1 else []


def _compilers(toolchains: dict | None) -> list[Compiler]:
    found = [(str(each.get("language")), each.get("compiler", {})) for each in (toolchains or {}).get("toolchains", [])]
    said = [Compiler(LANGUAGES.get(language.lower().replace("cxx", "cpp"), language), _NAMES.get(str(it.get("id")), str(it.get("id", ""))), str(it.get("version", ""))) for language, it in found]
    return [each for each in said if each.name]


def _libraries(cache: dict | None) -> list[Library]:
    """What find_package() found: a find module says it with its version, a package's own configuration with its folder."""
    found = {}
    for entry in (cache or {}).get("entries", []):
        name, value = str(entry.get("name", "")), str(entry.get("value", ""))
        if module := _FOUND.fullmatch(name):
            version = _FOUND_VERSION.search(value)
            found[module.group(1).lower()] = Library(module.group(1), version.group(1) if version else "", "cmake")
        elif (package := _CONFIGURED.search(_about(entry))) and value and not value.endswith("-NOTFOUND"):
            found.setdefault(package.group(1).lower(), Library(package.group(1), "", "cmake"))
    return [found[name] for name in sorted(found) if name.rpartition("_")[0] not in found]  # MPI has MPI_C and MPI_CXX beside it


def _about(entry: dict) -> str:
    return next((str(each.get("value")) for each in entry.get("properties", []) if each.get("name") == "HELPSTRING"), "")


class _Places(NamedTuple):
    root: pathlib.Path  # of the project, where the paths shown start
    source: pathlib.Path  # where those CMake says do


def _place(graph: dict, node: object, places: _Places) -> tuple[pathlib.Path, int] | None:
    """The call of CMake that made something: its file, and its line, 0-based."""
    files, nodes = graph.get("files", []), graph.get("nodes", [])
    if not isinstance(node, int) or node >= len(nodes) or nodes[node].get("file", len(files)) >= len(files):
        return None
    return places.source / files[nodes[node]["file"]], max(0, nodes[node].get("line", 1) - 1)


def _part(folder: str, places: _Places) -> str:
    """Whose code the CMake folder has: a project fetched by CMake itself (FetchContent), or one kept in a folder for such. Not each
    project(): many projects have one for each of their tests."""
    fetched = _FETCHED.search(folder)
    return fetched.group(1) if fetched else vendored_part(f"{shown_path(places.source / folder, places.root)}/CMakeLists.txt")


def _targets(folder: pathlib.Path, configuration: dict, places: _Places, read_text: ReadText) -> list[Target]:
    targets, directories = [], configuration.get("directories", [])
    for entry in configuration.get("targets", []):
        said = json_of(read_text, folder / _REPLY / str(entry.get("jsonFile")))
        if isinstance(said, dict) and not said.get("isGeneratorProvided"):
            files = tuple(str(artifact["path"]) for artifact in said.get("artifacts", []))
            path, line = _place(said.get("backtraceGraph", {}), said.get("backtrace"), places) or ("", None)
            at = entry.get("directoryIndex", 0)
            made_in = str(directories[at].get("source", ".")) if at < len(directories) else "."
            targets.append(Target(
                str(said["name"]), _TYPES.get(said.get("type"), "custom"), str(said.get("id", "")), files, declared=str(path), line=line,
                sources=tuple(str(places.source / each["path"]) for each in said.get("sources", []) if not each.get("isGenerated")),
                part=_part(made_in, places), uses=tuple(str(each.get("id", "")) for each in said.get("dependencies", [])),
            ))
    return _of_zephyr(targets, folder)


def _of_zephyr(targets: list[Target], folder: pathlib.Path) -> list[Target]:
    """Zephyr makes its program for this computer (its board `native_sim`) with a command of its own, from one that does not start. That of
    a board there is an emulator for runs in it, by a target of the build."""
    names = {target.name for target in targets}
    if _EMULATED_ZEPHYR <= names:
        starts = ("cmake", "--build", str(folder), "--target", _IN_QEMU)
        return [dataclasses.replace(target, type=EMULATED, command=starts) if target.name == _IN_QEMU else target for target in targets]
    if _NATIVE_ZEPHYR not in names:
        return targets
    return [
        dataclasses.replace(target, type="executable", filenames=("zephyr/zephyr.exe",)) if target.name == _NATIVE_ZEPHYR else target
        for target in targets if target.type != "executable"
    ]


def parts_installed(folder: pathlib.Path, read_text: ReadText) -> set[str]:
    """The components of what install() names; what has none is in CMake's own "Unspecified"."""
    directories = _configuration(_replies(folder, read_text).get("codemodel"), "").get("directories", [])
    replies = (json_of(read_text, folder / _REPLY / str(entry.get("jsonFile"))) for entry in directories)
    return {str(each["component"]) for said in replies if isinstance(said, dict) for each in said.get("installers", []) if each.get("component")}


def compile_flags(folder: pathlib.Path, read_text: ReadText, chosen: str) -> list[str]:
    """What the compilers are told for the project's targets, whatever the generator."""
    configuration = _configuration(_replies(folder, read_text).get("codemodel"), chosen)
    replies = (json_of(read_text, folder / _REPLY / str(entry.get("jsonFile"))) for entry in configuration.get("targets", []))
    groups = (group for said in replies if isinstance(said, dict) for group in said.get("compileGroups", []))
    return [str(part.get("fragment", "")) for group in groups for part in group.get("compileCommandFragments", [])]


def _options(cache: dict | None) -> list[Option]:
    options = []
    flags = [str(entry.get("value", "")) for entry in (cache or {}).get("entries", []) if entry.get("name") in FLAGS]
    if flags:
        counted = all(COVERAGE in each.split() for each in flags)
        options.append(Option(COVERAGE, "core", "boolean", counted, (), "Count the lines the tests run: editors then show them"))
    for entry in (cache or {}).get("entries", []):
        kind = entry.get("type")
        if kind in _HIDDEN:
            continue
        said = {item["name"]: item["value"] for item in entry.get("properties", [])}
        name, value = str(entry["name"]), str(entry.get("value", ""))
        choices = _choices(name, value, said.get("STRINGS", ""))
        section = "advanced" if said.get("ADVANCED") == "1" else "core" if name.startswith("CMAKE_") else "user"
        options.append(
            Option(name, section, "boolean" if kind == "BOOL" else "combo" if choices else "string",
                   _is_on(value) if kind == "BOOL" else value, choices, said.get("HELPSTRING", ""))
        )
    return options


def _choices(name: str, value: str, strings: str) -> tuple[str, ...]:
    """What the project says the option takes; CMake's build types, unless the project made one of its own."""
    if strings:
        return tuple(strings.split(";"))
    return _BUILD_TYPES if name == "CMAKE_BUILD_TYPE" and value in ("", *_BUILD_TYPES) else ()


def _is_on(value: str) -> bool:
    return value.upper() in ("ON", "YES", "TRUE", "Y") or (value.isdigit() and int(value) != 0)


def _tests(said: object, places: _Places) -> list[Test]:
    if not isinstance(said, dict):
        return []
    graph = said.get("backtraceGraph", {})

    def place(node: object) -> tuple[str, int]:
        """The add_test() call, 0-based; ("", 0) outside the project (gtest_discover_tests)."""
        found = _place(graph, node, places)
        path = shown_path(found[0], places.root) if found else ""
        return (path, found[1]) if path and not pathlib.PurePath(path).is_absolute() else ("", 0)

    return [
        Test(
            str(test["name"]), _labels(test), *place(test.get("backtrace")),
            command=tuple(map(str, test.get("command", []))),
            folder=str(_property(test, "WORKING_DIRECTORY") or ""),
            environment=tuple((name, value) for name, _, value in (str(each).partition("=") for each in _property(test, "ENVIRONMENT") or [])),
            brings_others=bool(_property(test, "FIXTURES_REQUIRED")),
        )
        for test in said.get("tests", [])
    ]


def _property(test: dict, name: str) -> object:
    return next((item.get("value") for item in test.get("properties", []) if item.get("name") == name), None)


def _labels(test: dict) -> tuple[str, ...]:
    found = _property(test, "LABELS")
    return tuple(found) if isinstance(found, list) else ()


def _results(text: str | None) -> list[TestResult]:
    """A JUnit file as ctest writes it."""
    suite = _parsed(text)
    if suite is None:
        return []
    started = _seconds(suite.get("timestamp", ""))
    return [dataclasses.replace(_result(case), started=started) for case in suite.iter("testcase")]


def answer_of_test(text: str | None, name: str) -> bool | None:
    """What ctest's report says of the test `name`: status "run" passed, "fail" failed, any other (`notrun`, `disabled`) tells
    nothing. A broken file tells nothing either, and never raises."""
    suite = _parsed(text)
    if suite is None:
        return None
    said = [case.get("status") for case in suite.iter("testcase") if case.get("name") == name]
    if "fail" in said:
        return False
    return True if "run" in said else None


def _parsed(text: str | None) -> ElementTree.Element | None:
    """The file's XML; None when it is missing or half written."""
    if not text:
        return None
    try:
        return ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return None


def _seconds(timestamp: str) -> float:
    """ctest writes the clock's time, without its zone."""
    try:
        return datetime.datetime.fromisoformat(timestamp).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0.0


def _result(case: ElementTree.Element) -> TestResult:
    failure = case.find("failure")
    why = failure.get("message", "") if failure is not None else ""
    result = "TIMEOUT" if "timeout" in why.lower() else _RESULTS.get(case.get("status", ""), "FAIL")
    said = (case.findtext("system-out") or "").strip() if result in ("FAIL", "TIMEOUT") else ""
    return TestResult(case.get("name", ""), result, float(case.get("time") or 0.0), shortened(said, MAX_OUTPUT_CHARS))
