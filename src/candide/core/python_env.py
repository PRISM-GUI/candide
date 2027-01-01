"""A project's Python environment: what the project says it needs, and the commands that make one.

With uv when it is there (Candide's own, in a bundle), else with `python -m venv` and pip."""

from __future__ import annotations

import functools
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name

from candide.core import poetry, programs, python_workspace, tools
from candide.core.files import as_document, read_regular, when_not_read
from candide.core.python_choice import folder_of, is_conda
from candide.core.python_setup import extras_in_setup

FOLDER = ".venv"
_BEFORE = ".venv-before"  # the one being replaced
_INCOMPLETE = "candide-incomplete"
_LOGGER = logging.getLogger(__name__)
PIP = ("-I", "-m", "pip")  # isolated: a pip.py in the project's folder is not the one that runs
_MOST_BYTES = 1_000_000
_NAME = re.compile(r"[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?")  # of an extra or a group: never an option of the command
_LISTED = re.compile(r"^\s*-(?:V:)?(?:[\w.]+[/\\])?(\d+\.\d+t?)(?:-\w+)?\s+(?:\*\s+)?(\S.*?)\s*$", re.MULTILINE)  # " -V:3.13 *        C:\\Python313\\python.exe", " -3.9-64 ..."
_VERSION = re.compile(r"\d+(\.\d+){0,2}t?")
_ITSELF = re.compile(r"(?:(?:-e|--editable)[ =]\s*)?\.(?:\[[^\]]*\])?\s*(?:#.*)?$")
_FOR_WORK = ("dev", "development", "local", "test", "tests", "testing")
_RUNTIME = re.compile(r"python-3\.(\d{1,2})(?:\.\d+)?")  # as Heroku names it
_CONDAS = re.compile(r"^[ \t]*-[ \t]*[\"']?python[ \t]*={1,2}[ \t]*3\.(\d{1,2})(?:\.[\d*]+)?[\"']?[ \t]*(?:#.*)?$", re.MULTILINE)
_MOST_CONDA = 100_000
_MOST_RUNTIME, _OLDEST = 1000, 8  # uv has none older than 3.8
_NEWEST, _USUAL = 14, 10  # the Pythons most computers have are between these
_REQUIREMENTS = "requirements"  # the folder many a web site has them in
_OF_TESTS = ("test/", "tests/")  # and those where some keep what their tests need
# Building one of these compiles the project's C, C++ or Rust: not done without being asked.
_COMPILES = ("mesonpy", "scikit_build_core", "maturin", "setuptools_rust", "sipbuild", "pybind11")
_REBUILDS = "mesonpy"
_BUILD_FOLDERS = ("mesonpy", "scikit_build_core")  # their projects are built by Meson or CMake alone too
_REQUIREMENT = re.compile(r"[A-Za-z0-9][^\n]*")  # never an option of the command
_UV_PLACES = ("~/.local/bin", "~/.cargo/bin", "/opt/homebrew/bin", "/usr/local/bin")  # a Mac's Dock gives a short PATH


@dataclass(frozen=True)
class PythonProject:
    by_uv: bool = False  # uv keeps its environment: it has a uv.lock, or asks for one
    package: bool = False  # it can be installed
    declared: bool = False  # its pyproject.toml has a [project] table, of its own or as Poetry's says
    by_poetry: bool = False  # the file itself has no [project] table: [tool.poetry] says what it needs
    # One of Poetry's groups cannot be asked with `--group`: pip and uv read [dependency-groups], which it is not in.
    poetry_groups: tuple[str, ...] = ()
    indexes: tuple[str, ...] = ()  # pip's options for those that Poetry names, which uv does not read
    pinned: tuple[poetry.Pinned, ...] = ()  # the needs that only the index they name may give
    refusal: str = ""  # why nothing can be installed of what it asks for
    compiles: bool = False
    builders: tuple[str, ...] = ()  # what Meson or CMake needs to build it, in its folder too: a generator of bindings say
    # One of Meson's, installed editable, is built again when it is imported: what builds it must stay in its environment.
    # https://mesonbuild.com/meson-python/how-to-guides/editable-installs.html
    rebuilds: bool = False
    name: str = ""
    extras: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    files: tuple[str, ...] = ()  # requirements files; beside a [project] table, requirements.txt only when it is what one works on the project with, nor those uv does not read
    with_pytest: tuple[str, ...] = ()  # the extras and groups that name it

    workspace: bool = False  # its folder has several packages that go together
    parts: tuple[str, ...] = ()  # the folders of packages that are side by side, in one that says nothing: each can be installed

    @property
    def installs(self) -> bool:
        """Whether something of its own can be installed."""
        return self.package or self.workspace

    @property
    def choices(self) -> tuple[str, ...]:
        """What can be installed beside the project's own dependencies."""
        return tuple(dict.fromkeys([*self.extras, *self.groups, *self.files, *self.parts]))

    @property
    def suggested(self) -> tuple[str, ...]:
        def for_work(name: str) -> bool:
            stem = name.removesuffix(".txt").replace(f"/{_REQUIREMENTS}-", "/").removeprefix(_REQUIREMENTS).removesuffix(_REQUIREMENTS).strip("-_./")
            return stem.lower() in _FOR_WORK or name == "requirements.txt" or (name.startswith(_OF_TESTS) and stem.partition("/")[2].lower() in _FOR_WORK)

        named = set(filter(for_work, self.choices))
        if self.declared and named.difference(self.files):  # its pyproject.toml has them already
            named.difference_update(self.files)
        tested = {*named, *self.with_pytest[:1]} if named.isdisjoint(self.with_pytest) else named
        return tuple(name for name in self.choices if name in tested)


