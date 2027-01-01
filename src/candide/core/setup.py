"""What the project and Candide use, whether it is there, and how to get it. Each check is one line of
`checks`; a window shows them, and offers what a project cannot do without."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys
from collections.abc import Collection
from dataclasses import dataclass, replace

from candide.core import debug_adapters, fpga_tools, rust_coverage, rustup, server_choice
from candide.core.agents import AgentMissing, AgentSpec, load_agents, logged_in, resolve_command
from candide.core.languages import Language, Server
from candide.core.programs import find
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


@dataclass(frozen=True)
class FpgaTools:
    """The FPGA tools (oss-cad-suite), which Candide downloads for every project once the user agreed."""


@dataclass(frozen=True)
class OwnCommand:
    """A command of Candide's that gets it, without an argument."""

    name: str


INSTALL_FPGA_TOOLS = "fpga.install_tools"
Fix = Typed | ServerInstall | DebuggerInstall | FpgaTools | OwnCommand | Page


def how(fix: Fix | None) -> str:
    """In words, for an agent."""
    match fix:
        case Typed(command):
            return command
        case Page(url):
            return url
        case ServerInstall(language, server):
            return _by_command(f'language.install_server(language="{language}", server="{server}")')
        case DebuggerInstall(language, debugger):
            return _by_command(f'debug.install_adapter(language="{language}", adapter="{debugger}")')
        case FpgaTools():
            return _by_command(f"{INSTALL_FPGA_TOOLS}()")
        case OwnCommand(name):
            return _by_command(f"{name}()")
        case None:
            return ""


def _by_command(call: str) -> str:
    return f"call {call}, which asks the user; they can do it in File > Set Up Tools"


@dataclass(frozen=True)
class Check:
    title: str
    why: str
    found: str = ""  # what is there; "" when it is missing
    needed: bool = False  # this project gets nowhere without it
    problem: str = "not installed"
    fix: Fix | None = None
    note: str = ""  # about what is there
    then: Fix | None = None  # what may still be done about what is there

    @property
    def missing(self) -> bool:
        return not self.found


