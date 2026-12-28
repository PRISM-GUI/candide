"""What a package.json says: the scripts of the project, what it needs, and which package manager it is for; and those of the
packages in the folders below."""

from __future__ import annotations

import json
import pathlib
import re
import shlex
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase

from candide.core.npm import a_later_yarn
from candide.core.trust import Trust
from candide.core.workspace import is_vendored
from candide.plugins.below import may_have_one

FILE, PNPM = "package.json", "pnpm-workspace.yaml"
LOCKS = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun",
}
_WITHOUT_NODE_MODULES = (".pnp.cjs", ".pnp.js")  # Yarn's other way
_A_MANAGER = re.compile(r"[a-z][a-z0-9-]{1,30}")
_A_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]{1,32})?")  # it ends in npm's command line: a version, nothing else
_CALLS_SCRIPT = re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?P<name>[\w:.-]+)$")
_NEXT_COMMAND = re.compile(r"&&|\|\||;|\|")
_VARIABLE = re.compile(r"^\w+=")
_USED = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
_STARTERS = {"npx", "cross-env", "bunx", "dotenv", "nyc", "c8", "--"}
_TAKE_OPTIONS = {"npx", "bunx", "nyc", "c8"}  # they start what they run, after options of their own
_WITH_VALUE = {"-r", "--reporter", "-x", "--exclude", "-n", "--include", "-e", "--extension", "-t", "--temp-dir", "-o", "--report-dir", "--reports-dir", "--cwd", "-i", "--require", "-p", "--package"}
_MOST_CALLS = 5
_MOST_PARTS = 8  # of a workspace's pattern
_MOST_CHOICES = 2  # {a,b} in one
_MOST_WORDS = 20  # in each: the project's own file must not make millions of names
_CHOICE = re.compile(r"\{([^{}]{1,500})\}")
_FOR_OTHERS = {"--workspaces", "--workspace", "-ws", "-w", "-r", "--recursive", "--filter", "-F", "workspaces", "workspace"}  # of a package manager
_RUNS_OTHERS = {"turbo", "nx", "lerna"}
_NO_TESTS = "no test specified"  # what `npm init` writes
_STARTS_TESTS = re.compile(r"(?:\S*/)?(?:(?:vitest|jest|mocha)(?= |$)|react-scripts test\b|(?:node|tsx) (?:.* )?--test\b)")
_OF_ITS_TESTS = {"test", "tests", "unit", "vitest", "jest", "mocha"}
_NOT_ALL = {"watch", "e2e", "browser", "cov", "coverage", "debug", "ui", "types", "update", "integration", "bench", "compile", "smoke"}
_PNPM_PATTERN = re.compile(r"^\s*-\s*[\"']?(?P<pattern>[^\s\"'#]+)")


@dataclass(frozen=True)
class NodeProject:
    name: str = ""
    scripts: tuple[tuple[str, str, int], ...] = ()  # (name, command, its line from 0)
    needs_packages: bool = False
    manager: str = "npm"
    manager_version: str = ""  # the one package.json asks for: "" when it names none
    folder: str = ""  # from the opened one; "": that one
    home: str = ""  # the folder its packages are installed from: that of the workspace it is in

    def command_of(self, name: str) -> str:
        return next((command for script, command, _line in self.scripts if script == name), "")

    @property
    def file(self) -> str:
        return f"{self.folder}/{FILE}" if self.folder else FILE

    @property
    def manager_named(self) -> str:
        """`yarn 4.6.0`, of the one Candide installs a version of its own for."""
        return f"{self.manager} {self.manager_version}" if a_later_yarn(self.manager, self.manager_version) else self.manager

    def shown(self, script: str) -> str:
        """The name of a script among those of every package."""
        return f"{self.folder}: {script}" if self.folder else script

    def path_inside(self, path: str) -> str:
        return path[len(self.folder) + 1 :] if self.folder else path

    @property
    def has_tests(self) -> bool:
        return bool(self.test_script)

    @property
    def test_script(self) -> str:
        """`test`, or the one of its unit tests: when there is no `test`, as in what create-vue makes, or it starts several things at once."""
        there = self.command_of("test") and _NO_TESTS not in self.command_of("test")
        if there and _starts_tests(self, "test"):
            return "test"
        named = (name for name, _command, _line in self.scripts if _names_tests(name) and _starts_tests(self, name))
        return min(named, key=len, default="test" if there else "")

    def line_of(self, name: str) -> int:
        return next((line for script, _command, line in self.scripts if script == name), 0)


