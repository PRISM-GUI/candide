# FPGA and microcontrollers

## FPGA modules

Open a folder with VHDL or Verilog files: that is enough. Candide finds the test benches (the modules without a port), the top module (the
one no other uses), and the files each of them needs. In a folder you trust, a mistake is shown in Problems as soon as the file is saved, in
the words of slang for Verilog and of GHDL for VHDL; Verilator adds what is allowed but seldom meant, as a `=` in a block at a clock's edge.

- "Run > Simulate" (F5) runs the test bench. When there is none yet, one line offers to write it; "Run > New Test Bench" does it for the
  module of the shown file: its clock, its reset, all its ports, and where to say what you expect.
- "Build > Board…" asks which board the design is for. It writes the file that says which pin is which port, by the ports' names: `clk`,
  `led`, `leds[3:0]`, `button`, `reset`, `switch`, `uart_tx`, `uart_rx`. A port it does not know is left there with a question.
- "Build > Load into the Board" then does the rest.

Test benches may be written in Python with [cocotb](https://www.cocotb.org): a file with `@cocotb.test()` is one, for Verilog and VHDL alike, with no
Makefile to write. Each of its tests is a row of the Tests panel, under the name of the file, with its result, its line and its own time, and one runs
alone; a test written for several cases (`@cocotb.parametrize`) shows each of them from the first run on. The module it drives is the one the file is
named after (`test_fifo.py` drives `fifo`), the one a Makefile beside it names, or
the top one. A failed `assert` is marked on its line, and the cursor of the waves is at its time. The FPGA tools bring cocotb; when the project's own
Python environment has it, that one runs. pytest leaves these files alone, and its tests show beside them.

A large design in VHDL has libraries: `library maths; use maths.filters.all;`. Files in a folder called `maths` are in that library, and so are those whose
modules or packages the code names with it, as `maths.fir`. When that is not enough, `fpga.toml` says it, with patterns as in `sources`:

```toml
[libraries]
maths = ["third_party/filters/*.vhd"]
```

Simulation, proofs, the diagram, the bitstream and the language server all follow it. A library that is not in the project, as the chip maker's `unisim`, is said once
in each file that asks for it, without all that follows from it. Synopsys's `std_logic_unsigned` and shared variables are taken, as other tools do.

A module whose code has `assert` or `cover` can be proved: "Run > Prove Assertions" asks SymbiYosys whether any way of driving the inputs, one
no test bench thought of included, makes an assertion false. When one does, Problems says at which step, and the Waves tab shows the shortest way there. A
`cover` that is reached shows how; one that never is, is an error. The proofs are in the Tests panel too, as "prove fifo".

```systemverilog
always_ff @(posedge clk) begin
  fits: assert (count <= 4);
  fills: cover (full);
end
```

In VHDL these are PSL, in the code or behind `-- psl`: `fits : assert always count <= 4;`. The code between `` `ifdef FORMAL `` and `` `endif `` is
read. The free tools do not read the `|->` and `|=>` of SystemVerilog: write `if ($past(push)) assert (...)` in a block at the clock's edge; Candide says so on
the line. A proof looks at 20 steps of the clock, then tries for all of them; `proof_steps = 50` in `fpga.toml` looks further. A project's own `.sby` files
are run as they are. A design in both VHDL and Verilog is not proved yet.

One click installs what knows the code as you type: slang-server for Verilog and SystemVerilog, vhdl_ls for VHDL. Go to Definition from an
instance to its module, all the uses of a signal, renaming a port in every file, completion, and on hover the type of a wire and what drives
it. Neither needs a list of files: vhdl_ls wants a `vhdl_ls.toml`, and Candide keeps one outside the project unless yours has its own.
"Format File" lays the code out: VHDL with the GHDL of the FPGA tools, Verilog with verible, which the settings install.

A file `fpga.toml` says what cannot be found, as a top module when there are several (`top = "counter"`), or everything, which New Project does:

```toml
top = "counter"
sources = ["src/**/*.vhd"]
tests = ["test/*_tb.vhd"]
stop = "1 ms"  # a simulation that does not end by itself is stopped there
```

A test bench is a module of the `tests` files that has no port. "Run > Simulate" (F5) runs the one in the shown file, else the
last one. "Build" (Ctrl+B) compiles them all without running them. A Verilog test bench needs no `$dumpfile`: Candide adds it. It may use
modules in VHDL: GHDL turns those into Verilog first, with the generics it gives them, and the wires GHDL adds are in a group of their own, `made_by_GHDL`.

In the Waves tab: a click puts the cursor, and each signal's value at that time is beside its name; Shift and a click, or M at the cursor, puts a
second one, and the time between the two is written. Dragging moves, the wheel zooms where the pointer is. Up and Down select a signal, Left and Right
go to its change before and to the next one; R changes how its values are written (by the names the code gives them, as the states of a machine, hexadecimal, decimal, signed, binary, octal, letters); Delete takes it
off. Signals are below the name of their module; drag a name to put it elsewhere, a module's to move all it has. The tree on the left has every
signal, with a filter; a tick shows it. The right-click menu has the same, and more: Go to Code, Draw as a Curve (a filter's output, a counter),
Colour…, Go to a Value… (a list of all the values it takes), Zoom between the Cursors. Your choices stay when you simulate again and when you open the project again.
"Show in Waves", in the code's right-click menu, shows the signal under the caret; C in the waves, or a double click in the tree, goes to its code,
for the waves of a file too when the folder has the sources; when several modules have a signal of that name and it is not known which is meant, a list asks.
A `.vcd` file made by another program opens there too, from Files, in any project, and is read again when it changes; so does an `.fst` file where
`fst2vcd` is installed (GTKWave has it, and so have the FPGA tools of Set Up Tools).

To see what a change did, simulate again and choose "Compare > …, the run before": a signal that differs has the one of that run below it, grey, and is red
where they are apart. The cursor goes to the first difference; D goes to the next one, Shift+D back; the right-click menu adds the signals that differ. Any
two waves compare: another test bench's, or another file's. The button with their name lists all those there are: the simulations,
the run before of each, each simulation of a Python file that has several, and the files you opened.

Agents prove with `fpga.prove`, simulate with `fpga.simulate` and read the waves as text with `fpga.waves`, those of another program's file with `fpga.waves(file=...)`;
`against="counter_tb, the run before"` tells them what differs and when.

### Amaranth and LiteX

A Python project whose `pyproject.toml` asks for `amaranth`, `litex` or `migen` is one too, without a `fpga.toml`: its test benches are the
files that run a simulation (`Simulator(…)` or `run_simulation(…)`), and its design is the only module that no other uses. When there are several,
Candide says so and does not choose: a `fpga.toml` does, with `top` and `sources` as above, and `tests = ["test/*_sim.py"]`.

They run in the project's own Python environment ("Run > Python Environment…" makes it), in a folder you trust. A test bench needs not write
its waves: Candide does, up to the first simulation that fails; `stop` counts there only when the file says it. Without a board, "Build" makes
the design and says what is wrong in it.

"View > Block Diagram" draws the top module, read by GHDL and Yosys: the modules in it with their ports, the logic written between them,
the blocks of the chip, and the wires. Double-click a module to go in, "Back" to come out; choose a box and
"Code" to go to its line. Click a wire to read what it carries; "Waves" shows it in the last simulation. "Show in Block Diagram", in the
code's right-click menu, opens the diagram at the module under the caret. Clocks and resets go everywhere, so they are written on the ports (`clk = fast`) and not drawn, but for a clock to what reads it as data. The diagram
follows the files as you save them. A design may be in both VHDL and Verilog, one using the other: the diagram and the bitstream have both. Agents read the same as text with `fpga.blocks`.

Double-click the logic of a module to see its schematic: registers, choices, sums and memories, with what is wired to each. A register that keeps a
state is marked "state machine"; double-click it to see the states, by the names the code gives them, and what leads from one to the
other. "Code" opens the lines the chosen box comes from.

A design made with LiteX shows its system first: the processor, the memories, the peripherals with their class, interrupt and registers, and
the address of each. Double-click a peripheral to go into its module. "System" off shows the top module instead, box by box. Agents, and whoever
writes the program, read the whole map with `fpga.soc`.

### Where the design is on the chip

Once a project was built for a board, "View > Chip" shows where nextpnr put it: each cell is a box in its tile, registers on the right, in
the colour of its module. The red line is the slowest path, the one that limits the clock, along the wires nextpnr gave it (on a chip that is neither an ECP5 nor a Gowin, through the tiles they pass); the "Slowest Paths" list says how long each step of
it takes, and a double click on one opens its line. With several clocks it offers a path of each, the nearest to its limit first, then those between clocks and to the pins; "Used" says how much of the chip is taken, kind by kind. The whole chip is drawn behind the cells, tile by tile, in quiet colours, so that one sees where its blocks of memory, its multipliers, its pins and its clock lines are, and how much of the chip the design leaves empty; each row of "Used" takes the colour of its kind. A click on an empty tile says what the chip has there ("X4 Y22: an empty block of memory"). A click on a cell says what it is, draws the wires it drives, and "Code" opens its line; a click on a module, in the
list, lights its cells. "Show on the Chip", in the code's right-click menu, lights what the line under the caret became, and in
the one of a box of the block diagram the cells of that module. A right click on a cell goes the other way, to its box. The wheel zooms, a
double click shows the whole chip. Agents read the modules' sizes and the slowest path with `fpga.chip`.

Each build is compared with the one before: "Change", in the lists of the modules and of what is used, says how many cells more or less, the
title how slow the slowest path was, and the line said when a build ends the logic and the clock, as in "1.4 % of the chip's logic (+192) used,
clock up to 98 MHz (25 needed, 100 before)".

### Boards

Three more lines of `fpga.toml` name the board; "Build > Board…" and "New Project… > FPGA board" write them:

```toml
board = "ulx3s"  # or tangnano20k, gatemate_evb, icebreaker, icestick, ice40_hx8k, upduino
chip = "12F"  # for a board sold with several
pins = "pins/ulx3s.lpf"  # which pin is which port of the top module: a .cst, .lpf, .ccf or .pcf file, as nextpnr reads it
```

When the project already has one such file for the board's family of chips, "Board…" names it and writes none.

In Python the board can be described there instead, and "Board…" writes `board.py` beside the design: `platform = "board:Platform"` is what makes the description, a class or a function without
arguments, in the project's `board.py` or in a package (`"amaranth_boards.ulx3s:ULX3S_85F_Platform"`). Amaranth knows no chip of GateMate:
there its top module has ports, and `pins` names their file. The template has all of it. LiteX has no description of the iCEstick nor of the iCE40-HX8K board. LiteX comes from its own releases on
GitHub, since those on PyPI are old; its processor needs a RISC-V GCC too, which Set Up Tools looks for.

"Build" then also makes the bitstream, in `build/board`, and says how much of the chip is used and how fast the clock could be; what Yosys
and nextpnr say goes to Problems. "Build > Load into the Board" builds and writes the chip's memory: the design runs until the power goes
off. On an iCEBreaker, an iCEstick or a UPduino the USB reaches the flash only, so that "Load into the Board" writes it, and the design stays. "Write to Flash…" asks first, and takes the place of what the board starts with. An agent's request to load or to write the
flash always waits for your yes, also when you let it work without asking. On Linux the board's USB must be allowed once: when it does not answer,
the Build console shows the lines to run.

The Board panel, on the right, is there in a project that has a board: which one, whether it is plugged in (on Linux, which tells it), Build, Load
and Write to Flash, how full the chip was at the last build, and its serial port. "Open" shows what the board writes there; the port of the board is
chosen for you, and its speed is 115200 unless you pick another. What you type below is sent with Enter; the button beside it says what follows the line (CR, LF, both or nothing), and a click takes the next one. The port is given up while the board is
loaded, and opened again when it comes back. Agents read what came with `board.serial`; they cannot open the port.

When the board writes numbers, a "Curves" button draws them as they come: `temperature:21.3,humidity:40`, `21.3 40` or `temperature: 21.3 °C`, a line
at a time, each name its curve. Lines that say anything else are left out of the drawing.

A board is a file of plain data. For one of your own, copy
[one of Candide's](../../src/candide/boards) into `boards/` beside your `settings.toml`; `family` is `gowin`, `ecp5`, `gatemate` or `ice40`, and `pins`
says which pins are its clock, LEDs, buttons, switches and serial port, so that "Board…" can wire them.

## Microcontrollers

"New Project… > Microcontroller board" asks for the board and the language. Ctrl+B sets the build folder up the first time, builds,
and says how much of the flash and the RAM is used; "Run > Profile > What Fills a Program…" says by what, and "Run > Profile > Stack of a Program…" how large a
task's stack must be ([Profiles](tests-and-runs.md#profiles)). Errors go to Problems. "Build > Load into the Board" builds, then writes the program to
the board's flash, where it takes the place of the one before, and starts it. An agent's request to load always waits for your yes.
"File > Set Up Tools…" says what is missing and how to get it. The FPGA tools it downloads are one copy for all projects,
in `~/.local/share/candide/oss-cad-suite` on Linux and macOS: several of them do not run in a folder with a space in its name.

Before an STM32 is written, OpenOCD (0.12 or newer) asks the chip which one it is: when it is not the project's, nothing is written and Candide
says which one answers. This matters most for the two H7 boards, whose chips are fed in different ways: the program of one can lock the other.
By its own USB, the Black Pill's chip only says how much flash it has.

"Debug > Debug on the Board" builds, writes the program and stops it before its first instruction: Continue goes to your breakpoints, and the Debug
panel shows the variables, as for any program. Stop lets the board run on by itself. OpenOCD speaks to the chip, and gdb has to be one made with
Python (`arm-none-eabi-gdb-py3` in some toolchains). The Discovery kits and the Nucleos have what it takes on them, and so do the ESP32-S3, C3, C6 and
S31, by their own USB port. The Black Pill needs an ST-LINK, a Pico a Raspberry Pi Debug Probe. An agent asks each time.
While a program is debugged on a board, the conditions of breakpoints, the log points, the watches and what an agent evaluates only read: no
call and no change, a hit count is a plain number. What you type in the debug console is yours. OpenOCD opens no port on your computer.

To see the chip's registers by name, take the offer "Get it" when you debug on a board of an STM32, an ESP32 or a Pico: Candide fetches the SVD file its maker
publishes, from the collection [cmsis-svd-data](https://github.com/cmsis-svd/cmsis-svd-data), once for all your projects. Or put such a file anywhere in the project
(`STM32F7x6.svd` for an STM32F746): it goes first. "Peripherals", under the variables, then has each peripheral, its registers and their fields. Only the registers of a peripheral you open are read, since reading some changes them.

When a program on an STM32 or a Pico goes wrong (a HardFault), the debugger stops at once, on the line that did it, and says why: "it read or wrote where there
is nothing, at 0x50000000", "it divided by zero", "its stack is full". With FreeRTOS, "Tasks of FreeRTOS", under the variables, has its tasks: which one runs, which
wait, their priority, and the bytes of its stack each never used (when the kernel fills them: `INCLUDE_uxTaskGetStackHighWaterMark`).

Without the debugger, a board that writes addresses as it crashes, as an ESP32's "Backtrace: 0x400d1234:…", has each followed by its function and its line in the
Board panel. They are those of the program as last built: load it again after a build.

- **STM32**: Meson and `arm-none-eabi-gcc`, with a start-up file, a memory layout and a `board.h` short enough to read; nothing of ST's is
  downloaded. OpenOCD loads the boards that have an ST-LINK. The Black Pill has none: `dfu-util` loads it by its own USB port, once BOOT0
  is held while NRST is pressed.
- **ESP32**: [ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/get-started/), which you install once. Candide finds it by
  `IDF_PATH`, by Espressif's installer, or in `~/esp`, and builds in its environment: no terminal to prepare. With several boards plugged
  in, open the serial port of the one to load in the Board panel.
- **Raspberry Pi Pico and Pico 2**: the [Pico SDK](https://github.com/raspberrypi/pico-sdk), found by `PICO_SDK_PATH`, in `~/pico/pico-sdk` or
  where the Visual Studio Code extension puts it, with CMake, `arm-none-eabi-gcc` and `picotool`. `picotool` loads the board: hold BOOTSEL while
  you plug it in the first time; the program made here lets the next ones in without the button. The build also leaves a `.uf2` file, to copy
  to the drive the board shows with BOOTSEL held.
- **Zephyr**: an application, a `CMakeLists.txt` that asks for Zephyr with `find_package(Zephyr ...)`, or a repository made from Zephyr's
  example-application, whose program is in `app/`. A mistake in `prj.conf` or in an overlay of the devicetree is shown at its line, and so is an
  option that Zephyr leaves out because something it needs is not on. It is built once Zephyr is found: by
  `ZEPHYR_BASE`, in the west workspace the project is in, or in `~/zephyrproject` as the documentation makes it. "Build > Build for a
  Board…" lists the boards that `west boards` knows, with their processors and revisions and the project's own in its `boards/` folder, and sets a build folder up for the one you pick:
  `build`, or `build-<board>` when `build` is there for another board. For `native_sim`, Zephyr's board that is this computer, "Run" and "Debug"
  start the program as any other; for a `qemu_…` board, running the target `run_qemu` starts it in the emulator, and debugging it stops it there before its first instruction, with its console among the debugger's lines. The Python environment beside `.west` gives the build its
  programs. The Zephyr SDK builds the programs, else an `arm-none-eabi-gcc` with `ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb` and
  `GNUARMEMB_TOOLCHAIN_PATH`. "Build > Load into the Board" writes the program with `west flash`, which asks the board's maker how,
  and a board Candide has a file for, as a Nucleo or a Pico, is loaded and debugged as the others are.
- **Arduino**: any folder with a sketch, `blink/blink.ino`, built and loaded by
  [arduino-cli](https://arduino.github.io/arduino-cli/latest/installation/). The first build asks for the board, those plugged in first;
  `sketch.yaml` keeps it, and "Build > Board…" changes it. When the board's compiler or a library (`DHT.h`) is missing, one line offers to install it and
  to build again. "Build > Arduino Library…" lists all those of Arduino's catalogue, the most used first, and "Arduino Examples…" opens those of the
  libraries you have, to copy from. A folder with a `library.properties` is a library: its example sketches are what is built, against the
  library's own files, and "Build > Sketch…" says which one. Its board and what is built are kept in Candide's own `.candide` folder: no file of the library changes. The
  Board panel listens to the serial port at the speed of the sketch's `Serial.begin`. With several boards plugged in, open the port of the one to load there.
  With [arduino-language-server](https://github.com/arduino/arduino-language-server/releases) and `clangd` on your `PATH`, a sketch has
  completion, errors while you type and jumps to definitions, for the board the sketch names, once the folder is trusted. The `.cpp` and `.h` files
  beside it need only `clangd`.
- **PlatformIO**: any folder with a `platformio.ini`, built and loaded by [pio](https://platformio.org/install). "Build > Board…" lists the
  environments of the file and keeps the one you pick for the project, without writing it in `platformio.ini`; `default_envs` chooses when none
  is picked. A folder that only holds such projects offers to open one of them. Ctrl+B builds that environment and says how full the flash and the RAM are; errors go to Problems, but not the warnings of the
  libraries below `.pio`. "Build > Load into the Board" writes the program to the board's flash, through the port open in the Board panel, else
  the only one plugged in. The Board panel listens at the speed of the environment's `monitor_speed`. With `clangd` on your `PATH`, the C and C++ files
have completion and errors while you type after the first build. The tests of the `test/test_*` folders run on this computer, in the chosen environment when
its platform is `native`, else in the first native one: "Run > Run All Tests", the Tests panel, or one test at the cursor. A test runs its whole suite, and a
failed check is marked on its line. Nothing runs in a folder you have not
  trusted: a `platformio.ini` may run Python scripts. Set Up Tools looks for `pio` on your `PATH` and says how to get it.

`board.toml` makes a Meson or CMake project one for a board:

```toml
board = "nucleo_f446re"  # one of Candide's, or yours
cross = "cross.ini"  # the cross file the first build folder is set up with, if any
program = "blink"  # which one to load, when the project makes several
```

Without it, an ESP-IDF project is recognised by its `CMakeLists.txt` and its `sdkconfig`, one of the Pico SDK by its `CMakeLists.txt` and its
`PICO_BOARD`, and a firmware for several boards by its
`boards/<name>` folders and a Meson option `board`, where the names are Candide's.

For a board of your own with an STM32, name the chip in place of the board, and the probe when it is no ST-LINK:

```toml
chip = "STM32F446RE"
probe = "jlink"  # or "cmsis-dap"
```

A project of STM32CubeMX or STM32CubeIDE needs no `board.toml`, whether CMake or its Makefile builds it: the chip is read in its `.ioc` file, or in the name of
its linker script: `STM32F746NGHx_FLASH.ld`, or `stm32f429.ld` when the script says how large the flash is. Its programs are loaded and debugged through an ST-LINK.

A project that only STM32CubeIDE builds (a `.cproject`, and neither CMake nor a Makefile) gets an offer when you open it: "Write them", or "Build > Write CMake Files…" later, writes a `CMakeLists.txt` and `cmake/gcc-arm-none-eabi.cmake`, with the sources, the folders, the flags and the linker script of its Debug
configuration, and the definitions and the optimization of both Debug and Release. They are yours to change: Candide writes them once, never over a file that is there, and STM32CubeIDE goes on as before. What is
to check, as a folder that is on another computer, is in their first lines. Of a repository with many such projects, as those of ST's examples, open the folder of one.

A project of Keil µVision (a `.uvprojx`, or the older `.uvproj`) gets the same offer. µVision itself runs on Windows only, and many makers of
boards hand out such projects for STM32 and GD32 chips. Candide writes the `CMakeLists.txt` in the folder that holds the project's file, its sources
and its include folders, with `cmake/keil.h` read before each file (the words of ARM's compiler, which GCC does not have), the script of the linker
the memories of the chip make, and the startup file in the words of GCC when the project has one. What GCC cannot build is left out, and the CMakeLists.txt says
so: another file of ARM's assembler, a scatter file, the parts of Keil's own packages, options of ARM's compiler, and FreeRTOS's port for ARM's compiler
(the one of GCC is taken when the project has it).

A board is a file of plain data. For another one of your own, copy
[one of Candide's](../../src/candide/boards/mcu) into `boards/mcu/` beside your `settings.toml`. For a Black Pill with an ST-LINK on its four pins, copy
`blackpill_f411.toml` there and write in it `usb = "0483:3748"`, `loader = "openocd"` and `scripts = ["interface/stlink.cfg", "target/stm32f4x.cfg"]`. `debug` names
OpenOCD's files to debug a board with, when they are not those that load it.

## MicroPython

Open a folder whose files are written in MicroPython, for a Pico or an ESP32: nothing to build, nothing to set up. Plug the board in, open
the file, and "Run > Run File" runs it on the board, as the board runs it: its `print` is in the Run panel, its traceback too, with the
names of your files, and "Run > Stop" stops it there (on Windows it only ends the connection). A program that asks for something with `input()` runs in the
Terminal panel, where your keys go to the board: turn "Run it in the Terminal panel" on in "Run > Run Options…". A file of the same project that is written for this computer runs here as before: one of the tests or the examples that imports no module
of the board, or one that imports what only a computer has (`argparse`, `subprocess`, `numpy`…).

"Build > Load into the Board" copies the project to the board, where it starts when the board is plugged in again. What is copied is
the program and what may be its data, whether it reads it or not, at their paths in the project: `.py` and `.mpy` files and `.json`, `.txt`, `.csv`, `.html`, `.css`,
`.js`, `.bin`, `.dat`, `.raw`, `.bmp`, `.pbm`, `.ppm`, `.png`, `.jpg`, `.gif`, `.ico`, `.wav`, `.mid`, `.fnt`, `.pf`, `.xml`, `.svg`, `.yaml`,
`.toml`, `.ini`, `.cfg`, `.der` and `.crt` ones. A folder `src/` that holds the `main.py` is the base: its own paths go to the board's top. Left out: the tests, the
examples, the documentation, the build folders, the virtual environments, anything behind a name that begins with a dot, the
`.pyi`, `.key` and `.pem` files, and what lies at the top of the base for this computer alone (`setup.py`, `conftest.py`,
`requirements.txt`, `package.json`, `test_*.py`…). More than 500 files, or 4 MB, is more than a board takes: Candide says so, and
copies nothing. A file of the project that you have not saved is saved first, by the window, as before a build.

Candide knows a file for a board by what it imports at its top level: `machine`, `rp2`, `esp32`, `utime`, `framebuf`
or another module only a board has. The project is for a board when its `main.py` or `boot.py` is such a file, or a third of its Python files, its tests and examples left out. What such a file imports is followed through the project, so a `main.py` that imports `sensor`
which imports `machine` is enough. A module the project has itself (`machine.py`) is its own, and says nothing. A project that
another plugin builds for a board keeps its board: one with a `platformio.ini`, an `idf_component.yml` or a sketch. In one with a `CMakeLists.txt`, a `Makefile`,
a `Cargo.toml` or a `meson.build` only the `main.py` or `boot.py` tells. A board appears in the Board panel as soon as such a file is written and saved.

The board is reached with [mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html), which Candide installs for itself
in one click: "File > Set Up Tools…" names it when it is missing. With several boards plugged in, open the port of the one to load in
the Board panel; without one, the port of a usual board is taken, else the only one. A port that may not be opened, on Linux, is said
with the line that allows it once.

No language server knows the names of the board's modules by itself: it marks `time.sleep_ms` as wrong, and completes nothing after
`machine.`. Candide offers to get them above the files of a project for a board, "Get Them": a small free download of the type stubs of
that kind of board (`micropython-rp2-stubs` for a Pico, and one for an ESP32 and one for a pyboard), from PyPI, in Candide's own data
folder. With them the editor knows the board's modules and completes them. The whole project is then read with the board's standard
library: in a file that is for this computer, only mistakes of the syntax and names that are not defined are shown. Without the download,
the editor shows no more than that in the files for the board. A project that brings its own names — a `typings/` folder, or pyright
settings that say where they are — is offered nothing, and its own are used. Modules in the project's `lib/` folder are found, as the
board finds them.
