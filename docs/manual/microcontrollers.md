# Microcontrollers

STM32, ESP32, Raspberry Pi Pico, Arduino, and what PlatformIO or Zephyr builds.

## Building and loading

To build a program for a board and put it on the board, make the project with "New Project… > Microcontroller board", which asks for the
board and the language. Ctrl+B sets the build folder up the first time, builds, and says how much of the flash and the RAM is used; errors go
to Problems. "Build > Load into the Board" builds, then writes the program to the board's flash, where it takes the place of the one before,
and starts it.

"Run > Profile > What Fills a Program…" says by what the flash and the RAM are used. "Run > Profile > Stack of a Program…" says how large a
task's stack must be ([Profiles](tests-and-runs.md#profiles)).

"File > Set Up Tools…" says what is missing and how to get it. The FPGA tools it downloads are one copy for all projects, in
`~/.local/share/candide/oss-cad-suite` on Linux and macOS. Several of them do not run in a folder with a space in its name.

### Before an STM32 is written

Before an STM32 is written, OpenOCD (0.12 or newer) asks the chip which one it is: when it is not the project's, nothing is written and
Candide says which one answers. This matters most for the two H7 boards, whose chips are fed in different ways: the program of one can lock
the other. By its own USB, the Black Pill's chip only says how much flash it has.

### Debug on the board

"Debug > Debug on the Board" builds, writes the program and stops it before its first instruction: Continue goes to your breakpoints, and the
Debug panel shows the variables, as for any program. Stop lets the board run on by itself.

OpenOCD speaks to the chip, and gdb has to be one made with Python (`arm-none-eabi-gdb-py3` in some toolchains). The boards:

- **The Discovery kits and the Nucleos** have what it takes on them.
- **The ESP32-S3, C3, C6 and S31** have it too, by their own USB port.
- **The Black Pill** needs an ST-LINK.
- **A Pico** needs a Raspberry Pi Debug Probe.

While a program is debugged on a board, the conditions of breakpoints, the log points and the watches only read: no call and no change, a hit
count is a plain number. What you type in the debug console is yours. OpenOCD opens no port on your computer.

### The chip's registers by name