# Visual Studio's compiler without its editor; winget's own options are kept (--passive shows how far it is).
_BUILD_TOOLS = (
    "Microsoft.VisualStudio.2022.BuildTools --override "
    '"--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"'
)
# Each manager's name for a program's package; without one, the program's page is opened.
_PACKAGES = {
    "git": {"dnf": "git", "apt": "git", "pacman": "git", "brew": "git", "winget": "Git.Git"},
    "gh": {"dnf": "gh", "apt": "gh", "pacman": "github-cli", "brew": "gh", "winget": "GitHub.cli"},
    "cmake": {"dnf": "cmake", "apt": "cmake", "pacman": "cmake", "brew": "cmake", "winget": "Kitware.CMake"},
    "uv": {"dnf": "uv", "pacman": "uv", "brew": "uv", "winget": "astral-sh.uv"},
    "gcc": {"dnf": "gcc", "apt": "gcc", "pacman": "gcc"},
    "c++": {"dnf": "gcc-c++", "apt": "g++", "pacman": "gcc", "winget": _BUILD_TOOLS},
    "gdb": {"dnf": "gdb", "apt": "gdb", "pacman": "gdb"},
    "valgrind": {"dnf": "valgrind", "apt": "valgrind", "pacman": "valgrind"},
    "podman": {"dnf": "podman", "apt": "podman", "pacman": "podman", "brew": "podman", "winget": "RedHat.Podman"},
    "perf": {"dnf": "perf", "pacman": "perf"},  # Debian and Ubuntu do not name it alike
    "arm-none-eabi-gcc": {
        "dnf": "arm-none-eabi-gcc-cs arm-none-eabi-gcc-cs-c++ arm-none-eabi-newlib",
        "apt": "gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-newlib",
        "pacman": "arm-none-eabi-gcc arm-none-eabi-newlib", "brew": "--cask gcc-arm-embedded", "winget": "Arm.GnuArmEmbeddedToolchain",
    },
    "arm-gdb": {
        "dnf": "gdb", "apt": "gdb-multiarch", "pacman": "arm-none-eabi-gdb", "brew": "--cask gcc-arm-embedded",
        "winget": "Arm.GnuArmEmbeddedToolchain",
    },
    "openocd": {"dnf": "openocd", "apt": "openocd", "pacman": "openocd", "brew": "open-ocd", "winget": "xpack-dev-tools.openocd-xpack"},
    "dfu-util": {"dnf": "dfu-util", "apt": "dfu-util", "pacman": "dfu-util", "brew": "dfu-util"},
    "picotool": {"brew": "picotool"},  # Debian's is older than the SDK asks for
    "arduino-cli": {"pacman": "arduino-cli", "brew": "arduino-cli", "winget": "ArduinoSA.CLI"},
    "eim": {"brew": "espressif/eim/eim"},  # installs ESP-IDF; elsewhere it asks for one more place to install from
    "make": {"dnf": "make", "apt": "make", "pacman": "make", "brew": "make", "winget": "ezwinports.make"},
    "autoreconf": {"dnf": "autoconf automake libtool", "apt": "autoconf automake libtool", "pacman": "autoconf automake libtool", "brew": "autoconf automake libtool"},
    "cargo": {"dnf": "cargo", "apt": "cargo", "pacman": "rust", "brew": "rust", "winget": "Rustlang.Rustup"},
    "cargo-llvm-cov": {"pacman": "cargo-llvm-cov", "brew": "cargo-llvm-cov"},
    "llvm": {"dnf": "llvm", "apt": "llvm", "pacman": "llvm", "brew": "llvm"},
    "rust-src": {"dnf": "rust-src", "apt": "rust-src", "pacman": "rust-src"},
    "rust-analyzer": {"dnf": "rust-analyzer", "pacman": "rust-analyzer", "brew": "rust-analyzer"},
    "gfortran": {"dnf": "gcc-gfortran", "apt": "gfortran", "pacman": "gcc-fortran", "brew": "gcc"},
    "go": {"dnf": "golang", "apt": "golang-go", "pacman": "go", "brew": "go", "winget": "GoLang.Go"},
    "delve": {"dnf": "delve", "apt": "delve", "pacman": "delve", "brew": "delve"},
    "gopls": {"dnf": "gopls", "pacman": "gopls", "brew": "gopls"},
    "latexmk": {"dnf": "latexmk texlive-scheme-medium", "apt": "latexmk texlive-latex-extra", "pacman": "tectonic", "brew": "tectonic"},
    "nvim": {"dnf": "neovim", "apt": "neovim", "pacman": "neovim", "brew": "neovim", "winget": "Neovim.Neovim"},
    "riscv-gcc": {"dnf": "gcc-riscv64-linux-gnu", "apt": "gcc-riscv64-unknown-elf", "pacman": "riscv64-elf-gcc", "brew": "riscv64-elf-gcc"},
}
_PAGES = {
    "git": "https://git-scm.com/downloads",
    "gh": "https://cli.github.com",
    "cmake": "https://cmake.org/download/",
    "uv": "https://docs.astral.sh/uv/getting-started/installation/",
    "gcc": "https://go.dev/doc/articles/race_detector#Requirements",  # asked for by it only; it says what works on Windows
    "c++": "https://gcc.gnu.org/install/binaries.html",
    "gdb": "https://lldb.llvm.org/use/lldbdap.html",
    "podman": "https://podman.io/docs/installation",
    "perf": "https://perfwiki.github.io/main/",
    "valgrind": "https://valgrind.org/downloads/repository.html",
    "arm-none-eabi-gcc": "https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads",
    "arm-gdb": "https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads",
    "openocd": "https://openocd.org/pages/getting-openocd.html",
    "dfu-util": "https://dfu-util.sourceforge.net",
    "picotool": "https://github.com/raspberrypi/pico-sdk-tools/releases",
    "arduino-cli": "https://arduino.github.io/arduino-cli/latest/installation/",
    "eim": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/get-started/",
    "make": "https://www.gnu.org/software/make/",
    "autoreconf": "https://www.gnu.org/software/autoconf/",
    "cargo": "https://rustup.rs",
    "cargo-llvm-cov": "https://github.com/taiki-e/cargo-llvm-cov",
    "llvm": "https://releases.llvm.org",
    "rust-src": "https://rust-analyzer.github.io/book/installation.html",
    "rust-analyzer": "https://rust-analyzer.github.io/book/installation.html",
    "gfortran": "https://fortran-lang.org/learn/os_setup/install_gfortran/",
    "go": "https://go.dev/dl/",
    "delve": "https://github.com/go-delve/delve/tree/master/Documentation/installation",
    "gopls": "https://go.dev/gopls/",
    "latexmk": "https://tectonic-typesetting.github.io/en-US/install.html",
    "nvim": "https://neovim.io/doc/install/",
    "riscv-gcc": "https://xpack-dev-tools.github.io/riscv-none-elf-gcc-xpack/docs/install/",
}
_GHDL_PAGE = "https://github.com/ghdl/ghdl/releases"
_FOR_FPGA = (
    ("yosys", "Yosys", "Makes the gates of a design, in Verilog or VHDL"),
    ("nextpnr-himbaechel", "nextpnr", "Places a design on a chip"),
    ("iverilog", "Icarus Verilog", "Simulates Verilog"),
    ("verilator", "Verilator", "Simulates Verilog, fast"),
    ("ghdl", "GHDL", "Simulates VHDL"),
    ("tabbypy3", "cocotb", "Runs test benches in Python"),
    ("sby", "SymbiYosys", "Proves the assertions of a design"),
    ("openFPGALoader", "openFPGALoader", "Loads a board"),
)
_FOR_MICROCONTROLLERS = (
    ("arm-none-eabi-gcc", "Arm compiler", "Builds for a Cortex-M"),
    ("openocd", "OpenOCD", "Loads and debugs a board"),
)
INSTALLS = {
    "dnf": "sudo dnf install {}", "apt": "sudo apt install {}", "pacman": "sudo pacman -S {}",
    "brew": "brew install {}", "winget": "winget install --exact --id {}",
}
_XCODE = "xcode-select --install"  # a Mac's compiler and debugger


