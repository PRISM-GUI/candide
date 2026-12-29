import os
import pathlib
import subprocess
from collections.abc import Collection
from dataclasses import dataclass, fields
from functools import partial

from candide.core import npm, programs, tools
from candide.core.extensions import read_all

_STATUS_SECONDS = 10


@dataclass(frozen=True)
class AgentSpec:
    name: str
    title: str
    command: tuple[str, ...]
    npm: str = ""
    system_prompt: bool = False
    install: str = ""  # how the user installs it, for one Candide does not install itself
    login: str = ""  # the command that logs in
    login_status: tuple[str, ...] = ()  # its own command that says so: ends with 0 when logged in
    # Where a login is kept: only that the file is there is looked at. The first whose $VARIABLE is set counts.
    credentials: tuple[str, ...] = ()
    login_variables: tuple[str, ...] = ()  # one that is set logs in as well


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
    if spec.command[0] == "{npm-bin}":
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