To see the chip's registers by name, take the offer "Get it" when you debug on a board of an STM32, an ESP32 or a Pico: Candide fetches the
SVD file its maker publishes, from the collection [cmsis-svd-data](https://github.com/cmsis-svd/cmsis-svd-data), once for all your projects.
Or put such a file anywhere in the project (`STM32F7x6.svd` for an STM32F746): it goes first.

"Peripherals", under the variables, then has each peripheral, its registers and their fields. Only the registers of a peripheral you open are
read, since reading some changes them.

### When the program goes wrong

When a program on an STM32 or a Pico goes wrong (a HardFault), the debugger stops at once, on the line that did it, and says why:
"it read or wrote where there is nothing, at 0x50000000", "it divided by zero", "its stack is full". With FreeRTOS, "Tasks of FreeRTOS",
under the variables, has its tasks: which one runs, which wait, their priority, and the bytes of its stack each never used (when the kernel
fills them: `INCLUDE_uxTaskGetStackHighWaterMark`).

Without the debugger, a board that writes addresses as it crashes, as an ESP32's "Backtrace: 0x400d1234:…", has each followed by its function
and its line in the Board panel. They are those of the program as last built: load it again after a build.

### STM32

An STM32 project is built with Meson and `arm-none-eabi-gcc`, with a start-up file, a memory layout and a `board.h` short enough to read;
nothing of ST's is downloaded. OpenOCD loads the boards that have an ST-LINK. The Black Pill has none: `dfu-util` loads it by its own USB
port, once BOOT0 is held while NRST is pressed.

### ESP32

An ESP32 project uses [ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/get-started/), which you install once. Candide
finds it by `IDF_PATH`, by Espressif's installer, or in `~/esp`, and builds in its environment: no terminal to prepare. With several boards
plugged in, open the serial port of the one to load in the Board panel.

### Raspberry Pi Pico and Pico 2

The [Pico SDK](https://github.com/raspberrypi/pico-sdk) is found by `PICO_SDK_PATH`, in `~/pico/pico-sdk` or where the Visual Studio Code
extension puts it, with CMake, `arm-none-eabi-gcc` and `picotool`. `picotool` loads the board: hold BOOTSEL while you plug it in the first
time; the program made here lets the next ones in without the button. The build also leaves a `.uf2` file, to copy to the drive the board
shows with BOOTSEL held.

### Zephyr

A Zephyr project is an application, a `CMakeLists.txt` that asks for Zephyr with `find_package(Zephyr ...)`, or a repository made from
Zephyr's example-application, whose program is in `app/`. A mistake in `prj.conf` or in an overlay of the devicetree is shown at its line,
and so is an option that Zephyr leaves out because something it needs is not on.

It is built once Zephyr is found: by `ZEPHYR_BASE`, in the west workspace the project is in, or in `~/zephyrproject` as the documentation
makes it. "Build > Build for a Board…" lists the boards that `west boards` knows, with their processors and revisions and the project's own
in its `boards/` folder, and sets a build folder up for the one you pick: `build`, or `build-<board>` when `build` is there for another board.

For `native_sim`, Zephyr's board that is this computer, "Run" and "Debug" start the program as any other. For a `qemu_…` board, running the
target `run_qemu` starts it in the emulator, and debugging it stops it there before its first instruction, with its console among the
debugger's lines.

The Python environment beside `.west` gives the build its programs, and the Zephyr SDK builds them; else an `arm-none-eabi-gcc` with
`ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb` and `GNUARMEMB_TOOLCHAIN_PATH` does. "Build > Load into the Board" writes the program with `west flash`,
which asks the board's maker how. A board Candide has a file for, as a Nucleo or a Pico, is loaded and debugged as the others are.

### Arduino

Any folder with a sketch, `blink/blink.ino`, is built and loaded by [arduino-cli](https://arduino.github.io/arduino-cli/latest/installation/).
The first build asks for the board, those plugged in first; `sketch.yaml` keeps it, and "Build > Board…" changes it.

When the board's compiler or a library (`DHT.h`) is missing, one line offers to install it and to build again. "Build > Arduino Library…"
lists all those of Arduino's catalogue, the most used first, and "Arduino Examples…" opens those of the libraries you have, to copy from.

A folder with a `library.properties` is a library: its example sketches are what is built, against the library's own files, and
"Build > Sketch…" says which one. Its board and what is built are kept in Candide's own `.candide` folder: no file of the library changes.

The Board panel listens to the serial port at the speed of the sketch's `Serial.begin`. With several boards plugged in, open the port of the
one to load there.

With [arduino-language-server](https://github.com/arduino/arduino-language-server/releases) and `clangd` on your `PATH`, a sketch has
completion, errors while you type and jumps to definitions, for the board the sketch names, once the folder is trusted. The `.cpp` and `.h`
files beside it need only `clangd`.

### PlatformIO

Any folder with a `platformio.ini` is built and loaded by [pio](https://platformio.org/install). "Build > Board…" lists the environments of
the file and keeps the one you pick for the project, without writing it in `platformio.ini`; `default_envs` chooses when none is picked. A
folder that only holds such projects offers to open one of them.

Ctrl+B builds that environment and says how full the flash and the RAM are; errors go to Problems, but not the warnings of the libraries
below `.pio`. "Build > Load into the Board" writes the program to the board's flash, through the port open in the Board panel, else the only
one plugged in. The Board panel listens at the speed of the environment's `monitor_speed`.

With `clangd` on your `PATH`, the C and C++ files have completion and errors while you type after the first build. The tests of the
`test/test_*` folders run on this computer, in the chosen environment when its platform is `native`, else in the first native one:
"Run > Run All Tests", the Tests panel, or one test at the cursor. A test runs its whole suite, and a failed check is marked on its line.

Nothing runs in a folder you have not trusted: a `platformio.ini` may run Python scripts. Set Up Tools looks for `pio` on your `PATH` and
says how to get it.

### board.toml

`board.toml` makes a Meson or CMake project one for a board:

```toml
board = "nucleo_f446re"  # one of Candide's, or yours
cross = "cross.ini"  # the cross file the first build folder is set up with, if any
program = "blink"  # which one to load, when the project makes several
```

Without it, an ESP-IDF project is recognised by its `CMakeLists.txt` and its `sdkconfig`. A project of the Pico SDK is recognised by its
`CMakeLists.txt` and its `PICO_BOARD`. A firmware for several boards is recognised by its `boards/<name>` folders and a Meson option `board`,
where the names are Candide's.

For a board of your own with an STM32, name the chip in place of the board, and the probe when it is no ST-LINK:

```toml
chip = "STM32F446RE"
probe = "jlink"  # or "cmsis-dap"
```

### STM32CubeMX and STM32CubeIDE projects

A project of STM32CubeMX or STM32CubeIDE needs no `board.toml`, whether CMake or its Makefile builds it: the chip is read in its `.ioc` file,
or in the name of its linker script: `STM32F746NGHx_FLASH.ld`, or `stm32f429.ld` when the script says how large the flash is. Its programs
are loaded and debugged through an ST-LINK.

### A project that only STM32CubeIDE builds

A project that only STM32CubeIDE builds (a `.cproject`, and neither CMake nor a Makefile) gets an offer when you open it. "Write them", or
"Build > Write CMake Files…" later, writes a `CMakeLists.txt` and `cmake/gcc-arm-none-eabi.cmake`, with the sources, the folders, the flags
and the linker script of its Debug configuration, and the definitions and the optimization of both Debug and Release.

They are yours to change: Candide writes them once, never over a file that is there, and STM32CubeIDE goes on as before. What is to check, as
a folder that is on another computer, is in their first lines. Of a repository with many such projects, as those of ST's examples, open the
folder of one.

### Keil µVision projects

A project of Keil µVision (a `.uvprojx`, or the older `.uvproj`) gets the same offer. µVision itself runs on Windows only, and many makers of
boards hand out such projects for STM32 and GD32 chips.

Candide writes the `CMakeLists.txt` in the folder that holds the project's file, its sources and its include folders. It is written with
`cmake/keil.h` read before each file (the words of ARM's compiler, which GCC does not have), the script of the linker the memories of the
chip make, and the startup file in the words of GCC when the project has one.

What GCC cannot build is left out, and the CMakeLists.txt says so: another file of ARM's assembler, a scatter file, the parts of Keil's own
packages, options of ARM's compiler, and FreeRTOS's port for ARM's compiler. The one of GCC is taken when the project has it.

### A board file of your own

A board is a file of plain data. For another one of your own, copy [one of Candide's](../../src/candide/boards/mcu) into `boards/mcu/` beside
your `settings.toml`.

For a Black Pill with an ST-LINK on its four pins, copy `blackpill_f411.toml` there and write in it `usb = "0483:3748"`, `loader = "openocd"`
and `scripts = ["interface/stlink.cfg", "target/stm32f4x.cfg"]`. `debug` names OpenOCD's files to debug a board with, when they are not those
that load it.

Agents: a request to load always waits for your yes, one to debug on the board asks each time, and what an agent evaluates only reads: no call, no change.

## MicroPython

To run a file on the board, open a folder whose files are written in MicroPython, for a Pico or an ESP32: nothing to build, nothing to set up.
Plug the board in, open the file, and "Run > Run File" runs it on the board, as the board runs it: its `print` is in the Run panel, its
traceback too, with the names of your files. "Run > Stop" stops it there (on Windows it only ends the connection).

A program that asks for something with `input()` runs in the Terminal panel, where your keys go to the board. Turn "Run it in the Terminal panel"
on in "Run > Run Options…".

A file of the same project that is written for this computer runs here as before. It is one of the tests or the examples that imports no
module of the board, or one that imports what only a computer has (`argparse`, `subprocess`, `numpy`…).

### Load the project into the board

"Build > Load into the Board" copies the project to the board, where it starts when the board is plugged in again. A file of the project that
you have not saved is saved first, by the window, as before a build. What is copied, and what is left out:

- **Copied**: the program and what may be its data, whether it reads it or not, at their paths in the project: `.py` and `.mpy` files and
  `.json`, `.txt`, `.csv`, `.html`, `.css`, `.js`, `.bin`, `.dat`, `.raw`, `.bmp`, `.pbm`, `.ppm`, `.png`, `.jpg`, `.gif`, `.ico`, `.wav`,
  `.mid`, `.fnt`, `.pf`, `.xml`, `.svg`, `.yaml`, `.toml`, `.ini`, `.cfg`, `.der` and `.crt` ones.
- **The base**: a folder `src/` that holds the `main.py`; its own paths go to the board's top.
- **Left out**: the tests, the examples, the documentation, the build folders, the virtual environments, anything behind a name that begins
  with a dot, the `.pyi`, `.key` and `.pem` files, and what lies at the top of the base for this computer alone (`setup.py`, `conftest.py`,
  `requirements.txt`, `package.json`, `test_*.py`…).
- **The limit**: more than 500 files, or 4 MB, is more than a board takes; Candide says so, and copies nothing.

### How Candide knows a project is for a board

Candide knows a file for a board by what it imports at its top level: `machine`, `rp2`, `esp32`, `utime`, `framebuf` or another module only a
board has. The project is for a board when its `main.py` or `boot.py` is such a file, or a third of its Python files, its tests and examples
left out.

What such a file imports is followed through the project, so a `main.py` that imports `sensor` which imports `machine` is enough. A module
the project has itself (`machine.py`) is its own, and says nothing.

A project that another plugin builds for a board keeps its board: one with a `platformio.ini`, an `idf_component.yml` or a sketch. In one
with a `CMakeLists.txt`, a `Makefile`, a `Cargo.toml` or a `meson.build` only the `main.py` or `boot.py` tells. A board appears in the Board
panel as soon as such a file is written and saved.

### The port, with mpremote

The board is reached with [mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html), which Candide installs for itself in
one click: "File > Set Up Tools…" names it when it is missing. With several boards plugged in, open the port of the one to load in the Board
panel; without one, the port of a usual board is taken, else the only one. A port that may not be opened, on Linux, is said with the line
that allows it once.

### The board's names in the editor

No language server knows the names of the board's modules by itself: it marks `time.sleep_ms` as wrong, and completes nothing after
`machine.`. Candide offers to get them above the files of a project for a board, "Get Them": a small free download of the type stubs of that
kind of board (`micropython-rp2-stubs` for a Pico, and one for an ESP32 and one for a pyboard), from PyPI, in Candide's own data folder.

With them the editor knows the board's modules and completes them. The whole project is then read with the board's standard library: in a
file that is for this computer, only mistakes of the syntax and names that are not defined are shown.

Without the download, the editor shows no more than that in the files for the board. A project that brings its own names (a `typings/`
folder, or pyright settings that say where they are) is offered nothing, and its own are used. Modules in the project's `lib/` folder are
found, as the board finds them.