def package_manager() -> str | None:
    names = {"darwin": ("brew",), "win32": ("winget",)}.get(sys.platform, ("dnf", "apt", "pacman"))
    return next((name for name in names if shutil.which(name)), None)


RUST_SOURCES = "Rust's own sources"


def install(program: str, manager: str | None) -> Fix:
    if program == "cargo-llvm-cov" and not _PACKAGES[program].get(manager or ""):
        return Typed("cargo install cargo-llvm-cov --locked")
    if sys.platform == "darwin" and program in ("gcc", "c++", "gdb"):
        return Typed(_XCODE)
    package = _PACKAGES[program].get(manager or "")
    return Typed(INSTALLS[manager].format(package)) if manager and package else Page(_PAGES[program])


def server_fix(language: str, server: Server) -> Fix | None:
    """How the user gets it: Candide installs it, or a command to run, or its page."""
    if server.installable:
        return ServerInstall(language, server.name)
    if not server.get or server.get.startswith("https://"):
        return Page(server.get) if server.get else None
    if shutil.which(server.get.split()[0]) or server.name not in _PACKAGES:
        return Typed(server.get)
    return install(server.name, package_manager())


def checks(
    languages: list[Language], *, few: Collection[str] = (), build: str | None, python: bool, on_github: bool, project: pathlib.Path | None = None, trusted: bool = False
) -> list[Check]:
    """For a project that has files of these languages, only `few` of some; the missing first, those it needs before the others.
    Runs programs: not on the window's thread."""
    asked = [_git(), *for_work(languages, few=few, build=build, python=python, project=project, trusted=trusted)]
    if on_github:
        asked.append(_github(package_manager()))
    asked += agents(project, trusted=trusted)
    return in_order(asked)


