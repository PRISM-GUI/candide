"""What the project and Candide use, whether it is there, and how to get it. Each check is one line of
`checks`; a window shows them, and offers what a project cannot do without."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

from candide.core import debug_adapters, server_choice
from candide.core.agents import AgentMissing, load_agents, resolve_command
from candide.core.languages import Language
from candide.core.python_env import uv_program

_SECONDS = 30


@dataclass(frozen=True)
class Typed:
    """A command for the user to read, then run, in a terminal."""

    command: str


@dataclass(frozen=True)
class ServerInstall:
    """A language server Candide can install for itself."""

    language: str
    server: str


@dataclass(frozen=True)
class DebuggerInstall:
    """A debugger Candide can install for itself."""

    language: str
    debugger: str


@dataclass(frozen=True)
class Page:
    url: str


Fix = Typed | ServerInstall | DebuggerInstall | Page


def how(fix: Fix | None) -> str:
    """In words, for an agent."""
    match fix:
        case Typed(command):
            return command
        case Page(url):
            return url
        case None:
            return ""
    return "File > Set Up Tools installs it"


@dataclass(frozen=True)
class Check:
    title: str
    why: str
    found: str = ""  # what is there; "" when it is missing
    needed: bool = False  # this project gets nowhere without it
    problem: str = "not installed"
    fix: Fix | None = None

    @property
    def missing(self) -> bool:
        return not self.found


# Each manager's name for a program's package; without one, the program's page is opened.
_PACKAGES = {
    "git": {"dnf": "git", "apt": "git", "pacman": "git", "brew": "git", "winget": "Git.Git"},
    "gh": {"dnf": "gh", "apt": "gh", "pacman": "github-cli", "brew": "gh", "winget": "GitHub.cli"},
    "cmake": {"dnf": "cmake", "apt": "cmake", "pacman": "cmake", "brew": "cmake", "winget": "Kitware.CMake"},
    "uv": {"dnf": "uv", "pacman": "uv", "brew": "uv", "winget": "astral-sh.uv"},
    "c++": {"dnf": "gcc-c++", "apt": "g++", "pacman": "gcc"},
    "gdb": {"dnf": "gdb", "apt": "gdb", "pacman": "gdb"},
}
_PAGES = {
    "git": "https://git-scm.com/downloads",
    "gh": "https://cli.github.com",
    "cmake": "https://cmake.org/download/",
    "uv": "https://docs.astral.sh/uv/getting-started/installation/",
    "c++": "https://gcc.gnu.org/install/binaries.html",
    "gdb": "https://lldb.llvm.org/use/lldbdap.html",
}
_INSTALLS = {
    "dnf": "sudo dnf install {}", "apt": "sudo apt install {}", "pacman": "sudo pacman -S {}",
    "brew": "brew install {}", "winget": "winget install --exact --id {}",
}
_XCODE = "xcode-select --install"  # a Mac's compiler and debugger


def package_manager() -> str | None:
    names = {"darwin": ("brew",), "win32": ("winget",)}.get(sys.platform, ("dnf", "apt", "pacman"))
    return next((name for name in names if shutil.which(name)), None)


def install(program: str, manager: str | None) -> Fix:
    if sys.platform == "darwin" and program in ("c++", "gdb"):
        return Typed(_XCODE)
    package = _PACKAGES[program].get(manager or "")
    return Typed(_INSTALLS[manager].format(package)) if manager and package else Page(_PAGES[program])


def checks(languages: list[Language], *, build: str | None, python: bool, on_github: bool) -> list[Check]:
    """For a project that has files of these languages; the missing first, those it needs before the others.
    Runs programs: not on the window's thread."""
    manager = package_manager()
    cpp = next((language for language in languages if language.name == "cpp"), None)

    def program(name: str, title: str, why: str, *, found: str | None, needed: bool = False) -> Check:
        return Check(title, why, found or "", needed, fix=install(name, manager))

    asked = [program("git", "Git", "Changes, history, agents in a copy of the project", found=shutil.which("git"))]
    if build == "cmake":
        asked.append(program("cmake", "CMake", "Builds this project", found=shutil.which("cmake"), needed=True))
    if cpp is not None and sys.platform != "win32":  # there, a compiler is not on the PATH
        asked.append(program("c++", "C++ compiler", "Builds C and C++", found=_compiler(), needed=build is not None))
    if cpp is not None:
        asked.append(program("gdb", "C++ debugger", "Debugs programs and tests", found=_debugger(cpp)))
    asked += [_server(language) for language in languages if language.servers]
    asked += [_debugger_check(language) for language in languages if language is not cpp and language.debuggers]
    if python:
        asked.append(program("uv", "uv", "Makes Python environments, fast, with any version of Python", found=uv_program()))
    if on_github:
        asked.append(_github(manager))
    asked += agents()
    return in_order(asked)