def read_project(root: pathlib.Path) -> PythonProject | None:
    """None for a folder that is not a Python project: a pyproject.toml that only configures tools makes none."""
    return _read_project(root, _written_at(root), _written_at(root / "pyproject.toml"), *(_written_at(root / name) for name in ("setup.py", "setup.cfg", "requirements.txt", _REQUIREMENTS, "test", "tests")))


def python_named(root: pathlib.Path) -> str:
    """The Python of a `runtime.txt`, with which a web host runs the project, of conda's `environment.yml`, or the newest
    that a project of Poetry takes: "3.12"; "" when uv reads it itself, or any does."""
    if (root / ".python-version").is_file():
        return ""
    if poetry.by_poetry(_raw_project(root)):
        taken = [minor for minor in range(_NEWEST, _OLDEST - 1, -1) if takes(root, f"3.{minor}")]
        any_does = taken[: _NEWEST - _USUAL + 1] == [*range(_NEWEST, _USUAL - 1, -1)]
        return f"3.{taken[0]}" if taken and not any_does else ""
    if "requires-python" in (pyproject_of(root).get("project") or ()):
        return ""
    named = _RUNTIME.fullmatch(_start_of(root / "runtime.txt", _MOST_RUNTIME).strip())
    named = named or next(filter(None, (_CONDAS.search(_start_of(root / file, _MOST_CONDA)) for file in ("environment.yml", "environment.yaml"))), None)
    return f"3.{named[1]}" if named and int(named[1]) >= _OLDEST else ""


def takes(root: pathlib.Path, python: str) -> bool:
    """Whether the `requires-python` of the project allows this Python, "3.14"; one that cannot be read does."""
    table = pyproject_of(root).get("project")
    said = table.get("requires-python") if isinstance(table, dict) else None
    try:
        return not isinstance(said, str) or SpecifierSet(said).contains(f"{python}.99")
    except InvalidSpecifier:
        return True


def can_be_installed(python: str) -> bool:
    """Whether uv has it: "3.7" is too old."""
    return int(python.removeprefix("3.")) >= _OLDEST


