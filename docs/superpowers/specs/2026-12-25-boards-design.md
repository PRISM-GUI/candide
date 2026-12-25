# FPGA and microcontroller boards

Draft: the user answered its questions on 2026-12-25 and has not read it whole. In their words:

- "I have a tang nano 20k and you could support the most common FPGA boards for opensource toolchains. On MCU side, I would say some
  ESP32 and STM32, the ones supported by PRISM would make sense and other common ones"
- "For languages, I use VHDL, LiteX (migen) and Amaranth but Verilog should be supported too, I also own the olimex cologne chip
  gatemate plus the ULX3S, and yes a shared copy of the tool is preferable given the size"
- "being able to quickly setup a small project with a simple module and simulating and seeing the waves in Candide would be awesome"
- "diagram view of the code for FPGA would make a lot of sense"

Aims, without reading a toolchain's manual:
1. New Project, a small module and its test bench, Simulate, and the waves show in Candide. No board needed.
2. Pick a board, and a LED blinks on it.

## Boards

In bold, the user's three, one of each family: they come first, since they can be tried. The rest of a row comes when its first board works.

| Family | Boards | Build | Load |
|---|---|---|---|
| Gowin | **Tang Nano 20K**, then Tang Nano 9K, Tang Primer 20K and 25K | yosys, nextpnr-himbaechel, gowin_pack (Apicula) | openFPGALoader |
| Lattice ECP5 | **ULX3S** (12F to 85F), then OrangeCrab, Colorlight i5 | yosys, nextpnr-ecp5, ecppack | openFPGALoader |
| Cologne Chip GateMate | **Olimex GateMateA1-EVB**, then Cologne Chip's own board | yosys, nextpnr-himbaechel, gmpack | openFPGALoader |
| Lattice iCE40 | iCEBreaker, iCEstick, UPduino, iCESugar | yosys, nextpnr-ice40, icepack | openFPGALoader; UPduino and iCESugar are not in its list of boards: to look at |
| ESP32 | ESP32-S31-Korvo-1 (PRISM's), then the common ESP32, S3, C3 and C6 development boards | ESP-IDF, by its CMake | esptool, by ESP-IDF |
| STM32 | STM32F746G-DISCO and STM32H7B3I-DK (PRISM's), then common Nucleo boards and the Black Pill | Meson, arm-none-eabi-gcc | OpenOCD; dfu-util for the Black Pill |

The user asked for "common" boards; which ones is this draft's choice, but for PRISM's three and the user's three.

Read on 2026-12-25 in Apicula, openFPGALoader, litex-boards and Cologne Chip's quick start; nothing was run.

Tang Nano 20K: `synth_gowin -family gw2a`; `nextpnr-himbaechel --device GW2AR-LV18QN88C8/I7 --vopt family=GW2A-18C --vopt cst=<pins>`;
`gowin_pack -c -d GW2A-18C`; board `tangnano20k` for openFPGALoader. Clock of 27 MHz on pin 4; six LEDs, on when low, on pins 15 to 20;
buttons on 88 and 87; serial port on 69 (sent) and 70 (received). Apicula lists some uses of its block RAM as known to be broken (byte
enables among them): a LiteX processor may meet them.

GateMateA1-EVB: `synth_gatemate -luttree -nomx8`; `nextpnr-himbaechel --device=CCGM1A1 --router router2 -o ccf=<pins>`; `gmpack`; board
`olimex_gatemateevb`. Clock of 10 MHz on `IO_SB_A8`; LED, on when low, on `IO_SB_B6`; button on `IO_SB_B7`; serial port on `IO_SA_B6`
(sent) and `IO_SA_A6` (received). openFPGALoader has not tested writing its flash.

ULX3S: board `ulx3s` for openFPGALoader, memory and flash both work. It is sold with four sizes of chip: Candide asks the
board which one it has. As built: New Project asks, `chip` in `fpga.toml` keeps it, and Load refuses when the board says another.

Built with the tools of oss-cad-suite of 2026-12-24, on 2026-12-25: the blinking LED of the three boards, in VHDL and Verilog, with the
command lines above and `--freq` and `--report` more. nextpnr takes GateMate's pins as `--vopt ccf=<pins>` and writes to `--vopt out=<file>`.
Nothing was loaded: no board here.

## The microcontrollers, as built

Meson for STM32: Candide brings Meson and Ninja, so the compiler is all there is to install; the user's own firmware is a Meson project too.
ESP-IDF is CMake, and its documents say plain `cmake` and `ninja` work: `idf.py` only calls them. So both are ordinary Meson and CMake
projects, with their panel, Problems and options, and `plugins/mcu.py` adds what is special: the board, the environment of the commands
(`core.firmware`), the first build folder, how full the chip is, and loading.

What loads an STM32, read on 2026-12-25: OpenOCD is worked on every day (last release 0.12.0, January 2023), every system packages it with its USB
rules, and Zephyr loads these same boards with it. st-flash had a release in October 2026 and systems ship older ones; the user's firmware notes
that 1.8 may not unlock the H7B3 where OpenOCD does. probe-rs is the liveliest and few systems package it. The Black Pill has no
programmer: its chip's own USB loader takes `dfu-util`. The loader is a word of the board's file: the user's own file may choose another.

OpenOCD reads its command as a program (Tcl): only a path of plain characters goes in. A program is checked before: for an ARM, and all of
it inside the chip's flash.

Where the numbers come from is in each board's file (`read_in`). For the STM32: the LED and the memories in Zephyr's board files, the addresses of the
registers in ST's CMSIS headers, OpenOCD's script in its sources. Two that disagreed were settled by ST's own board code: the LEDs of the STM32H7B3I-DK
light with a 0, where Zephyr says 1; and OpenOCD's script for that board uses another address for the clock of the ports than ST's header, which we follow. The two H7
must be told how they are fed before their memory is written: the LDO on the Nucleo-H743ZI, the SMPS alone on the STM32H7B3I-DK (ST's
`ExitRun0Mode`). For the ESP32: Espressif's guide of each board. The ESP32-DevKitC has no LED of its own; the pin of the ESP32-S3-DevKitC-1's changed from 48
to 38 with its version 1.1, so New Project asks.

Tried with the real tools: the seven STM32 programs in C++ and C with Fedora's compiler (15.2.0) and ARM's (15.2.1), without a warning. Run in
emulators, where the pin goes up and down twice a second: QEMU (F446 and F411, on a board of another F4), Renode (F746, H743, F411; the H7B3 on the H743 with
its memory made larger). The G474 was only compiled. The five ESP32 programs with ESP-IDF 6.3-dev, and the C3's also with 6.0 as
Espressif's installer (eim 0.23.4) puts it. OpenOCD, dfu-util and esptool were started without a board, and say so. No board was ever loaded.

## How it is made

- A board is data: one TOML file each in `boards/`, as languages and agents are. It says the name, the family, the chips it is sold with, its
  clock and its USB numbers. The pins are a file of the project, as nextpnr reads it, which the template writes. The user's own go beside `settings.toml`. A project's file names a board, never a command.
- A family is code: a small plugin that turns a board and the sources into build, load and check steps. `fpga.py` first, then
  `mcu.py` for ESP32 and STM32. They run through the core's runner, so the consoles, Problems, Trends and "Ask an agent" work as for Meson.
- One Board panel for all: the board and whether it is plugged in, Build, Load, the serial monitor, and how full the chip is (cells, memory, highest clock).
- Load writes the FPGA's memory, lost at power off. "Write to flash" is a separate choice, and asks. For an agent both ask, always, also in a session
  that approves by itself (`always_asks` of a command).
- Set Up Tools gets the family's tools through `core.tool_checks`. For FPGAs one download has them all, simulators and openFPGALoader too:
  [oss-cad-suite-build](https://github.com/YosysHQ/oss-cad-suite-build) (Linux, Windows, Apple M chips; no longer Intel Macs). ESP-IDF
  and the ARM compiler have their own installers. One copy for all projects, in Candide's own folder (the user's choice); one already on
  the PATH is used as it is. The command is shown first, as everywhere. On Linux the USB rights (udev) need an
  administrator: Candide shows the lines, it does not run them.
- Nothing is built, loaded or searched for on USB in a folder that is not trusted.

## Languages

The user writes VHDL, LiteX (Migen) and Amaranth; Verilog is there too. All of them can become Verilog, so each family has one build,
from Verilog on, and a language is only what comes before it:

- Verilog and SystemVerilog: nothing before.
- VHDL: `ghdl synth --out=verilog`, the way Cologne Chip documents. Yosys also has a GHDL plugin, which its authors call experimental. What
  comes out names lines of the Verilog made, not of the VHDL: GHDL's own errors are right, later ones are to be led back if possible.
  Windows: the suite has no GHDL there (looked at on 2026-12-25, release 2026-12-24): Set Up Tools opens GHDL's own releases.
- Amaranth: a Python project with Candide's environment; its build runs the same tools. amaranth-boards has the ULX3S, the Tang Nano 9K and
  the Primer 20K, not the Tang Nano 20K: our template carries its description. Amaranth has no GateMate among its
  vendors: there, it writes Verilog and Candide builds it.
  Built 2026-12-25 for the three boards by Candide's own steps, from the RTLIL Amaranth writes: its own for Gowin run `nextpnr-gowin`, which is
  gone from the tools. RTLIL keeps the lines of the Python files.
- LiteX: a Python project too. Its authors' `litex_setup.py` clones their repositories in the environment; PyPI has versions of 2023 and 2024. The template
  names the release of 2026.08 on GitHub, which pip and uv install as any package. litex-boards has the user's three boards. The Tang Nano 20K takes Gowin's own tools unless told
  `apicula`: our template says it.
- Editing: highlighting with KDE's definitions, as for other languages; the language servers are `vhdl_ls` (rust_hdl) and Verible, in Set Up Tools.
- Simulation: see below.

## Simulating, and the waves

- New Project has "FPGA module": a name and a language, nothing else asked. It gives a counter, its test bench and a green first run.
  The board is optional, and can be chosen later.
- `fpga.toml` says the top module, the sources and the test files. It is what makes a folder an FPGA project, and it names files, never a command.
- Simulate, one click or key (F5): GHDL runs a VHDL test bench, Icarus or Verilator a Verilog one, Amaranth and Migen their own simulators in
  Python. A test bench is also a test in the Tests panel, and a failed one opens the waves at the time it failed.
- GHDL's VCD leaves out states and other enumerations unless told `--vcd-enums`. Icarus ends with 0 after a `$error`: a failure is read
  from what is said, not from the exit code. A Verilog test bench that names no wave file gets one from a second root module, `candide_waves`.
  A clock that never stops would fill the disk: a simulation is stopped at `stop`, 1 ms unless told otherwise.
- All of them can write VCD, so one reader serves the four languages. It reads in a worker and keeps only the changes of each signal.
  VCD is text and grows fast: a size limit that is said; FST, its compact form, is a later step.
- A Waves tab: signals by module on the left with a filter, as every list; on the right one row a signal, high and low for a bit, the value
  written in a bus (hexadecimal, decimal, binary, or the names of a state machine). Zoom and drag, a cursor with each signal's value at that
  time, a second one for the time between them, next and previous change. What was chosen is kept for the next run, which refreshes the tab.
- Between code and waves: right-click a signal, Show in Waves; and from a row to its declaration.
- Seen first: PRISM's spans, timeline and free drawing have no Python binding (`vb.canvas` there takes a plot only), and a plot cannot be asked what part it shows. The waves are
  drawn as text in PRISM's terminal, fed by Candide: exact blocks, colours of the theme, the mouse, its size in columns. The same drawing is what
  agents read. What it cannot do: an edge finer than a column, a tooltip, a right-click menu (its right button goes to a program). A kind of
  graph of its own in PRISM would do these; only `core/waves_draw.py` and `ui/waves_input.py` would change.
- Surfer or GTKWave, which the suite brings, can still open the file.

## The design as a diagram

The text of a design hides what it is: blocks with wires between them. Three views of it, each a tab like the module map's:

- Blocks, first: one module, the modules inside it as boxes with their ports, and the wires between them with their widths. Double-click goes
  in, Back comes out, as in the module map. Clock and reset go everywhere: they are written on the box's ports, with the clock's
  name when the port has another (`clk = fast`), and not drawn. What is written between the modules is a box too, one for each part that
  hangs together, with the names of its registers.
- Inside a module: registers, choices, sums and memories, as a schematic, after `prep` and before any mapping to a chip's cells. For
  small modules: past a size that stays readable, the blocks and a filter are shown, and it is said.
- State machines: states and what leads from one to the other, when Yosys recognises one.

How: Yosys reads the design, `hierarchy -top <module>; proc`, `write_json`. That is one reader for the four languages, since all
become Verilog. Not `prep`, as first written here: it refuses a design with a block of the chip it does not know, such as a PLL. The
schematic will need more passes, on one module.
PRISM's Diagram draws it. It has no ports on the sides of a box, but boxes that list their ports, and wires with their names,
read well. The node board has such ports and no Python binding.

- From a box or a wire to its line in the code, and back: Yosys keeps the place in Verilog, and in VHDL too: GHDL writes it in the Verilog it makes.
  Amaranth keeps it too. LiteX does not: its boxes lead nowhere yet. For the diagram LiteX writes its modules apart (`hierarchical=True`), and
  its processor gets no program, so no compiler is needed.
- With a simulation open: a wire chosen shows in the Waves tab, and the wires carry their value at the cursor's time. Later.
- Agents get the same view as text (`fpga.blocks`), as they do for the module map.

## Steps

1. A module, its test bench and the waves, in VHDL and Verilog: the template, Set Up Tools, Simulate, the Waves tab. All of it can be
   tested here, without a board.
2. The blocks of a design as a diagram. No board needed either. The schematic of a module and the state machines come later.
3. Tang Nano 20K: the board file, a blinky, build, load. Done when the user's LED blinks.
4. The same on the ULX3S and the GateMateA1-EVB: data, and what each family's build needs.
5. Amaranth, then LiteX: simulated, then on the three boards. Built; whether it blinks is for the user to say.
6. The panel: use of the chip, serial monitor. Built with Python's own `termios`, so not on Windows. A plugin says its board with
   `core.board.show(Board(…))` (`core/board.py`: title, USB numbers, its build, load and flash commands, the last build's note, the speed of its serial port): the
   panel and the Build menu need no more. It lends the port to its loader with `core.serial.lent()`.
7. PRISM's three microcontroller boards, then the common ESP32 and STM32 ones. Built 2026-12-25; done when the user's LEDs blink.
8. The other FPGA boards of the table: data. Without the boards here, only the build can be tested.

A build can be tested without a board. Loading, the serial port and the LED need the user's hands.