def project_of(text: str, files: Collection[str]) -> NodeProject:
    """`files`: the names in the project's folder."""
    said = _object(json.loads(text))
    scripts = {name: command for name, command in _object(said.get("scripts")).items() if isinstance(command, str)}
    needs = any(_object(said.get(kind)) for kind in ("dependencies", "devDependencies"))
    return NodeProject(
        str(said.get("name", "")), tuple((name, command, _line_of(text, name)) for name, command in scripts.items()), needs,
        _manager(said, files), _manager_version(said),
    )


def lacks_packages(project: NodeProject, root: pathlib.Path) -> bool:
    """Those of a workspace may all be beside its lock file."""
    places = [root / folder for folder in folders_up(project.folder) if folder.startswith(project.home)]
    return project.needs_packages and not any((place / name).exists() for place in places for name in ("node_modules", *_WITHOUT_NODE_MODULES))


def folders_up(folder: str) -> list[str]:
    """It and those above, to the opened one."""
    parts = folder.split("/") if folder else []
    return ["/".join(parts[:many]) for many in range(len(parts), -1, -1)]


def runs_the_tests_of_others(project: NodeProject) -> bool:
    """Whether its `test` only has other packages run theirs."""
    program, *options = words_run(project, project.test_script) or [""]
    if program == "cd":  # `cd client && npm test && cd ..`
        return True
    return program in _RUNS_OTHERS or (program in LOCKS.values() and any(word.partition("=")[0] in _FOR_OTHERS for word in options))


def with_tests(packages: Iterable[NodeProject]) -> list[NodeProject]:
    """Those that have tests of their own; one that has the others run theirs, when there is nothing else."""
    tested = [package for package in packages if package.has_tests]
    return [package for package in tested if not runs_the_tests_of_others(package)] or tested


def packages_in(root: pathlib.Path, files: Iterable[str], read: Callable[[pathlib.Path], str | None]) -> list[NodeProject]:
    """The package of `root` first, and those below: the ones its workspace names, and those not far down."""
    there = {path for path in files if pathlib.PurePosixPath(path).name in (FILE, *LOCKS)}
    named = _workspace(read(root / FILE), read(root / PNPM))
    folders = sorted(path[: -len(FILE)].rstrip("/") for path in there if pathlib.PurePosixPath(path).name == FILE)
    first = _package(root, "", False, there, read) if "" in folders else None
    apart = Trust().needs_its_own(root)
    below = [folder for folder in folders if folder and not apart(folder) and (named(folder) or may_have_one(folder)) and not is_vendored(f"{folder}/")]
    return [*([first] if first else []), *filter(None, (_package_below(root, folder, named(folder), there, read, first) for folder in below))]


def _package_below(root: pathlib.Path, folder: str, of_workspace: bool, files: Collection[str], read, first: NodeProject | None) -> NodeProject | None:
    if not (root / folder / FILE).resolve().is_relative_to(root):
        return None
    try:
        project = _package(root, folder, of_workspace, files, read)
    except (ValueError, RecursionError):  # that one is being written: the others are there
        return None
    return replace(project, **_of_the_workspace(project, first)) if first and of_workspace and not _locks(project.home, files) else project


def _of_the_workspace(project: NodeProject, first: NodeProject) -> dict:
    """One manager installs all of a workspace's packages, the root's own, unless a package asks for a version of its own."""
    return {} if project.manager_version else {"manager": first.manager, "manager_version": first.manager_version}


def _package(root: pathlib.Path, folder: str, of_workspace: bool, files: Collection[str], read) -> NodeProject:
    locked = next((up for up in folders_up(folder) if _locks(up, files)), "")
    project = project_of(read(root / folder / FILE) or "{}", _locks(locked, files))
    return replace(project, folder=folder, home=locked if of_workspace else folder)


def _locks(folder: str, files: Collection[str]) -> list[str]:
    return [lock for lock in LOCKS if (f"{folder}/{lock}" if folder else lock) in files]


def _workspace(manifest: str | None, pnpm: str | None) -> Callable[[str], bool]:
    """Whether a folder is one that the project's workspace names."""
    said = _object(json.loads(manifest)).get("workspaces") if manifest else None
    patterns = _object(said).get("packages", []) if isinstance(said, dict) else said
    patterns = [pattern for pattern in patterns if isinstance(pattern, str)] if isinstance(patterns, list) else []
    patterns += _pnpm_patterns(pnpm or "")
    patterns = [one for each in patterns for one in alternatives(each)]
    yes, no = ([each.removeprefix("!") for each in patterns if each.startswith("!") is excluded] for excluded in (False, True))
    return lambda folder: any(_is_named(folder, each) for each in yes) and not any(_is_named(folder, each) for each in no)


def alternatives(pattern: str, deeper: int = _MOST_CHOICES) -> list[str]:
    """"{apps,libs}/*" is "apps/*" and "libs/*"."""
    choice = _CHOICE.search(pattern)
    if choice is None:
        return [pattern]
    before, after = pattern[: choice.start()], pattern[choice.end() :]
    return [one for word in choice[1].split(",")[:_MOST_WORDS] for one in alternatives(f"{before}{word}{after}", deeper - 1)] if deeper else []