def _git() -> Check:
    return Check("Git", "Changes, history, agents in a copy of the project", shutil.which("git") or "", fix=install("git", package_manager()))


def for_work(
    languages: list[Language], *, few: Collection[str] = (), build: str | None = None, python: bool = False, project: pathlib.Path | None = None, trusted: bool = False
) -> list[Check]:
    """What code of these languages, built so, takes."""
    manager, asked = package_manager(), []
    cpp = next((language for language in languages if language.name == "cpp"), None)

    def program(name: str, title: str, why: str, *, found: str | None, needed: bool = False) -> Check:
        return Check(title, why, found or "", needed, fix=install(name, manager))

    if build == "cmake":
        asked.append(program("cmake", "CMake", "Builds this project", found=shutil.which("cmake"), needed=True))
    if build == "make":
        asked.append(program("make", "Make", "Builds this project", found=find("make") or find("gmake") or find("mingw32-make"), needed=True))
        if project is not None and not (project / "configure").exists() and (project / "configure.ac").exists():
            asked.append(program("autoreconf", "Autoconf, Automake and Libtool", "Write the configure of this project", found=find("autoreconf"), needed=True))
    if build == "cargo":
        asked.append(program("cargo", "Cargo", "Builds this project", found=find("cargo"), needed=True))
        asked.append(_rust_coverage(manager))
        asked += _miri(find("cargo"))
        asked += _rust_sources(manager, project if trusted else None, needed=any(server_choice.installed(server_choice.chosen(each)) for each in languages if each.name == "rust"))
    if build == "go":
        asked.append(program("go", "Go", "Builds this project", found=find("go"), needed=True))
        asked.append(program("gcc", "C compiler", "Finds data races between goroutines: go's detector needs one", found=_c_compiler()))
    if any(language.name == "fortran" for language in languages):
        asked.append(program("gfortran", "Fortran compiler", "Builds Fortran", found=_fortran_compiler(), needed=build is not None))
    if cpp is not None:
        asked.append(program("c++", "C++ compiler", "Builds C and C++", found=_compiler(), needed=build is not None))
    if cpp is not None:
        asked.append(program("gdb", "C++ debugger", "Debugs programs and tests", found=_debugger(cpp)))
    asked += [_server(language, needed=language.name not in few) for language in languages if language.servers]
    asked += [_debugger_check(language, manager) for language in languages if language is not cpp and language.debuggers and not debug_adapters.refusal(language)]
    if python:
        asked.append(program("uv", "uv", "Makes Python environments, fast, with any version of Python", found=uv_program()))
    return asked


def fpga_tool(name: str, title: str, why: str, root: pathlib.Path, needed: bool = True) -> Check:
    if name == "ghdl" and sys.platform == "win32":  # the suite has none for Windows
        fix = Page(_GHDL_PAGE)
    else:
        fix = FpgaTools() if fpga_tools.has_release() else Page(fpga_tools.PAGE)
    return Check(title, why, fpga_tools.program(name, root) or "", needed=needed, fix=fix)


def for_fpga(root: pathlib.Path) -> list[Check]:
    return [fpga_tool(*tool, root) for tool in _FOR_FPGA]


def for_microcontrollers(_root: pathlib.Path) -> list[Check]:
    manager = package_manager()
    return [Check(title, why, find(name) or "", needed=True, fix=install(name, manager)) for name, title, why in _FOR_MICROCONTROLLERS]


def neovim(project: pathlib.Path) -> Check:
    """Asked for once its keys are turned on."""
    return Check("Neovim", "Neovim keys in the editors", find("nvim", outside=[project]) or "", fix=install("nvim", package_manager()))