def in_order(found: list[Check]) -> list[Check]:
    """The missing first, those the project needs before the others."""
    return sorted(found, key=lambda check: (not check.missing, check.missing and not check.needed))


def _compiler() -> str | None:
    if sys.platform == "darwin":  # c++ is always there, and may only ask to install the real one
        return shutil.which("c++") if _runs(["xcode-select", "-p"]) else None
    return next(filter(None, map(shutil.which, ("c++", "g++", "clang++"))), None)


def _debugger(cpp: Language) -> str | None:
    debugger = debug_adapters.first_available(cpp)
    return debugger.name if debugger else None


def _debugger_check(language: Language) -> Check:
    ours = next((debugger for debugger in language.debuggers if debugger.install), None)
    fix = DebuggerInstall(language.name, ours.name) if ours else None
    return Check(f"{language.display_name} debugger", "Debugs files and tests", _debugger(language) or "", fix=fix)


def _server(language: Language) -> Check:
    server = server_choice.chosen(language)
    fix = ServerInstall(language.name, server.name) if server.install else None
    found = server.name if server_choice.installed(server) else ""
    return Check(f"{language.display_name} language server", f"{server.name}: completion, definitions, errors as you type", found, True, fix=fix)


def _github(manager: str | None) -> Check:
    title, why, found = "GitHub", "Pull requests, issues and CI runs", shutil.which("gh")
    if not found:
        return Check(title, why, fix=install("gh", manager), problem="gh is not installed")
    if not _runs(["gh", "auth", "status"]):
        return Check(title, why, fix=Typed("gh auth login"), problem="gh is not logged in")
    return Check(title, why, found)


def agents() -> list[Check]:
    found = []
    for spec in load_agents():
        command = resolve_command(spec)
        if not isinstance(command, AgentMissing):
            found.append(Check(spec.title, "An agent", command[0]))
        elif spec.npm:
            found.append(Check(spec.title, "An agent", "installed when first used"))
        else:
            found.append(Check(spec.title, "An agent", fix=_said(spec.install or "")))
    return found


def _said(how: str) -> Fix | None:
    """The command or the page an agent's file names."""
    if typed := re.search(r"`([^`]+)`", how):
        return Typed(typed.group(1))
    page = re.search(r"https://\S+", how)
    return Page(page.group()) if page else None


def _runs(argv: list[str]) -> bool:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=_SECONDS).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


_USUAL_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "~/.cargo/bin")


def complete_path(environment: dict[str, str] = os.environ) -> None:  # type: ignore[assignment]
    """A program started from a Mac's Dock, or from a desktop's menu, has a short PATH: the folders tools usually
    go to are added at its end, where they hide nothing."""
    if os.name == "nt":
        return
    path = [folder for folder in environment.get("PATH", "").split(os.pathsep) if folder]
    more = [folder for folder in map(os.path.expanduser, _USUAL_FOLDERS) if folder not in path and os.path.isdir(folder)]
    environment["PATH"] = os.pathsep.join([*path, *more])