def _is_named(folder: str, pattern: str) -> bool:
    # simplify: *, ** and {a,b} only; the rest of what npm takes, "+(a|b)", would need its own matcher.
    parts = pattern.removeprefix("./").strip("/").split("/")
    return len(parts) <= _MOST_PARTS and _parts_match(folder.split("/"), parts)


def _parts_match(parts: list[str], pattern: list[str]) -> bool:
    if not pattern:
        return not parts
    if pattern[0] == "**":
        return any(_parts_match(parts[many:], pattern[1:]) for many in range(len(parts) + 1))
    return bool(parts) and fnmatchcase(parts[0], pattern[0]) and _parts_match(parts[1:], pattern[1:])


def _pnpm_patterns(text: str) -> list[str]:
    """simplify: a list with one item a line, as pnpm writes it; a YAML reader would take any."""
    _, _, after = text.partition("packages:")
    found = []
    for line in after.splitlines()[1:]:
        if match := _PNPM_PATTERN.match(line):
            found.append(match["pattern"])
        elif line.strip() and not line.lstrip().startswith("#"):
            break
    return found


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _manager(said: dict, files: Collection[str]) -> str:
    """The one that package.json names, even one that Candide does not know: the others refuse such a project. Else that of the lock file,
    which may be an old one."""
    named = str(said.get("packageManager", "")).partition("@")[0]
    return named if _A_MANAGER.fullmatch(named) else next((manager for lock, manager in LOCKS.items() if lock in files), "npm")


def _manager_version(said: dict) -> str:
    """The one package.json asks for, `4.6.0` of `yarn@4.6.0`; "": it ends in npm's command line, so nothing that is not one is kept."""
    _name, _at, asked = str(said.get("packageManager", "")).partition("@")
    asked = asked.partition("+")[0]  # the hash of a build, which npm does not know
    return asked if _A_VERSION.fullmatch(asked) else ""


def _line_of(text: str, script: str) -> int:
    scripts = re.search(r'"scripts"\s*:', text)
    start = scripts.end() if scripts else 0
    found = re.compile(rf"{re.escape(json.dumps(script, ensure_ascii=False))}\s*:").search(text, start)
    return text.count("\n", 0, found.start()) if found else 0


def _names_tests(script: str) -> bool:
    words = set(re.split(r"[^a-z0-9]+", script.lower()))
    return not words.isdisjoint(_OF_ITS_TESTS) and words.isdisjoint(_NOT_ALL)


def _starts_tests(project: NodeProject, script: str) -> bool:
    """Whether it runs one of the programs whose tests are known one by one."""
    return _STARTS_TESTS.match(" ".join(words_run(project, script))) is not None


def words_run(project: NodeProject, script: str) -> list[str]:
    """The last command a script runs, through the other scripts it calls; what only starts it is left out."""
    return _begun(project, script)[1]


def variables_of(project: NodeProject, script: str, users: Mapping[str, str]) -> dict[str, str]:
    """What the last command a script runs is given before it: `NODE_OPTIONS=--experimental-vm-modules jest`, with cross-env or not.
    `users`: the variables it may use the value of."""
    given = (word.partition("=") for word in _begun(project, script)[0] if _VARIABLE.match(word))
    return {name: _USED.sub(lambda used: users.get(used[1] or used[2], ""), value) for name, _, value in given}


def _begun(project: NodeProject, script: str) -> tuple[list[str], list[str]]:
    """The last command a script runs, through the other scripts it calls: the words that only start it, and it."""
    said = project.command_of(script)
    for _call in range(_MOST_CALLS):
        last = _NEXT_COMMAND.split(said)[-1].strip()
        called = _CALLS_SCRIPT.match(last)
        name = {"t": "test"}.get(called["name"], called["name"]) if called else ""
        if not (following := project.command_of(name)) or following == said:
            return _in_two(last)
        said = following
    return [], []


def _in_two(command: str) -> tuple[list[str], list[str]]:
    try:
        words = shlex.split(command)
    except ValueError:
        return [], []
    start = _begins_at(words)
    return words[:start], words[start:]


def _begins_at(words: list[str]) -> int:
    """Where the program itself begins: behind what only starts it."""
    at, options = 0, False
    while at < len(words):
        word = words[at]
        if options and word.startswith("-") and word != "--":
            at += 2 if word in _WITH_VALUE else 1
        elif word in _STARTERS or _VARIABLE.match(word):
            options = options or word in _TAKE_OPTIONS
            at += 1
        else:
            break
    return min(at, len(words))