def in_order(found: list[Check]) -> list[Check]:
    """The missing first, those the project needs before the others."""
    return sorted(found, key=lambda check: (not check.missing, check.missing and not check.needed))


def _compiler() -> str | None:
    if sys.platform == "win32":  # Visual Studio's compiler is not on the PATH
        return _visual_studio() or next(filter(None, map(shutil.which, ("cl", "g++", "clang++"))), None)
    if sys.platform == "darwin":  # c++ is always there, and may only ask to install the real one
        return shutil.which("c++") if _runs(["xcode-select", "-p"]) else None
    return next(filter(None, map(shutil.which, ("c++", "g++", "clang++"))), None)


def _c_compiler() -> str | None:
    if sys.platform == "darwin" and not _runs(["xcode-select", "-p"]):
        return None
    return next(filter(None, map(shutil.which, ("gcc", "clang"))), None)


def _visual_studio() -> str:
    """The folder of one that has the C++ tools, from the program every Visual Studio installs to be found."""
    installer = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft Visual Studio", "Installer")
    return _output([
        os.path.join(installer, "vswhere.exe"), "-latest", "-products", "*", "-property", "installationPath",
        "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    ])


def _debugger(cpp: Language) -> str | None:
    debugger = debug_adapters.first_available(cpp)
    return debugger.name if debugger else None


def _fortran_compiler() -> str | None:
    return next(filter(None, map(shutil.which, ("gfortran", "ifx", "flang", "flang-new"))), None)


def _debugger_check(language: Language, manager: str | None) -> Check:
    ours = next((debugger for debugger in language.debuggers if debugger.installable), None)
    fix = DebuggerInstall(language.name, ours.name) if ours else install("delve" if language.name == "go" else "gdb", manager)
    return Check(f"{language.display_name} debugger", "Debugs files and tests", _debugger(language) or "", fix=fix)


def _rust_coverage(manager: str | None) -> Check:
    title, why = "Rust coverage", "Which lines the tests ran"
    sysroot = _output(["rustc", "--print", "sysroot"], at_home=True)
    match rust_coverage.counter(sysroot):
        case rust_coverage.Counter(lacks=rust_coverage.PROGRAM):
            return Check(title, why, fix=install("cargo-llvm-cov", manager), problem="cargo-llvm-cov is not installed")
        case rust_coverage.Counter(lacks=rust_coverage.TOOLS):
            fix = Typed("rustup component add llvm-tools") if rust_coverage.by_rustup(sysroot) else install("llvm", manager)
            return Check(title, why, fix=fix, problem="LLVM's tools are not installed")
        case found:
            return Check(title, why, found.program)


def _miri(cargo: str | None) -> list[Check]:
    """Only a nightly toolchain has it, and only rustup installs one."""
    title, why = "Miri", "Finds memory errors and data races in Rust: Run > Find Memory Errors…"
    if not cargo or not rustup.beside(cargo).is_file():
        return []
    found = _output([str(rustup.beside(cargo)), "which", "--toolchain", "nightly", "cargo-miri"], at_home=True, env={**os.environ, "RUSTUP_AUTO_INSTALL": "0"})
    return [Check(title, why, found, fix=Typed(rustup.INSTALL_MIRI), problem="it comes with a nightly toolchain")]


def _rust_sources(manager: str | None, project: pathlib.Path | None, needed: bool) -> list[Check]:
    """Of the project's own toolchain in a trusted folder, else of the user's: rustup leaves them out."""
    asked = ["rustc", "--print", "sysroot"]
    sysroot = _output(asked, folder=project, env={**os.environ, "RUSTUP_AUTO_INSTALL": "0"}) if project is not None else _output(asked, at_home=True)
    if not sysroot or os.environ.get("RUST_SRC_PATH"):
        return []
    there = pathlib.Path(sysroot, "lib/rustlib/src/rust/library")
    fix = Typed("rustup component add rust-src") if rust_coverage.by_rustup(sysroot) else install("rust-src", manager)
    problem = "without them the editor shows errors that are not real"
    return [Check(RUST_SOURCES, "What the language server knows of `std`", str(there) if there.is_dir() else "", needed, fix=fix, problem=problem)]


def _server(language: Language, needed: bool) -> Check:
    server = server_choice.chosen(language)
    fix = server_fix(language.name, server)
    found = server.name if server_choice.installed(server) else ""
    return Check(f"{language.display_name} language server", f"{server.name}: completion, definitions, errors as you type", found, needed, fix=fix)


def _github(manager: str | None) -> Check:
    title, why, found = "GitHub", "Pull requests, issues and CI runs", shutil.which("gh")
    if not found:
        return Check(title, why, fix=install("gh", manager), problem="gh is not installed")
    if not _runs(["gh", "auth", "status"]):
        return Check(title, why, fix=Typed("gh auth login"), problem="gh is not logged in")
    return Check(title, why, found)


def agents(project: pathlib.Path | None = None, *, trusted: bool = False) -> list[Check]:
    """For a project, also whether each is logged in, which may run its program: unknown in a folder not trusted."""
    found = [(spec, _agent(spec, [project] if project else [])) for spec in load_agents()]
    if project is None:
        return [check for _spec, check in found]
    return [check if check.missing else _with_login(spec, check, logged_in(spec, project) if trusted else None) for spec, check in found]


def _agent(spec: AgentSpec, outside: list[pathlib.Path]) -> Check:
    command = resolve_command(spec, outside=outside)
    if not isinstance(command, AgentMissing):
        # Of an adapter, the file npm made: its node runs it, so the user's own program is not needed.
        return Check(spec.title, "An agent", command[1] if spec.by_npm else command[0])
    if spec.npm:
        return Check(spec.title, "An agent", problem=f"Candide installs it the first time it uses it (npm package {spec.npm})")
    return Check(spec.title, "An agent", fix=_said(spec.install))


def _with_login(spec: AgentSpec, check: Check, known: bool | None) -> Check:
    log_in = Typed(spec.login) if spec.login else None
    match known:
        case True:
            return replace(check, note="logged in")
        case False:
            return replace(check, found="", problem="not logged in", fix=log_in)
    return replace(check, note="cannot tell whether it is logged in", then=log_in)


def _said(how: str) -> Fix | None:
    """The command or the page an agent's file names."""
    if typed := re.search(r"`([^`]+)`", how):
        return Typed(typed.group(1))
    page = re.search(r"https://\S+", how)
    return Page(page.group()) if page else None


def _runs(argv: list[str]) -> bool:
    done = _run(argv)
    return done is not None and done.returncode == 0


def _output(argv: list[str], at_home: bool = False, folder: pathlib.Path | None = None, env: dict[str, str] | None = None) -> str:
    """`at_home`: not in the folder Candide was started from, whose files could say what runs."""
    done = _run(argv, pathlib.Path.home() if at_home else folder, env)
    return done.stdout.decode("utf-8", "replace").strip() if done is not None and done.returncode == 0 else ""


def _run(argv: list[str], folder: pathlib.Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(argv, cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None


_USUAL_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "~/.cargo/bin", "~/go/bin")


def complete_path(environment: dict[str, str] = os.environ, windows: bool = os.name == "nt") -> None:  # type: ignore[assignment]
    """A program started from a Mac's Dock, or from a desktop's menu, has a short PATH: the folders tools usually
    go to are added at its end, where they hide nothing. Windows would look in the folder Candide was started from
    first, often the project, whose files are other people's: it is told not to."""
    if windows:
        environment.setdefault("NoDefaultCurrentDirectoryInExePath", "1")
        return
    path = [folder for folder in environment.get("PATH", "").split(os.pathsep) if folder]
    more = [folder for folder in map(os.path.expanduser, _USUAL_FOLDERS) if folder not in path and os.path.isdir(folder)]
    environment["PATH"] = os.pathsep.join([*path, *more])
