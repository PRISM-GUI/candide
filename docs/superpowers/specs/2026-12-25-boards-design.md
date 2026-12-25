# FPGA and microcontroller boards

Draft, not approved. The user's words, 2026-12-25: "I have a tang nano 20k and you could support the most common FPGA boards for
opensource toolchains. On MCU side, I would say some ESP32 and STM32, the ones supported by PRISM would make sense and other common ones".

Aim: New Project, pick a board, and a LED blinks on it, without reading a toolchain's manual.

## Boards

First the Tang Nano 20K, from New Project to the LED: the user can try it. The rest of a row comes when its first board works.

| Family | Boards | Build | Load |
|---|---|---|---|
| Gowin | **Tang Nano 20K**, then Tang Nano 9K, Tang Primer 20K and 25K | yosys, nextpnr-himbaechel, gowin_pack (Apicula) | openFPGALoader |
| Lattice iCE40 | iCEBreaker, iCEstick, UPduino, iCESugar | yosys, nextpnr-ice40, icepack | openFPGALoader; UPduino and iCESugar are not in its list of boards: to look at |
| Lattice ECP5 | ULX3S, OrangeCrab, Colorlight i5 | yosys, nextpnr-ecp5, ecppack | openFPGALoader |
| ESP32 | ESP32-S31-Korvo-1 (PRISM's), then the common ESP32, S3, C3 and C6 development boards | ESP-IDF (`idf.py`) | esptool |
| STM32 | STM32F746G-DISCO and STM32H7B3I-DK (PRISM's), then common Nucleo boards and the Black Pill | Meson or CMake, arm-none-eabi-gcc | st-flash or OpenOCD |

The user asked for "common" boards; which ones is this draft's choice, but for PRISM's three and the Tang Nano 20K.

Known of the Tang Nano 20K (Apicula, openFPGALoader and litex-boards, read on 2026-12-25, nothing run):
device `GW2AR-LV18QN88C8/I7`; nextpnr and gowin_pack also want the family (its exact name is in Apicula's examples/Makefile),
`synth_gowin -family gw2a`, board `tangnano20k` for openFPGALoader. Clock of 27 MHz on pin 4; six LEDs, on when low, on pins 15 to 20;
buttons on 88 and 87; serial port on 69 (sent) and 70 (received).

## How it is made

- A board is data: one TOML file each in `boards/`, as languages and agents are. It says the name, the family, the chip, the pins, the
  template and the USB numbers that recognise it. The user's own go beside `settings.toml`. A project's file names a board, never a command.
- A family is code: a small plugin that turns a board and the sources into build, load and check steps. `fpga.py` first, `esp32.py` and
  `stm32.py` later. They run through the core's runner, so the consoles, Problems, Trends and "Ask an agent" work as for Meson.
- One Board panel for all: the board and whether it is plugged in, Build, Load, the serial monitor, and how full the chip is (cells, memory, highest clock).
- Load writes the FPGA's memory, lost at power off. "Write to flash" is a separate choice, and asks. For an agent both ask, always.
- Set Up Tools gets the family's tools through `core.tool_checks`. For FPGAs one download has them all, simulators and openFPGALoader too:
  [oss-cad-suite-build](https://github.com/YosysHQ/oss-cad-suite-build) (Linux, Windows, Apple M chips; no longer Intel Macs). ESP-IDF
  and the ARM compiler have their own installers. The command is shown first, as everywhere. On Linux the USB rights (udev) need an
  administrator: Candide shows the lines, it does not run them.
- Nothing is built, loaded or searched for on USB in a folder that is not trusted.

## Languages

- Verilog first: its language server and highlighting, and yosys's messages in Problems.
- Then Amaranth and LiteX, as Python projects with Candide's environments. amaranth-boards has the Tang Nano 9K and Primer 20K but not
  the Nano 20K: our template would carry its description. litex-boards has the 20K, with Gowin's own tools by default: whether its open
  path builds is to be tried.
- Simulation: Verilator or Icarus with cocotb, shown in the Tests panel. Waves open in Surfer or GTKWave, which the suite brings; a viewer
  in PRISM's plots is a later idea.

## Steps

1. Tang Nano 20K: the board file, a Verilog blinky template, Set Up Tools, build, load. Done when the user's LED blinks.
2. The panel: use of the chip, serial monitor. Python has no serial port today: PRISM's `io` has one in C++ to bind, or pyserial.
3. A test bench in the template, run in the Tests panel.
4. iCE40 and ECP5 boards: data and one template. Without the boards here, only the build can be tested.
5. PRISM's three boards, then the common ESP32 and STM32 ones.
6. Amaranth, then LiteX.

A build can be tested without a board. Loading, the serial port and the LED need the user's hands.

## Questions for the user

- Verilog first, or Amaranth first?
- Which other boards are on your desk, besides the Tang Nano 20K and PRISM's three? Those come first, since they can be tried.
- oss-cad-suite is a large download: shared by all projects in Candide's own folder, is that right?
