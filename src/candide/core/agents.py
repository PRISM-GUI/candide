import functools
import os
import pathlib
import re
import subprocess
from collections.abc import Collection
from dataclasses import dataclass, fields
from functools import partial

from candide.core import npm, programs, tools
from candide.core.extensions import read_all

_STATUS_SECONDS = 10
_VERSION = re.compile(r"\d+(?:\.\d+)+")


@dataclass(frozen=True)
class AgentSpec:
    name: str
    title: str
    command: tuple[str, ...]
    npm: str = ""
    system_prompt: bool = False
    finds_tools: str = ""  # how its model reaches Candide's tools, for an agent that does not show them to it: told at the start
    install: str = ""  # how the user installs it, for one Candide does not install itself
    login: str = ""  # the command that logs in
    login_status: tuple[str, ...] = ()  # its own command that says so: ends with 0 when logged in
    # Where a login is kept: only that the file is there is looked at. The first whose $VARIABLE is set counts.
    credentials: tuple[str, ...] = ()
    login_variables: tuple[str, ...] = ()  # one that is set logs in as well
    # The program an adapter runs, which says the models to choose from: (its variable, the user's own program). The user's is
    # given when it is newer than the adapter's, which lags behind: a new model comes with the user's update.
    cli: tuple[str, ...] = ()
    cli_version: tuple[str, ...] = ()  # (npm package, key of its package.json): the version of the adapter's own

    @property
    def by_npm(self) -> bool:
        """Candide's own npm brings it, with the node it brings too: the user need not have its program, as `claude`."""
        return self.command[0] == "{npm-bin}"


class AgentMissing(str):
    """A message saying what to install."""


def load_agents() -> list[AgentSpec]:
    return read_agents()[0]


def read_agents() -> tuple[list[AgentSpec], list[tuple[str, str]]]:
    """And the files of the user that cannot be used, each with why."""
    specs, wrong = read_all("agents", _spec)
    return sorted(specs.values(), key=lambda spec: spec.name), wrong


def _spec(name: str, said: dict) -> AgentSpec:
    data = {"name": name, **said}
    allowed = {field.name for field in fields(AgentSpec)}
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"unknown keys: {', '.join(sorted(unknown))}")
    missing = {"name", "title", "command"} - set(data)
    if missing:
        raise ValueError(f"missing keys: {', '.join(sorted(missing))}")
    return AgentSpec(**{key: tuple(value) if isinstance(value, list) else value for key, value in data.items()})


def logged_in(spec: AgentSpec, project: pathlib.Path, run: tools.Run = subprocess.run) -> bool | None:
    """None when it cannot be known: an agent may also be set up for a model that needs no login. May run the agent's
    own program: only for a `project` the user trusts, and never one that the project brought."""
    if any(os.environ.get(name) for name in spec.login_variables):
        return True
    if spec.login_status and (program := find_program(spec.login_status[0], outside=[project])):
        return _ends_well([program, *spec.login_status[1:]], run)
    return True if _has_credentials(spec) else None


def _ends_well(argv: list[str], run: tools.Run) -> bool | None:
    """Not from the project's folder: an agent's program may do what the settings it finds there say."""
    try:
        return run(argv, cwd=pathlib.Path.home(), stdin=subprocess.DEVNULL, capture_output=True, timeout=_STATUS_SECONDS).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return None


def _has_credentials(spec: AgentSpec) -> bool:
    places = [place for each in spec.credentials if "$" not in (place := os.path.expanduser(os.path.expandvars(each)))]
    try:
        return bool(places) and os.stat(places[0]).st_size > len("{}\r\n")
    except OSError:
        return False


def _uv_tool_folders() -> list[str]:
    """Where `uv tool install` puts programs, in uv's own order."""
    data = os.environ.get("XDG_DATA_HOME")
    folders = [
        os.environ.get("UV_TOOL_BIN_DIR"),
        os.environ.get("XDG_BIN_HOME"),
        str(pathlib.Path(data).parent / "bin") if data else None,
        str(pathlib.Path.home() / ".local" / "bin"),
    ]
    return [folder for folder in folders if folder]


def find_program(name: str, outside: Collection[pathlib.Path] = ()) -> str | None:
    """On the PATH, or where uv puts tools: an app started from the macOS Dock has a short PATH. Never one in a folder
    of `outside`, the project's."""
    return programs.find(name, outside=outside) or programs.find(name, _uv_tool_folders(), outside=outside)


def resolve_command(spec: AgentSpec, which=None, *, outside: Collection[pathlib.Path] = ()) -> list[str] | AgentMissing:
    """`outside`: the project's folders, whose programs are not the agent."""
    if spec.by_npm:
        return _resolve_npm_bin(spec)
    found = (which or partial(find_program, outside=outside))(spec.command[0])
    if found is None:
        how = spec.install or f"install {spec.title} and put {spec.command[0]} on PATH"
        return AgentMissing(f"{spec.name} is not installed: {how}")
    return [found, *spec.command[1:]]


def _resolve_npm_bin(spec: AgentSpec) -> list[str] | AgentMissing:
    if found := npm.program(spec.command[1], [spec.npm]):
        return [*found, *spec.command[2:]]
    return AgentMissing(
        f"{spec.title} is not installed yet: Candide installs it on first use "
        f"(npm package {spec.npm})"
    )


def install_agent(spec: AgentSpec, run: tools.Run = subprocess.run) -> None:
    if spec.npm:
        npm.install([spec.npm], run, scripts=True)


def cli_environment(spec: AgentSpec, outside: Collection[pathlib.Path] = (), run: tools.Run = subprocess.run) -> dict[str, str]:
    """The variable that gives the adapter the user's own program, by `spec.cli`, when it is newer than the adapter's. {} when the user set it
    already, has none, or an older one: the adapter's own then runs. Never a program of `outside`, the project's folders."""
    if len(spec.cli) != 2 or len(spec.cli_version) != 2 or os.environ.get(spec.cli[0]):
        return {}
    variable, name = spec.cli
    ours = _version_in(npm.value_of(*spec.cli_version, within=npm.package_name(spec.npm) if spec.npm else ""))
    program = find_program(name, outside=outside) if ours else None
    theirs = _program_version(program, run) if program else ()
    return {variable: program} if program and _newer(theirs, ours) else {}


def _newer(theirs: tuple[int, ...], ours: tuple[int, ...]) -> bool:
    """1.2 and 1.2.0 are the same version."""
    width = max(len(theirs), len(ours))
    return theirs + (0,) * (width - len(theirs)) > ours + (0,) * (width - len(ours))


def _program_version(program: str, run: tools.Run) -> tuple[int, ...]:
    try:
        changed = os.stat(program).st_mtime_ns
    except OSError:
        return ()
    return _version_said(program, changed, run)


@functools.lru_cache(maxsize=8)
def _version_said(program: str, _changed: int, run: tools.Run) -> tuple[int, ...]:
    """`_changed`: when the program was written, so that an update is asked again."""
    try:
        done = run([program, "--version"], cwd=pathlib.Path.home(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_STATUS_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return ()
    return _version_in(done.stdout or "") if done.returncode == 0 else ()


def _version_in(text: str) -> tuple[int, ...]:
    found = _VERSION.search(text[:200])
    return tuple(map(int, found[0].split("."))) if found else ()
