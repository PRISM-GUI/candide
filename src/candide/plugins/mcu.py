"""Microcontroller projects: which board one is for, what its build needs, how full its chip is, and loading it. Meson or CMake
builds them, by the plugin every project of theirs has, which asks this one what is special here (`core.firmware`)."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace

from candide.core import chip_files, download
from candide.core.board import Board as ProjectsBoard
from candide.core.board_addresses import BoardAddresses
from candide.core.build_sources import PROJECT_FILES, TOP, source_of, sources_of
from candide.core.build_system import build_command
from candide.core.by_files import ByFiles
from candide.core.chip_registers import MOST_BYTES, Chip, RegistersError, file_for, read_chip
from candide.core.files import is_own_file, read_regular, write_bytes_atomic
from candide.core.programs import find
from candide.core.serial_port import as_it_came
from candide.core.setup import Check, Page, Typed, install, package_manager
from candide.core.trust import Trust
from candide.core.workspace import is_vendored
from candide.plugins import esp_idf, pico_sdk, zephyr, zephyr_emulator
from candide.plugins.cmake import program as cmake_program
from candide.plugins.firmware import FirmwareError, Memory, Segment, check_goes_in, esp_partition, esp_ram, esp_usage, flash_image, linked_memories, segments, usage
from candide.plugins.fpga_boards import BoardError, usb_rights
from candide.plugins.mcu_boards import (
    ESP32, FILE, LOADERS, RP2, ZEPHYR, Board, Project, dfu_flash, esp_chip, idf_target, is_idf, load_argv, names, other_chip, read_board,
    read_project, write_argv,
)
from candide.plugins.mcu_debug import adapter, arm_gdb, esp_gdb, launch, serve_argv
from candide.plugins.hdl_project import FILE as FPGA_FILE
from candide.plugins.meson_jobs import Jobs, RunResult
from candide.plugins.build_compilers import compilers_said
from candide.plugins.build_plugin import result_of
from candide.plugins.run import executable_path
from candide.plugins.stm32_chips import ST_LINKS, chip_board, chip_of_scripts, cube_board, linker_flash, linker_ram, says_its_flash, short_name

_ARM_COMPILER = "arm-none-eabi-gcc"
_FIRST_FOLDER = "build"
_ZEPHYR_PROGRAM = "zephyr/zephyr.elf"  # in the build folder
_ZEPHYR_FINAL = "zephyr_final"  # Zephyr's own target for the program, whatever the project is called
_SECONDS = 30
_TOGETHER = 60  # seconds between a program and the file the linker writes with it
_MOST_OF_MAP = 64 << 20
_SAID_BY = {FILE, "CMakeLists.txt", "sdkconfig", "sdkconfig.defaults"}  # the files a board is read from
_BUILT_BY = {"meson.build": "meson.build", "CMakeLists.txt": "cmake.build", "Makefile": "make.build"}
_CUBE_CHIP = re.compile(r"^Mcu\.\w+=STM32", re.MULTILINE)
_NO_IDF = "ESP-IDF is not installed: File > Set Up Tools says how to get it"
_NO_ZEPHYR = "Zephyr is not installed: File > Set Up Tools says how to get it"
_NO_SDK = "the Pico SDK is not installed: File > Set Up Tools says how to get it"
# Zephyr's name of a board that Candide has a file for.
_ZEPHYR_NAMES = {"rpi_pico": "pico", "rpi_pico2": "pico2", "blackpill_f411ce": "blackpill_f411"}


def _wanted(core) -> tuple[str, tuple[str, ...]] | None:
    """What builds the project, and from which folders."""
    plugin = McuPlugin(core)
    if plugin.built_from[1] != (TOP,) and (core.workspace.root / FPGA_FILE).is_file():
        return None  # the firmware of a processor that the FPGA's design makes: the board is the design's
    return plugin.built_from if plugin.is_one() else None


def _built_from(core) -> tuple[str, tuple[str, ...]]:
    """The command that builds the project, "" for none, and the folders it can be set up from."""
    root, files = core.workspace.root, core.workspace.files()
    for file, command in _BUILT_BY.items():
        if command == "make.build":
            sources = (TOP,) if (root / file).is_file() else ()
        else:
            sources = sources_of(root, files, file)
        if sources:
            return command, sources
    return "", ()


activate = ByFiles(
    _wanted, lambda core, _wanted: McuPlugin(core).start(), (*PROJECT_FILES, FILE, "*.ioc", "*.ld", "prj.conf", "west.yml", "module.yml", "sdkconfig*", "*.cfg")
)


class McuPlugin:
    def __init__(self, core):
        self._core, self._root = core, core.workspace.root
        self.built_from = self._builder, self._sources = _built_from(core)
        self._jobs = Jobs(core.runner, core.output)
        self._idf_lock = threading.Lock()
        self._idf: tuple[esp_idf.Install, dict[str, str]] | None = None  # the last one found, and its environment
        self._leave_board: Callable[[], None] = lambda: None  # ends the debugging on the board, if it is not over
        self._full: dict[pathlib.Path, str] = {}  # how full the chip is, by build folder, as last built

    def is_one(self) -> bool:
        if not self._builder:
            return False
        if self._sources != (TOP,):
            return self._is_zephyr() or any(map(self._has_an_sdk, self._sources)) or any(path.endswith((".ld", ".ioc", f"/{FILE}")) for path in self._core.workspace.files())
        return (
            (self._root / FILE).is_file() or self._is_idf() or self._is_pico() or self._is_zephyr() or bool(self._own_boards())
            or bool(_CUBE_CHIP.search(self._cube_text()) or self._chip_of_scripts())
        )

    def start(self) -> Callable[[], None]:
        core = self._core
        core.serial.explained = BoardAddresses(self._root, self._loaded)
        core.environment_of_source = self.environment
        for name, function in (("load", self.load), ("debug", self.debug), ("fetch_registers", self.fetch_registers)):
            core.commands.command(f"mcu.{name}", always_asks=True)(function)
        core.commands.command("mcu.registers_to_fetch")(self.registers_to_fetch)
        core.commands.command("mcu.boards", mutating=True)(self.boards)  # it runs `west`, and what the workspace adds to it
        core.commands.command("mcu.build_for", mutating=True)(self.build_for)
        core.tool_checks.append(self._tool_checks)
        unwatch = (core.workspace.observe(self._files_changed), core.workspace.observe_build(lambda _folder: self._look()))
        self._look()

        def stop() -> None:
            for each in unwatch:
                each()
            self._leave_board()
            core.firmware, core.environment_of_source, core.serial.explained = None, lambda _source: {}, as_it_came
            core.board.show(None)
            core.tool_checks.remove(self._tool_checks)

        return stop

    # Which board

    def _look(self) -> None:
        if self._is_for_this_computer():
            self._core.firmware = None
            self._core.board.show(None)
            return
        self._core.firmware = self
        if self._is_zephyr() and zephyr.board_of(self._cmake_cache()) == zephyr.NATIVE:  # run and debugged as any program
            self._core.board.show(None)
            return
        debugged = self._debugged()
        self._core.board.show(
            ProjectsBoard(
                self._title(), self._usb(), build=self._builder, load="mcu.load", debug="mcu.debug" if debugged else "",
                note=self._full.get(self._folder(), ""),
            )
        )

    def _is_for_this_computer(self) -> bool:
        """What is built now, in a project where only some of the folders are for a board."""
        try:
            return self._sources != (TOP,) and not self._is_zephyr() and (self._source() is None or self._board() is None)
        except BoardError:
            return False  # said when it is loaded

    def _source(self) -> str | None:
        """Of the folders that can be set up, the one the active build folder is made from; None when it is not known. Before anything
        is set up, the first one speaks for the others when all are made with the maker's SDK."""
        if len(self._sources) == 1 or self._core.workspace.active_build is None and all(map(self._has_an_sdk, self._sources)):
            return self._sources[0]
        return source_of(self._core.workspace, self._core.workspace.active_build)

    @property
    def _top(self) -> pathlib.Path:
        """Where the files that say the board are."""
        return self._root / (self._source() or TOP)

    def _usb(self) -> tuple[str, ...]:
        """Nothing for a board that shows on USB only while it waits for a program, nor for an ESP32: their USB chips vary."""
        try:
            board = self._board()
        except BoardError:
            return ()
        if board is not None and "interface/stlink.cfg" in board.scripts:
            return ST_LINKS
        return (board.usb,) if board is not None and board.usb and not LOADERS[board.loader].first else ()

    def _debugged(self) -> bool:
        try:
            board = self._board()
        except BoardError:
            return False
        return board is not None and bool(board.debug)

    def _files_changed(self, paths: set[str]) -> None:
        if paths & _SAID_BY or any(path.endswith(".ioc") for path in paths):
            workspace = self._core.workspace
            self._core.post(lambda: workspace.set_active_build(workspace.active_build))

    def _title(self) -> str:
        try:
            board = self._board()
            titles = [board.title] if board is not None else [read_board(name).title for name in self._own_boards()]
        except BoardError:
            titles = []  # said when it is loaded
        return " or ".join(titles) or ("Zephyr" if self._is_zephyr() else "Microcontroller")

    def _board(self) -> Board | None:
        """The one board.toml names; else what the build folder of a Zephyr project, ESP-IDF, the build folder's options, the
        project's folders, STM32CubeMX or the linker script say."""
        if (project := self._project()) is not None:
            return read_board(project.board) if project.board else self._board_of(project.chip, project.probe)
        if self._is_zephyr():
            return self._zephyr_board()
        if self._is_idf():
            return esp_chip(self._idf_target())
        if self._is_pico():
            name = pico_sdk.board_name(self._cmake_cache(), self._cmake_lists())
            return read_board(name) if name else None
        own = self._own_boards()
        chosen = [name for name in own if name == self._board_option()] or own
        if chosen:
            return read_board(chosen[0]) if len(chosen) == 1 else None
        board = cube_board(self._cube_text(), names())
        if board is None and (chip := self._chip_of_scripts()):
            return self._board_of(chip)
        return board if board is None or board.name else replace(board, ram=self._ram(board.chip))

    def _board_of(self, chip: str, probe: str = "") -> Board:
        script = self._script_of(chip)
        return chip_board(chip, probe, linker_ram(script), linker_flash(script))

    def _cube_text(self) -> str:
        """What STM32CubeMX kept of the project, beside its build files."""
        return next((self._read(path) or "" for path in sorted(self._top.glob("*.ioc")) if is_own_file(self._root, path.relative_to(self._root).as_posix())), "")

    def _chip_of_scripts(self) -> str:
        chip = chip_of_scripts(path for path in self._scripts() if not is_vendored(path))
        return chip if says_its_flash(chip) or linker_flash(self._script_of(chip)).size else ""

    def _scripts(self) -> list[str]:
        source = self._source()
        above = "" if source == TOP else f"{source}/"
        return [path for path in self._core.workspace.files() if path.lower().endswith(".ld") and path.startswith(above)]

    def _ram(self, chip: str) -> Memory:
        return linker_ram(self._script_of(chip))

    def _script_of(self, chip: str) -> str:
        """The text of the linker script named after the chip, or of the only one."""
        there = [path for path in self._scripts() if is_own_file(self._root, path)]
        named = [path for path in there if short_name(chip).lower() in path.lower()] or (there if len(there) == 1 else [])
        return (self._read(self._root / named[0]) or "") if named else ""

    def _project(self) -> Project | None:
        text = self._read(self._top / FILE)
        return None if text is None else read_project(text)

    def _read(self, path: pathlib.Path) -> str | None:
        return self._core.runner.read_text(path)

    def _folder(self) -> pathlib.Path:
        """Where it is built: with make, in the project itself."""
        active = self._core.workspace.active_build
        return self._root if active is None or self._builder == "make.build" else active.path

    def _is_idf(self, source: str | None = None) -> bool:
        return is_idf(self._cmake_lists(source))

    def _is_pico(self, source: str | None = None) -> bool:
        return pico_sdk.is_pico(self._cmake_lists(source))

    def _has_an_sdk(self, source: str) -> bool:
        return self._builder == "cmake.build" and (self._is_idf(source) or self._is_pico(source))

    def _is_zephyr(self) -> bool:
        return self._builder == "cmake.build" and zephyr.is_zephyr(self._cmake_lists())

    # Zephyr

    def chooses_board(self) -> bool:
        """Whether the user chooses a board before anything is built: in a Zephyr project the configuration needs one."""
        return self._is_zephyr()

    def boards(self) -> list[dict[str, str]]:
        """The boards Zephyr and the project have; [] for another kind of project. Not on the window's thread: `west` takes a second."""
        return [] if not self._is_zephyr() else [{"name": known.name, "title": known.title} for known in self._zephyr_boards()]

    def build_for(self, board: str) -> RunResult:
        """Set a build folder up for `board` and build it: the one that is there for it, else `build`, else `build-<board>`."""
        if not (self._is_zephyr() and zephyr.is_board(board)):
            raise BoardError(f"no board named {board}: Build > Build for a Board\u2026 lists those there are")
        self._check_trusted()
        folders = self._build_folders()
        there = next((name for name, said in folders.items() if said == board), "")
        if there:
            self._core.commands.run(build_command(self._core, "select"), name=there)
        else:
            made = self._core.commands.run(build_command(self._core, "setup"), name=self._folder_for(board, folders), buildtype="plain", options=[f"BOARD={board}"])
            if made.cancelled or made.exit_code != 0:
                return made
        self._core.wait_until_posted()  # it is made active there
        return self._core.commands.run(build_command(self._core, "build"))

    def _build_folders(self) -> dict[str, str]:
        """Each build folder of the project with the board its cache says; nothing when CMake knows none."""
        folders = self._core.commands.run(build_command(self._core, "folders")) or []
        return {name: zephyr.target_of(self._read(self._root / name / "CMakeCache.txt") or "") for name in folders}

    def _folder_for(self, board: str, folders: dict[str, str]) -> str:
        """`build` when nothing is there, else one of its own for the board."""
        return _FIRST_FOLDER if _FIRST_FOLDER not in folders else f"{_FIRST_FOLDER}-{re.sub('[/@]', '-', board)}"

    def _zephyr_boards(self) -> list[zephyr.Known]:
        """What Zephyr's own command lists. It runs what the west workspace holds."""
        self._check_trusted()
        environment, refused = self.environment(), ""
        if self._zephyr_install() is None:
            raise BoardError(_NO_ZEPHYR)
        for argv in zephyr.boards_argvs(zephyr.west(environment.get("PATH", "")), self._top):
            try:
                said = subprocess.run(argv, cwd=self._root, env={**os.environ, **environment}, stdin=subprocess.DEVNULL, capture_output=True, timeout=_SECONDS)
            except FileNotFoundError:
                raise BoardError("west is not installed: File > Set Up Tools says how to get it") from None
            except (OSError, subprocess.TimeoutExpired) as error:
                raise BoardError(f"west did not list the boards: {error}") from error
            if said.returncode == 0:
                return zephyr.boards(said.stdout.decode(errors="replace"))
            refused = refused or said.stderr.decode(errors="replace").strip()
        raise BoardError(f"west did not list the boards: {refused.splitlines()[-1] if refused else 'it said nothing'}")

    def _zephyr_folders(self) -> list[pathlib.Path]:
        """Those with a folder for each board, by maker."""
        install, own = self._zephyr_install(), self._top / "boards"
        return [own] if install is None else [install.base / "boards", own]

    def _zephyr_install(self) -> zephyr.Install | None:
        try:
            return zephyr.find(self._top)
        except OSError:  # a folder that went away while it was read
            return None

    def _zephyr_board(self) -> Board | None:
        """The board the build folder of a Zephyr project was set up for."""
        if not (name := zephyr.board_of(self._cmake_cache())):
            return None
        known = _ZEPHYR_NAMES.get(name, name)
        if known in names() and read_board(known).family != ESP32:
            return read_board(known)  # loaded and debugged as any other board
        return Board("", self._zephyr_title(name), ZEPHYR, "")

    def _zephyr_title(self, name: str) -> str:
        """What Zephyr calls the board of a build folder. On the window's thread too: the board's own file only."""
        return zephyr.title_of(self._zephyr_folders(), name)

    def _cmake_lists(self, source: str | None = None) -> str:
        """Of what is built now, or of one of the folders that can be set up."""
        return self._read((self._top if source is None else self._root / source) / "CMakeLists.txt") or ""

    def _cmake_cache(self) -> str:
        folder = self._core.workspace.active_build
        return self._read(folder.path / "CMakeCache.txt") or "" if folder else ""

    def _idf_target(self) -> str:
        folder = self._core.workspace.active_build
        places = [*([folder.path / "sdkconfig"] if folder else []), self._top / "sdkconfig", self._top / "sdkconfig.defaults"]
        return idf_target(*(self._read(place) or "" for place in places))

    def _own_boards(self) -> list[str]:
        """The known boards a project has a folder for, as many that run on several do: boards/<name>."""
        return [name for name in names() if (self._top / "boards" / name).is_dir()]

    def _board_option(self) -> str:
        """What the active build folder was set up for, where the project has an option `board` (Meson)."""
        folder = self._core.workspace.active_build
        text = self._read(folder.path / "meson-info" / "intro-buildoptions.json") if folder else None
        try:
            return next((str(option["value"]) for option in json.loads(text or "[]") if option["name"] == "board"), "")
        except (ValueError, KeyError, TypeError):
            return ""

    # What the build asks

    def sets_itself_up(self) -> bool:
        """Whether its first build folder needs nothing from the user."""
        if len(self._sources) > 1:
            return False  # they choose which
        try:
            return self._is_idf() or self._is_pico() or bool(self._cross_file())
        except BoardError:
            return False

    def first_setup(self) -> dict | None:
        """How the first build folder is set up; None: the user chooses."""
        if self._is_zephyr():
            raise BoardError("a Zephyr project is built for a board: mcu.boards lists them, mcu.build_for sets it up and builds it")
        if len(self._sources) > 1:
            return None
        cross = self._cross_file()
        if not cross and not self._is_idf() and not self._is_pico():
            return None
        self._check_trusted()
        kind = "plain" if self._is_idf() else "debugoptimized"
        return {"name": _FIRST_FOLDER, "buildtype": kind, "cross_files": [cross] if cross else []}

    def _cross_file(self) -> str:
        project = self._project()
        return "" if project is None else project.cross

    def environment(self, source: str | None = None) -> dict[str, str]:
        """What the build's commands need; `source`: of that folder, which is being set up. Not on the window's thread."""
        if self._is_pico(source):
            return self._pico_environment(source)
        if self._is_zephyr():
            return self._zephyr_environment()
        if not self._is_idf(source):
            return pico_sdk.environment_for(self._cmake_lists(source))
        with self._idf_lock:
            found = esp_idf.find()
            if found is None:
                raise BoardError(_NO_IDF)
            if self._idf is None or self._idf[0] != found:
                self._idf = (found, esp_idf.environment(found, os.environ.get("PATH", os.defpath)))
            return self._idf[1]

    def command_for(self, compiler: str) -> str:
        """The command that installs a compiler Espressif makes, which no package manager has; "" for another."""
        if not esp_idf.makes_for_its_chips(compiler) or (found := esp_idf.find()) is None or found.script:
            return ""
        with self._idf_lock:
            self._idf = None  # it changes with what is installed
        return esp_idf.add_chip(found, esp_idf.chip_of(compiler, self._idf_target()))

    def _pico_environment(self, source: str | None = None) -> dict[str, str]:
        if (sdk := pico_sdk.find()) is not None:
            return {pico_sdk.PATH: str(sdk), **self._picotool_for_cmake()}
        if pico_sdk.brings_its_own(self._cmake_lists(source)):
            return {}
        raise BoardError(_NO_SDK)

    def _picotool_for_cmake(self) -> dict[str, str]:
        """The build makes the .uf2 file with it, and would download and build its own when CMake does not find it."""
        found = find("picotool", outside=[self._root])
        folder = pathlib.Path(found).resolve().parent if found else None
        return {"picotool_DIR": str(folder)} if folder and (folder / "picotoolConfig.cmake").is_file() else {}

    def _zephyr_environment(self) -> dict[str, str]:
        """Zephyr's, with the Python environment's programs first on the PATH; {} when it is not to be found, since CMake may
        know it by its own registry."""
        install = self._zephyr_install()
        return {} if install is None else zephyr.environment(install, os.environ.get("PATH", os.defpath))

    def compilers(self, folder: pathlib.Path) -> list[str]:
        """Those a build folder uses, for the language server to run: only what building has run already, in a trusted folder."""
        if not Trust().trusts(self._root):
            return []
        said = [
            *compilers_said(folder, self._read),
            *_idf_compilers(self._read(folder / "project_description.json")),
            *(self._core.compile_commands.compilers if folder == self._root and self._core.compile_commands is not None else ()),
        ]
        found = (find(name) for name in said)
        return sorted({path for path in found if path and "," not in path})

    def note(self, folder: pathlib.Path) -> str:
        """How full the chip is with what was just built; the Board panel says it too."""
        self._full[folder] = self._how_full(folder)
        self._look()
        return self._full[folder]

    def _how_full(self, folder: pathlib.Path) -> str:
        try:
            board = self._board()
            if board is None or board.family == ZEPHYR:
                return ""  # a board of Zephyr's own names no size of its flash
            if board.family == ESP32:
                return self._esp_note(folder)
            program, parts = self._program(board)
            return usage(parts, board.flash, board.ram, linked_memories(_map_of(program)))
        except (BoardError, FirmwareError):
            return ""

    def _esp_note(self, folder: pathlib.Path) -> str:
        try:
            said = json.loads(self._read(folder / "project_description.json") or "")
            size = (folder / said["app_bin"]).stat().st_size
            table = (folder / "partition_table" / "partition-table.bin").read_bytes()
        except (OSError, ValueError, KeyError, TypeError):
            return ""
        report = self._ask(["-m", "esp_idf_size", "--format", "json2", str((folder / said["app_elf"]).with_suffix(".map"))])
        return esp_usage(size, esp_partition(table), esp_ram(report))

    def _ask(self, arguments: list[str]) -> str:
        """What ESP-IDF's Python answers, "" when it does not."""
        environment, lines = self.environment(), []
        try:
            handle = self._core.runner.run([esp_idf.python(environment), *arguments], self._root, lines.append, env={**environment, "PYTHONSAFEPATH": "1"})
            return "\n".join(lines) if handle.wait(_SECONDS) == 0 else ""
        except OSError:
            return ""
        except subprocess.TimeoutExpired:
            handle.cancel()
            return ""

    # Loading

    def load(self) -> RunResult:
        """Build the program and write it to the flash of the board, which starts it: it takes the place of the one before."""
        self._check_trusted()
        self._check_loader(self._board())
        return self._build_and_write(self._load_argv)

    def _build_and_write(self, how: Callable[[Board, pathlib.Path], list[str]], probe: str = "") -> RunResult:
        """`how`: what writes the program of a build folder. `probe`: what goes between the computer and the board to debug it."""
        built = self._core.commands.run(build_command(self._core, "build"))
        if built.cancelled or built.exit_code != 0:
            return built
        board, folder = self._known_board(), self._folder()
        self._leave_board()  # which holds its USB
        argv = how(board, folder)
        with self._core.serial.lent():
            loaded = self._jobs.run(folder.name, argv, self._root, cancellable=False, env={**self.environment(), **self._port(board)})
        if there := other_chip(loaded.lines):
            raise BoardError(_other(board, there))
        if loaded.exit_code != 0:
            self._show_help(board, loaded.lines, probe)
        return replace(result_of(loaded, command=" ".join(argv)), note=built.note if loaded.exit_code == 0 else "")

    def _known_board(self) -> Board:
        if (board := self._board()) is None:
            raise BoardError(f'which board is this for? Write board = "..." in {FILE}: {", ".join(names())}')
        return board

    # Debugging

    def debug(self) -> str | None:
        """Build the program, write it to the flash of the board and debug it there, stopped before its first instruction: it takes
        the place of the one before. debug.continue goes on to the breakpoints."""
        self._check_trusted()
        board = self._known_board()
        if not board.debug:
            raise BoardError(f"the {board.title} has no debugger of its own that Candide knows")
        environment = self.environment()
        openocd, gdb = self._debug_programs(board, environment)
        loaded = self.load() if board.family == ESP32 else self._build_and_write(functools.partial(self._write_argv, openocd), board.probe)
        if loaded.cancelled or loaded.exit_code != 0:
            return f"Not started: {loaded}"
        program, title = self._debugged_program(board), f"Debugging on the {board.title}"
        self._leave_board = self._core.attach_debugger(
            adapter(gdb), launch(program, serve_argv(openocd, board)), title, "mcu.debug", environment or None, self._registers(board)
        )
        return None

    def debug_emulated(self) -> None:
        """Zephyr's program, built already, in the emulator of its board: as `debug` on a real one."""
        self._check_trusted()
        folder = self._folder()
        program = folder / _ZEPHYR_PROGRAM
        if os.name == "nt" or (serve := zephyr_emulator.argv(self._read(folder / "build.ninja") or "")) is None:
            raise BoardError("this build starts its emulator in a way Candide cannot debug: it can only be run")
        if (gdb := zephyr_emulator.gdb(self._cmake_cache(), program, [self._root])) is None:
            raise BoardError("a gdb for this processor, with Python, is not installed: File > Set Up Tools says how to get one for ARM")
        title = f"Debugging in the emulator of {self._zephyr_title(zephyr.board_of(self._cmake_cache()))}"
        self._leave_board = self._core.attach_debugger(adapter(gdb), launch(program, serve), title, "", self.environment() or None)

    def _registers(self, board: Board) -> Chip | str | None:
        """Those of its chip, by the SVD file the project has for it, else the one Candide fetched for it; or what is wrong with
        that file."""
        path = file_for(board.chip, self._core.workspace.files())
        if path:
            return self._project_registers(path)
        kept = chip_files.kept(board.chip)
        if kept is None:
            return None
        try:
            return read_chip(kept.read_bytes())
        except (OSError, RegistersError) as error:
            return f"{kept.name} cannot be read: {error}"

    def _project_registers(self, path: str) -> Chip | str:
        """Those of the file the project has for the chip; or what is wrong with that file."""
        if not is_own_file(self._root, path):
            return f"{path} is a link"
        try:
            return read_chip(read_regular(self._root / path, MOST_BYTES, allow_symlink=False))
        except (OSError, RegistersError) as error:
            return f"{path} cannot be read: {error}"

    def fetch_registers(self) -> str:
        """Get the file that names the registers of the project's board, from the collection cmsis-svd-data: Peripherals then
        shows them while debugging on the board."""
        chip = self._known_board().chip
        try:
            path = chip_files.fetch(chip, self._core.set_status)
        except (download.DownloadError, OSError) as error:
            raise BoardError(str(error)) from error
        return f"{path.name} is here: Peripherals has the registers from the next start of the debugger on"

    def registers_to_fetch(self) -> dict | None:
        """The file of registers of the project's board that Peripherals would then show, when one click gets it: what
        mcu.fetch_registers needs."""
        try:
            board = self._board()
            if board is None or not board.debug or file_for(board.chip, self._core.workspace.files()):
                return None
            found = chip_files.listed(board.chip)
            if found is None or chip_files.kept(board.chip) is not None:
                return None
            return {"chip": board.chip, "file": found.file_name, "size": found.size}
        except (OSError, ValueError):  # a board that cannot be read is said where it is used
            return None

    def _write_argv(self, openocd: str, board: Board, _folder: pathlib.Path) -> list[str]:
        return write_argv(board, openocd, self._debugged_program(board).relative_to(self._root).as_posix())

    def _debug_programs(self, board: Board, environment: dict[str, str]) -> tuple[str, str]:
        """OpenOCD and gdb: Espressif's own for its chips."""
        if board.family == ESP32:
            path = environment["PATH"]
            compiler = esp_idf.compiler(board.chip, path)
            openocd, gdb = shutil.which("openocd", path=path), esp_gdb(compiler, path) if compiler else None
        else:
            openocd, gdb = find("openocd", outside=[self._root]), arm_gdb([self._root])
        for title, found in (("OpenOCD", openocd), ("a gdb for its chip, with Python,", gdb)):
            if found is None:
                raise BoardError(f"{title} is not installed: File > Set Up Tools says how to get it")
        return openocd, gdb

    def _debugged_program(self, board: Board) -> pathlib.Path:
        if board.family == ESP32:
            folder = self._core.workspace.active_build.path
            try:
                return folder / pathlib.PurePath(json.loads(self._read(folder / "project_description.json") or "")["app_elf"]).name
            except (ValueError, KeyError, TypeError) as error:
                raise BoardError("ESP-IDF does not say which program it built") from error
        path, found = self._program(board)
        check_goes_in(found, board.flash)
        return path

    def _loaded(self) -> tuple[pathlib.Path, list[str]] | None:
        # simplify: the program as last built, which may be newer than the board's. Upgrade: keep a copy of what is loaded.
        board = self._board()
        if board is None or not (compilers := self.compilers(self._folder())):
            return None
        return self._debugged_program(board), compilers

    def _check_flash(self, board: Board, folder: str, program: str) -> None:
        """All dfu-util says of a chip is its flash. One that does not answer is dfu-util's to say, when it loads."""
        # simplify: another chip with as much flash is not noticed. Upgrade: read its number, which its own loader does not give.
        size = dfu_flash(self._jobs.run(folder, [program, "-l"], self._root, cancellable=True).lines, board)
        if size not in (None, board.flash.size):
            raise BoardError(_other(board, f"one with {size // 1024} KB of flash, not {board.flash.size // 1024}"))

    def _port(self, board: Board) -> dict[str, str]:
        """The one open in the Board panel is the board to load; without one, Espressif's tool looks for it."""
        device = self._core.serial.device
        return {"ESPPORT": device} if board.family == ESP32 and device else {}

    def _check_trusted(self) -> None:
        if not Trust().trusts(self._root):
            raise BoardError("trust this folder first: building it runs its files")
        if self._is_zephyr() and (why := zephyr.refusal(self._top, self._root)):
            raise BoardError(why)

    def _check_loader(self, board: Board | None) -> None:
        if board is not None and board.loader:
            self._loader(board)

    def _loader(self, board: Board) -> str:
        if (found := find(board.loader, outside=[self._root])) is None:
            raise BoardError(f"{LOADERS[board.loader].title} is not installed: File > Set Up Tools says how to get it")
        return found

    def _load_argv(self, board: Board, folder: pathlib.Path) -> list[str]:
        if board.family == ESP32:
            return [cmake_program("cmake"), "--build", str(folder), "--target", "flash"]
        if board.family == ZEPHYR:
            return self._west_flash(folder)
        path, found = self._program(board)
        check_goes_in(found, board.flash)
        if not LOADERS[board.loader].reads_elf:
            path = path.with_suffix(".bin")
            write_bytes_atomic(path, flash_image(found, board.flash), 0o644)  # never through a link
        loader = self._loader(board)
        if board.loader == "dfu-util":
            self._check_flash(board, folder.name, loader)
        return load_argv(board, loader, path.relative_to(self._root).as_posix())

    def _west_flash(self, folder: pathlib.Path) -> list[str]:
        """West flashes any board of Zephyr's, with what its maker wants: OpenOCD, J-Link, ST's tools, esptool..."""
        return [zephyr.west(self.environment().get("PATH", "")), "flash", "-d", folder.relative_to(self._root).as_posix()]

    def _program(self, board: Board) -> tuple[pathlib.Path, list[Segment]]:
        """The one to load, of those the active build folder has for the chip."""
        if self._is_zephyr():
            found = self._programs(board)
            if _ZEPHYR_FINAL not in found:
                raise BoardError(f"the active build folder has no program for the {board.title}: has it been built?")
            return found[_ZEPHYR_FINAL]  # Zephyr's own, whatever the project is called
        project, found = self._project(), self._programs(board)
        if not found:
            raise BoardError(f"the active build folder has no program for the {board.title}: is it set up with its cross file?")
        wanted = [project.program] if project and project.program else [board.name, self._root.name, *([*found] if len(found) == 1 else [])]
        chosen = next((name for name in wanted if name in found), None)
        if chosen is None:
            raise BoardError(f'which program goes in the {board.title}? Write program = "..." in {FILE}: {", ".join(found)}')
        return found[chosen]

    def _programs(self, board: Board) -> dict[str, tuple[pathlib.Path, list[Segment]]]:
        """Without the parts some builds make as programs of their own, as the Pico SDK's first bytes of the flash."""
        model = self._core.commands.run(build_command(self._core, "model"))
        found = {}
        for target in model.targets if model else ():
            path = executable_path(model, target.name)
            try:
                if path is not None:
                    found[target.name.removesuffix(".elf")] = (path, segments(path.read_bytes()))
            except (OSError, FirmwareError):
                continue  # not built, or for this computer
        in_flash = {name: each for name, each in found.items() if any(segment.data and board.flash.holds(segment.kept) for segment in each[1])}
        return in_flash or found

    def _show_help(self, board: Board, said: Sequence[str], probe: str = "") -> None:
        """Under what the loader said: the console keeps the last run only. `probe`: what goes between them to debug."""
        if lines := [f"It is debugged by {probe}."] if probe else _help(board, said):
            run = self._core.output.start(f"{board.title}: not loaded", "build", self._root)
            self._core.output.write(run, [*said, "", f"Is the {board.title} plugged in?", *lines])
            self._core.output.finish(run, "", "muted")

    # What is to install

    def _tool_checks(self) -> list[Check]:
        try:
            board = self._board()
        except BoardError:
            return []  # said when it is loaded
        if board is not None and board.family == ESP32:
            return self._idf_checks(board)
        if self._is_pico():
            return [*self._sdk_checks(), *self._board_checks(board)]
        if self._is_zephyr():
            return [*self._zephyr_checks(board), *self._board_checks(board)]
        return [*self._arm_compiler(), *self._board_checks(board)]

    def _zephyr_checks(self, board: Board | None) -> list[Check]:
        """Zephyr itself, what builds its programs, and west, which lists its boards and loads most of them."""
        why, install = f"Builds for the {self._title()}", self._zephyr_install()
        path = self._zephyr_environment().get("PATH", os.defpath)
        checks = [Check("Zephyr", why, "" if install is None else str(install.base), needed=True, fix=Page(zephyr.PAGE))]
        if zephyr.has_sdk() is None and shutil.which(_ARM_COMPILER, path=path) is None:
            checks.append(Check("Zephyr SDK", why, needed=True, fix=Page(zephyr.PAGE)))
        if install is not None:
            checks.append(Check("west", "Lists Zephyr's boards and loads them", shutil.which("west", path=path) or "", needed=True, fix=Page(zephyr.PAGE)))
        return checks

    def _board_checks(self, board: Board | None) -> list[Check]:
        """What loads it, and what debugs it."""
        if board is None:
            return []
        if board.family == ZEPHYR:
            return []  # west does, with what the board's maker wants: said in _zephyr_checks
        if not board.debug:
            return [self._loader_check(board)]
        why, manager = f"Debugs on the {board.title}", package_manager()
        openocd = Check("OpenOCD", why, find("openocd", outside=[self._root]) or "", fix=install("openocd", manager))
        gdb = Check("ARM debugger", why, arm_gdb([self._root]) or "", problem="no gdb for ARM with Python", fix=install("arm-gdb", manager))
        return [self._loader_check(board), *([openocd] if board.loader != "openocd" else []), gdb]

    def _arm_compiler(self) -> list[Check]:
        if _ARM_COMPILER not in (self._read(self._root / self._cross_file()) or ""):
            return []  # it says itself where its compiler is
        return [self._program_check(_ARM_COMPILER, "ARM compiler", f"Builds for the {self._title()}")]

    def _sdk_checks(self) -> list[Check]:
        why, sdk = f"Builds for the {self._title()}", pico_sdk.find()
        checks = [] if os.environ.get("PICO_TOOLCHAIN_PATH") else [self._program_check(_ARM_COMPILER, "ARM compiler", why)]
        if sdk is None:
            fix = Typed(pico_sdk.get_command()) if shutil.which("git") else Page(pico_sdk.PAGE)
            own = pico_sdk.brings_its_own(self._cmake_lists())
            return checks if own else [Check("Pico SDK", why, needed=True, fix=fix), *checks]
        if not pico_sdk.has_usb(sdk):
            return [Check("Pico SDK", why, needed=True, problem="its USB part is missing", fix=Typed(pico_sdk.usb_command(sdk))), *checks]
        return [Check("Pico SDK", why, str(sdk), needed=True), *checks]

    def _loader_check(self, board: Board) -> Check:
        return self._program_check(board.loader, LOADERS[board.loader].title, f"Loads the {board.title}")

    def _program_check(self, name: str, title: str, why: str) -> Check:
        return Check(title, why, find(name, outside=[self._root]) or "", needed=True, fix=install(name, package_manager()))

    def _idf_checks(self, board: Board) -> list[Check]:
        why, found = f"Builds for the {board.title} and loads it", esp_idf.find()
        if found is None:
            fix = Typed("eim install") if shutil.which("eim") else install("eim", package_manager())
            return [Check("ESP-IDF", why, needed=True, fix=fix)]
        with self._idf_lock:
            self._idf = None  # a compiler may have been added to it
        try:
            compiler = esp_idf.compiler(board.chip, self.environment()["PATH"])
        except esp_idf.IdfError as error:
            return [Check("ESP-IDF", why, needed=True, problem=str(error), fix=Page(esp_idf.PAGE))]
        whole = Check("ESP-IDF", why, str(found.path), needed=True)
        if compiler is not None:
            return [whole]
        chip = esp_chip(board.chip).title
        fix = Page(esp_idf.PAGE) if found.script else Typed(esp_idf.add_chip(found, board.chip))
        return [whole, Check(f"{chip} compiler", f"Builds for the {board.title}", needed=True, fix=fix)]