def _start_of(path: pathlib.Path, most: int) -> str:
    try:
        return as_document(read_regular(path, most, allow_symlink=False).decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return ""


def _written_at(path: pathlib.Path) -> tuple[int, int, int] | None:
    try:
        now = path.lstat()
    except OSError:
        return None
    return now.st_mtime_ns, now.st_size, now.st_ino


def _asks_for_uv(raw: dict) -> bool:
    """`managed = true` is what uv does by itself: who writes it wants uv, and its uv.lock."""
    tool = raw.get("tool")
    uv = tool.get("uv") if isinstance(tool, dict) else None
    return isinstance(uv, dict) and uv.get("managed") is True


@functools.lru_cache(maxsize=16)
def _read_project(root: pathlib.Path, _folder: object, *_said: object) -> PythonProject | None:
    """Kept until a file comes, goes or changes: several parts of the window ask, each time any file of the project changes."""
    said = pyproject_of(root)
    raw = _raw_project(root)
    table, setup = said.get("project"), (root / "setup.py").is_file()
    files = _requirements_files(root)
    workspace = python_workspace.is_workspace(said)
    if not isinstance(table, dict) and not setup and all(name.startswith(_OF_TESTS) for name in files) and not workspace:
        return None
    declared = isinstance(table, dict)
    poetry_groups = _poetry_groups(said, raw)
    known_to_uv = (isinstance(raw.get("project"), dict) or workspace) and not poetry_groups  # what only Poetry says, uv does not read
    by_uv = known_to_uv and ((root / "uv.lock").is_file() or _asks_for_uv(raw))
    by_poetry = poetry.by_poetry(raw)
    system = said.get("build-system")
    backend = str(system.get("build-backend", "")) if isinstance(system, dict) else ""
    extras, groups = (table.get("optional-dependencies") if declared else extras_in_setup(root)), said.get("dependency-groups")
    builders = _builders(system.get("requires"), backend == _REBUILDS) if backend.startswith(_BUILD_FOLDERS) else ()
    if _taken_elsewhere(root, builders):  # uv follows these sources only when it builds the project by itself
        builders = ()
    return PythonProject(
        by_uv=by_uv,
        package=poetry.is_package(root, raw) if by_poetry else setup or (bool(backend) and not poetry.is_none(raw)),
        declared=declared,
        by_poetry=by_poetry,
        poetry_groups=poetry_groups,
        indexes=() if by_uv else tuple(part for option in poetry.sources(raw) for part in option.split(" ", 1)),
        pinned=() if by_uv else poetry.pinned(raw),
        refusal="" if by_uv else poetry.refusal(raw),
        compiles=any(each.startswith(_COMPILES) for each in (backend, *_backends_below(root, said))),
        builders=builders,
        rebuilds=backend == _REBUILDS and bool(builders),
        name=_name(table) if declared else "",
        extras=_names(extras),
        groups=_names(groups),
        with_pytest=tuple(name for table in (extras, groups) for name in _names(table) if _has_pytest(table, name)),
        files=() if by_uv else tuple(name for name in files if name != "requirements.txt" or _is_for_work(root / name)) if declared else files,
        workspace=workspace,
    )


def _poetry_groups(said: dict, raw: dict) -> tuple[str, ...]:
    """The groups that only `[tool.poetry]` keeps: `--group` cannot ask them, their needs have to be given."""
    own, groups = raw.get("dependency-groups"), said.get("dependency-groups")
    return tuple(name for name in (groups if isinstance(groups, dict) else ()) if name not in (own if isinstance(own, dict) else ()))


def _requirements_files(root: pathlib.Path) -> tuple[str, ...]:
    inside = {_REQUIREMENTS: "*.txt", "test": "requirements*.txt", "tests": "requirements*.txt"}
    beside = {*root.glob("requirements*.txt"), *root.glob("*[-_]requirements.txt")}
    beside.update(path for folder, pattern in inside.items() if not (root / folder).is_symlink() for path in (root / folder).glob(pattern))
    return tuple(sorted(path.relative_to(root).as_posix() for path in beside if path.is_file() and _NAME.fullmatch(path.name)))


def _is_for_work(file: pathlib.Path) -> bool:
    """Whether it installs the project itself, or what tests it: others say again what the [project] table does."""
    try:
        lines = read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return False
    return any(_ITSELF.match(line) or (found := _NAME.match(line)) and _plain_name(found[0]) == "pytest" for line in lines)


def _backends_below(root: pathlib.Path, said: dict) -> list[str]:
    """What builds the packages of its workspace."""
    return [str(pyproject_of(root / folder)["build-system"]["build-backend"]) for folder in python_workspace.members(root, said, pyproject_of)]


def _builders(requires: object, with_ninja: bool) -> tuple[str, ...]:
    said = [str(each) for each in requires] if isinstance(requires, list) else []
    return (*filter(_REQUIREMENT.fullmatch, said), *(["ninja"] if with_ninja and shutil.which("ninja") is None else []))


def _taken_elsewhere(root: pathlib.Path, builders: tuple[str, ...]) -> bool:
    """Whether [tool.uv.sources], here or in a folder above, says where one of `builders` comes from: PyPI may have another of its name."""
    named = {_plain_name(match[0]) for each in builders if (match := _NAME.match(each))}
    return bool(named) and any(named.intersection(map(_plain_name, _uv_sources(folder))) for folder in (root, *root.parents))


def _plain_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _uv_sources(folder: pathlib.Path) -> dict:
    said: object = pyproject_of(folder)
    for part in ("tool", "uv", "sources"):
        said = said.get(part) if isinstance(said, dict) else None
    return said if isinstance(said, dict) else {}


def _name(table: dict) -> str:
    name = str(table.get("name", ""))
    return name if _NAME.fullmatch(name) else ""


def pyproject_of(root: pathlib.Path) -> dict:
    """Its pyproject.toml, with what Poetry keeps in `[tool.poetry]` in the standard places."""
    return poetry.standard(_raw_project(root))


def _raw_project(root: pathlib.Path) -> dict:
    """Its pyproject.toml as it is written, `[tool.poetry]` where Poetry put it."""
    try:
        return tomllib.loads(read_regular(root / "pyproject.toml", _MOST_BYTES, allow_symlink=False).decode())
    except (OSError, ValueError):
        return {}


def _names(table: object) -> tuple[str, ...]:
    return tuple(name for name in table if _NAME.fullmatch(name)) if isinstance(table, dict) else ()


def _has_pytest(table: dict, name: str) -> bool:
    """Whether this extra or group asks for pytest, itself or by a group it includes (PEP 735)."""
    seen, left = set(), [name]
    while left:  # each group once: anyone may have written the file
        if (group := left.pop()) in seen or not isinstance(needs := table.get(group), list):
            continue
        seen.add(group)
        if any(isinstance(need, str) and (match := _NAME.match(need)) and _plain_name(match[0]) == "pytest" for need in needs):
            return True
        left += [str(need.get("include-group", "")) for need in needs if isinstance(need, dict)]
    return False


def names_its_needs(script: pathlib.Path) -> bool:
    """Whether it says which packages it runs with (PEP 723, `# /// script`): uv makes an environment for it alone."""
    try:
        lines = read_regular(script, _MOST_BYTES, allow_symlink=True).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return False
    inside = False
    for line in map(str.rstrip, lines):
        if inside and line == "# ///":
            return True
        inside = line == "# /// script" or (inside and (line == "#" or line.startswith("# ")))
    return False


def uv_program() -> str | None:
    """Candide's own is there once a project asked for a newer one than the computer's."""
    if not os.environ.get("CANDIDE_UV") and tools.has("uv"):
        return str(tools.executable("uv"))
    places = os.pathsep.join(os.path.expanduser(place) for place in _UV_PLACES)
    return os.environ.get("CANDIDE_UV") or shutil.which("uv") or shutil.which("uv", path=places)


def creation(
    root: pathlib.Path, project: PythonProject, *, uv: str | None, version: str = "", with_: tuple[str, ...] = (), itself: bool = True,
    keep: bool = False, most: int = 0, system: str = "",
) -> list[list[str]]:
    """The commands that make the environment, run from the project's folder. `keep`: what was added to it by hand stays. `most`: files compiled at once; 0: as
    the program that builds chooses. `system`: the Python of the system, whose packages the environment then sees.
    ValueError for what cannot be asked."""
    if unknown := [name for name in with_ if name not in project.choices]:
        raise ValueError(f"the project has no {unknown[0]!r}: it has {', '.join(project.choices) or 'nothing to choose'}")
    if version and not _VERSION.fullmatch(version):
        raise ValueError(f"{version!r} is not a Python version: 3.13, say")
    if version and system:
        raise ValueError("the environment is made with the Python of the system, or with a version of its own: not both")
    folder = root / FOLDER
    if folder.is_symlink() or (folder.exists() and not (folder / "pyvenv.cfg").is_file()):
        raise ValueError(f"{FOLDER} is there, and is no environment Candide can replace")
    extras = [name for name in with_ if name in project.extras]
    groups = [name for name in with_ if name in project.groups and name not in project.extras]
    files = [name for name in with_ if name in project.files]
    chosen = [name for name in with_ if name in project.parts]
    parts = [each for name in python_workspace.with_those_needed(root, project.parts, chosen, pyproject_of) for each in _part(root, name)] if chosen else []
    if project.refusal:
        raise ValueError(project.refusal)
    for each in python_workspace.members(root, pyproject_of(root), pyproject_of) if project.workspace and not project.by_uv else ():
        _without_an_index_of_its_own(each, read_project(root / each) or PythonProject())
    if uv is None:
        return _with_pip(root, project, version, extras, groups, files, itself, most, parts, system)
    groups, kept = _asked_groups(project, groups)
    python, of_the_system = (["--python", version] if version else []), ["--python", system] if system else []
    first = _seeing_the_system(uv, folder, system, keep)
    if project.by_uv:
        chosen = [*(of_the_system or python), *(["--all-packages"] if project.workspace else []), *_each("--extra", extras), *_each("--group", groups)]
        alone = [uv, "sync", *(["--inexact"] if keep else []), *chosen, "--no-install-workspace" if project.workspace else "--no-install-project"]
        builders = [[uv, "pip", "install", "--python", FOLDER, *project.builders]] if project.builders else []
        if not itself:
            return [*first, alone, *builders]
        if not project.builders:
            return [*first, [uv, "sync", *(["--inexact"] if keep else []), *chosen]]
        return [*first, alone, *builders, [uv, "sync", "--inexact", *chosen, *_not_apart(project, uv, most)]]
    made = first if system else [[uv, "venv", *(["--clear"] if folder.exists() else []), *python, FOLDER]]
    members = python_workspace.members(root, pyproject_of(root), pyproject_of) if project.workspace else ()
    if itself and project.package:
        wanted = [*_not_apart(project, uv, most), *_editable(extras), *_each("-e", members), *_each("--group", groups)]
    elif itself and members and not project.by_poetry:
        wanted = [*(["-r", "pyproject.toml", *_each("--extra", extras)] if project.declared else []), *_each("-e", members), *_each("--group", groups)]
    elif project.by_poetry:  # its dependencies, and those of its extras: pip reads no [project] table of the file
        wanted = [*_own_needs(root, extras), *_each("-e", members if itself else ()), *_each("--group", groups)]
    elif project.declared:
        wanted = ["-r", "pyproject.toml", *_each("-r", [f"{folder}/pyproject.toml" for folder in members]), *_each("--extra", extras), *_each("--group", groups)]
    else:
        wanted = _each("--group", groups)
    wanted += [*_group_needs(root, kept), *_each("-r", files), *parts]
    install = [uv, "pip", "install", "--python", FOLDER]
    return [*made, *_from_their_index(install, project, ("", *extras, *groups, *kept)), *([*install, *project.indexes, *each] for each in (project.builders, wanted) if each)]


def _from_their_index(install: list[str], project: PythonProject, places: Iterable[str] = (), names: Iterable[str] = ()) -> list[list[str]]:
    """The commands that install the needs that name their index, before the others: they are there when those are looked
    for, and no other index is asked for them. Those of `places`, or of these `names`."""
    asked: dict[str, dict[str, None]] = {}
    for each in project.pinned:
        if each.place in places or each.name in names:
            asked.setdefault(each.index, {})[each.need] = None
    return [[*install, "--index-url", index, "--no-deps", *needs] for index, needs in asked.items()]


def _asked_groups(project: PythonProject, names: list[str]) -> tuple[list[str], list[str]]:
    """The groups that `--group` can ask, and those only Poetry keeps, whose needs go in the command themselves."""
    kept = [name for name in names if name in project.poetry_groups]
    return [name for name in names if name not in kept], kept


def _own_needs(root: pathlib.Path, extras: Iterable[str]) -> list[str]:
    """What a project of Poetry asks for, as pip takes it: its dependencies, and those of the extras asked."""
    table = pyproject_of(root).get("project")
    table = table if isinstance(table, dict) else {}
    optional = table.get("optional-dependencies")
    optional = optional if isinstance(optional, dict) else {}
    return [need for needs in [table.get("dependencies"), *(optional.get(name) for name in extras)] for need in _needs_in(needs)]


def _group_needs(root: pathlib.Path, names: Iterable[str]) -> list[str]:
    """The needs of the groups that only Poetry keeps: `--group` cannot ask them."""
    groups = pyproject_of(root).get("dependency-groups")
    groups = groups if isinstance(groups, dict) else {}
    return [need for name in names for need in _needs_in(groups.get(name))]


def _needs_in(needs: object) -> list[str]:
    return [need for need in (needs if isinstance(needs, list) else ()) if isinstance(need, str)]


def _seeing_the_system(uv: str, folder: pathlib.Path, system: str, keep: bool) -> list[list[str]]:
    """The command that makes the environment with the Python of the system, whose packages it then sees: none without
    one, nor when what is there is kept, which sees them or not, as it was made."""
    if not system or keep:
        return []
    return [[uv, "venv", *(["--clear"] if folder.exists() else []), "--system-site-packages", "--python", system, FOLDER]]


def is_making(command: list[str]) -> bool:
    """Whether this one of the commands `creation` gives makes the environment itself: what follows installs in it."""
    return command[1:2] == ["venv"] or command[1:4] == ["-I", "-m", "venv"]


def sees_the_system(environment: pathlib.Path) -> bool:
    """Whether the environment, a folder, sees the packages of the system's own Python: what its `pyvenv.cfg` says. A
    folder without one does not."""
    try:
        lines = (environment / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    said = {key.strip().lower(): value.strip().lower() for key, _, value in (line.partition("=") for line in lines)}
    return said.get("include-system-site-packages") == "true"


def installation(python: pathlib.Path, *packages: str, uv: str | None, indexes: tuple[str, ...] = ()) -> list[str]:
    """The command that adds packages to an environment; the project's files do not change."""
    if uv is None:
        return [str(python), *PIP, "install", *indexes, *packages]
    return [uv, "pip", "install", "--python", str(python), *indexes, *packages]


def installations(python: pathlib.Path, project: PythonProject | None, *packages: str, uv: str | None) -> list[list[str]]:
    """The commands that add packages to the environment of a project, from the indexes it names. ValueError when one cannot be asked."""
    project = project or PythonProject()
    if project.refusal:
        raise ValueError(project.refusal)
    names = {canonicalize_name(re.split(r"[^\w.-]", each, maxsplit=1)[0]) for each in packages}
    return [*_from_their_index(installation(python, uv=uv), project, names=names), installation(python, *packages, uv=uv, indexes=project.indexes)]


def installing_itself(python: pathlib.Path, project: PythonProject, *, uv: str | None, most: int = 0, members: tuple[str, ...] = ()) -> list[list[str]]:
    """The commands that add the project itself to its environment, editable. `members`: the packages of its workspace."""
    builders = [installation(python, *project.builders, uv=uv, indexes=project.indexes)] if project.builders else []
    if project.refusal:
        raise ValueError(project.refusal)
    first = _from_their_index(installation(python, uv=uv), project, [""])
    own = [*(["."] if project.package else []), *members]
    return [*first, *builders, installation(python, *_not_apart(project, uv, most), *_each("-e", own), uv=uv, indexes=project.indexes)]


def _not_apart(project: PythonProject, uv: str | None, most: int) -> list[str]:
    """Built with what is in its environment, not with copies in a folder that goes away."""
    if not project.rebuilds:
        return []
    alone = uv is not None and project.name
    limit = f"compile-args=-j{most}"  # Ninja reads no variable for it
    limited = [] if most <= 0 else ["--config-settings-package", f"{project.name}:{limit}"] if alone else [f"--config-settings={limit}"]
    return [*limited, *(["--no-build-isolation-package", project.name] if alone else ["--no-build-isolation"])]


def _with_pip(root, project, version, extras, groups, files, itself, most, parts=(), system="") -> list[list[str]]:
    if "--extra-index-url" in project.indexes:
        raise ValueError("this project takes packages from several places, and pip would mix them: uv does not: https://docs.astral.sh/uv")
    python = system or (_python_named(version) if version else sys.executable)
    if project.declared and not (itself and project.package) and not project.by_poetry:
        raise ValueError("installing the dependencies alone needs uv: https://docs.astral.sh/uv")
    clear = ["--clear"] if (root / FOLDER).exists() else []
    with_itself = itself and project.package
    groups, kept = _asked_groups(project, groups)
    members = python_workspace.members(root, pyproject_of(root), pyproject_of) if itself and project.workspace else ()
    own = [*([*_not_apart(project, None, most), *_editable(extras)] if with_itself else []), *_each("-e", members)]
    if project.by_poetry and not with_itself:
        own += _own_needs(root, extras)
    wanted = [*own, *_each("--group", groups), *_group_needs(root, kept), *_each("-r", files), *parts]
    pip = [str(python_of(pathlib.Path(FOLDER))), *PIP, "install"]
    return [[python, "-I", "-m", "venv", *clear, *(["--system-site-packages"] if system else []), FOLDER], *_from_their_index(pip, project, ("", *extras, *groups, *kept)), *([*pip, *project.indexes, *each] for each in (project.builders, wanted) if each)]


def _python_named(version: str) -> str:
    """One of this computer's Pythons. Windows gives none a name with its version: there its launcher, `py`, knows them."""
    if found := programs.find(f"python{version}") or _of_the_launcher(version):
        return found
    if version == f"{sys.version_info.major}.{sys.version_info.minor}":
        return sys.executable  # as when none is asked for
    raise ValueError(f"Python {version} is not on this computer; uv gets any: https://docs.astral.sh/uv")


def _of_the_launcher(version: str) -> str:
    """Of those it lists: asked to start one that is not there, a newer launcher installs it."""
    launcher = programs.find("py") if os.name == "nt" else None
    if launcher is None:
        return ""
    try:
        done = subprocess.run([launcher, "-0p"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return dict(reversed(_LISTED.findall(done.stdout))).get(version, "")


def _without_an_index_of_its_own(folder: str, project: PythonProject) -> None:
    """One command has one list of indexes: what only its own has would be taken from the others."""
    if project.indexes or project.pinned or project.refusal:
        raise ValueError(f"{folder} takes packages from an index of its own: open that folder to make its environment")


def _part(root: pathlib.Path, folder: str) -> list[str]:
    """What installs one of the packages that are side by side, with what its own tests need."""
    project = read_project(root / folder) or PythonProject()
    _without_an_index_of_its_own(folder, project)
    extras = [name for name in project.suggested if name in project.extras]
    if project.by_poetry and not project.package:
        return [*_own_needs(root / folder, extras), *_group_needs(root / folder, [name for name in project.suggested if name in project.groups])]
    groups, kept = _asked_groups(project, [name for name in project.suggested if name in project.groups and name not in extras])
    return ["-e", f"{folder}[{','.join(extras)}]" if extras else folder, *_each("--group", [f"{folder}/pyproject.toml:{name}" for name in groups]), *_group_needs(root / folder, kept)]


def _editable(extras: list[str]) -> list[str]:
    return ["-e", f".[{','.join(extras)}]" if extras else "."]


def _each(option: str, names: Iterable[str]) -> list[str]:
    return [part for name in names for part in (option, name)]


def python_of(environment: pathlib.Path) -> pathlib.Path:
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


class Replacing:
    """The environment that is made again: set aside, and put back when the new one is not finished. It works in
    its own place only, so it is the old one that moves."""

    def __init__(self, root: pathlib.Path):
        self._folder, self._before = root / FOLDER, root / _BEFORE
        self.set_aside = False

    def __enter__(self) -> Replacing:
        if self._folder.exists():
            shutil.rmtree(self._before, ignore_errors=True)
            try:
                self._folder.rename(self._before)
                self.set_aside = True
            except OSError:  # Windows: a program runs from it. The new one is made over it.
                _LOGGER.info("the environment is in use, and is not kept", exc_info=True)
        return self

    def finished(self) -> None:
        self.set_aside = False
        shutil.rmtree(self._before, ignore_errors=True)

    def __exit__(self, *_error) -> None:
        if self.set_aside:
            shutil.rmtree(self._folder, ignore_errors=True)
            when_not_read(lambda: self._before.rename(self._folder))


def mark_incomplete(folder: pathlib.Path) -> None:
    if (folder / "pyvenv.cfg").is_file():
        (folder / _INCOMPLETE).touch()


def is_incomplete(folder: pathlib.Path) -> bool:
    """Not all its packages were installed, and none was since, by any program."""
    marked = _changed(folder / _INCOMPLETE)
    return marked > 0 and installed_at(folder) <= marked


def installed_at(folder: pathlib.Path) -> float:
    """When a package last came or went in this environment."""
    packages = [*folder.glob("lib/python*/site-packages"), *folder.glob("Lib/site-packages")]
    return max(map(_changed, packages), default=0.0)


def _changed(path: pathlib.Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def is_of(version: str, minor: str) -> bool:
    """3.14.2 is of 3.14."""
    return version.split(".")[:2] == minor.split(".")


def version_of(python: pathlib.Path) -> str:
    """What the environment's own file says ("3.14.2"); "" when it does not, or for a Python in none."""
    folder = folder_of(python)
    if is_conda(folder):
        said = (re.fullmatch(r"python-(\d[\d.]*)-.*\.json", path.name) for path in (folder / "conda-meta").glob("python-*.json"))
        return next((found[1] for found in said if found), "")
    try:
        lines = (folder / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    said = {key.strip(): value.strip() for key, _, value in (line.partition("=") for line in lines)}
    return said.get("version_info") or said.get("version", "")