def _idf_compilers(text: str | None) -> list[str]:
    """ESP-IDF names the one for C; the one for C++ is beside it."""
    try:
        compiler = pathlib.Path(json.loads(text or "{}")["c_compiler"])
    except (ValueError, KeyError, TypeError):
        return []
    return [str(compiler), str(compiler.with_name(compiler.name.replace("-gcc", "-g++")))]


def _other(board: Board, there: str) -> str:
    return f"nothing was written: the project is for the {board.title}, which has the {board.chip}, and the chip that answers is {there}"


def _help(board: Board, said: Sequence[str], system: str = sys.platform) -> list[str]:
    """For the user to read and do: Candide never does."""
    if board.family == ZEPHYR:
        return []  # what it needs to be loaded is west's, and the board's maker's, to say
    if board.family == ESP32:
        return serial_rights() if system == "linux" and any("ermission denied" in line for line in said) else []
    if any('invalid command name "read_memory"' in line for line in said):
        return ["Candide asks the chip which one it is before it writes, and this OpenOCD cannot: version 0.12 or newer does."]
    first = LOADERS[board.loader].first
    usb = replace(board, usb=board.usb.split(":")[0]) if board.family == RP2 else board  # it has another number while its program runs
    return [*([f"To load it, {first}."] if first else []), *(usb_rights(usb) if system == "linux" and usb.usb else [])]


def serial_rights() -> list[str]:
    group = "uucp" if package_manager() == "pacman" else "dialout"
    return [
        "On Linux an administrator must allow you to use serial ports once. In a terminal:",
        f"  sudo usermod -a -G {group} $USER",
        "Then log out and in again.",
    ]


def _map_of(program: pathlib.Path) -> str:
    """What the linker wrote beside the program when it made it, "" without; not what is left of an older one."""
    for path in (program.with_suffix(".map"), program.with_name(f"{program.name}.map")):
        with contextlib.suppress(OSError, ValueError):
            if abs(path.stat().st_mtime - program.stat().st_mtime) < _TOGETHER:
                return read_regular(path, _MOST_OF_MAP, allow_symlink=False).decode(errors="replace").replace("\r\n", "\n")
    return ""
