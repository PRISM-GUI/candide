# FPGA

Designs in VHDL, Verilog, Amaranth, Migen or LiteX.

## Modules and test benches

Open a folder with VHDL or Verilog files: that is enough. Candide finds the test benches (the modules without a port), the top module (the
one no other uses), and the files each of them needs.

A project that is also built by something else, as a firmware with Meson or CMake, needs an `fpga.toml`, even an empty one. Both then work
side by side. A firmware may have its `meson.build` or `CMakeLists.txt` in a folder below. What git ignores is not read.

- "Run > Simulate" (F5) runs the test bench. When there is none yet, one line offers to write it; "Run > New Test Bench" does it for the
  module of the shown file: its clock, its reset, all its ports, and where to say what you expect.
- "Build > Board…" asks which board the design is for. It writes the file that says which pin is which port, by the ports' names: `clk`,
  `led`, `leds[3:0]`, `button`, `reset`, `switch`, `uart_tx`, `uart_rx`. A port it does not know is left there with a question.
- "Build > Load into the Board" then does the rest.

In a folder you trust, a mistake is shown in Problems as soon as the file is saved, in the words of slang for Verilog and of GHDL for VHDL;
Verilator adds what is allowed but seldom meant, as a `=` in a block at a clock's edge.

### Test benches in Python with cocotb

Write the test bench in Python with [cocotb](https://www.cocotb.org): a file with `@cocotb.test()` is one, for Verilog and VHDL alike, with
no Makefile to write. Each of its tests is a row of the Tests panel, under the name of the file, with its result, its line and its own time,
and one runs alone. A test written for several cases (`@cocotb.parametrize`) shows each of them from the first run on.

The module it drives is the one the file is named after (`test_fifo.py` drives `fifo`), the one a Makefile beside it names, or the top one. A
failed `assert` is marked on its line, and the cursor of the waves is at its time.

The FPGA tools bring cocotb; when the project's own Python environment has it, that one runs. pytest leaves these files alone, and its tests
show beside them.

### Libraries in VHDL

A large design in VHDL has libraries: `library maths; use maths.filters.all;`. Files in a folder called `maths` are in that library, and so
are those whose modules or packages the code names with it, as `maths.fir`.

When that is not enough, `fpga.toml` says it, with patterns as in `sources`:

```toml
[libraries]
maths = ["third_party/filters/*.vhd"]
```

Simulation, proofs, the diagram, the bitstream and the language server all follow it. A library that is not in the project, as the chip
maker's `unisim`, is said once in each file that asks for it, without all that follows from it. Synopsys's `std_logic_unsigned` and shared
variables are taken, as other tools do.

### Prove the assertions

Prove a module whose code has `assert` or `cover` with "Run > Prove Assertions": it asks SymbiYosys whether any way of driving the inputs,
one no test bench thought of included, makes an assertion false. When one does, Problems says at which step, and the Waves tab shows the
shortest way there. A `cover` that is reached shows how; one that never is, is an error. The proofs are in the Tests panel too, as "prove fifo".

```systemverilog
always_ff @(posedge clk) begin
  fits: assert (count <= 4);
  fills: cover (full);
end
```

In VHDL these are PSL, in the code or behind `-- psl`: `fits : assert always count <= 4;`. The code between `` `ifdef FORMAL `` and
`` `endif `` is read. The free tools do not read the `|->` and `|=>` of SystemVerilog: write `if ($past(push)) assert (...)` in a block at
the clock's edge; Candide says so on the line.

A proof looks at 20 steps of the clock, then tries for all of them; `proof_steps = 50` in `fpga.toml` looks further. A project's own `.sby`
files are run as they are. A design in both VHDL and Verilog is not proved yet.

Agents: they prove with `fpga.prove`.

### Code help as you type

One click installs what knows the code as you type: slang-server for Verilog and SystemVerilog, vhdl_ls for VHDL. Go to Definition from an
instance to its module, all the uses of a signal, renaming a port in every file, completion, and on hover the type of a wire and what drives
it.

Neither needs a list of files: vhdl_ls wants a `vhdl_ls.toml`, and Candide keeps one outside the project unless yours has its own.
"Format File" lays the code out: VHDL with the GHDL of the FPGA tools, Verilog with verible, which the settings install.

### The file fpga.toml

Say what cannot be found in a file `fpga.toml`, as a top module when there are several (`top = "counter"`), or everything, which New Project
does:

```toml
top = "counter"
sources = ["src/**/*.vhd"]
tests = ["test/*_tb.vhd"]
stop = "1 ms"  # a simulation that does not end by itself is stopped there
```

A test bench is a module of the `tests` files that has no port. "Run > Simulate" (F5) runs the one in the shown file, else the last one.
"Build" (Ctrl+B) compiles them all without running them.

A Verilog test bench needs no `$dumpfile`: Candide adds it. It may use modules in VHDL: GHDL turns those into Verilog first, with the
generics it gives them, and the wires GHDL adds are in a group of their own, `made_by_GHDL`.

### The Waves tab

Read the waves in the Waves tab. The keys:

| To do this | Keys |
| --- | --- |
| Put the cursor; each signal's value at that time is beside its name | A click |
| Put a second cursor; the time between the two is written | Shift and a click, or M at the cursor |
| Move the cursor | Dragging |
| Zoom where the pointer is | The wheel |
| Select a signal | Up, Down |
| Go to its change before, and to the next one | Left, Right |
| How its values are written: the names the code gives them, as the states of a machine, hexadecimal, decimal, signed, binary, octal, letters | R |
| Take the signal off | Delete |
| Go to the signal's code, for the waves of a file too when the folder has the sources | C, or a double click in the tree |

- **The signals and the tree.** Signals are below the name of their module; drag a name to put it elsewhere, a module's to move all it has.
  The tree on the left has every signal, with a filter; a tick shows it.
- **The right-click menu.** It has the same, and more: Go to Code, Draw as a Curve (a filter's output, a counter), Taller and Less Tall for a curve, More or Less Space between the Waves, Colour…, Go to a Value…
  (a list of all the values it takes), Zoom between the Cursors. Your choices stay when you simulate again and when you open the project
  again.
- **From the code.** "Show in Waves", in the code's right-click menu, shows the signal under the caret. When several modules have a signal
  of that name and it is not known which is meant, a list asks.
- **A wave file of another program.** A `.vcd` file made by another program opens there too, from Files, in any project, and is read again
  when it changes; so does an `.fst` file where `fst2vcd` is installed (GTKWave has it, and so have the FPGA tools of Set Up Tools).

Agents: they simulate with `fpga.simulate` and read the waves as text with `fpga.waves`, those of another program's file with `fpga.waves(file=...)`.

### Compare two runs

To see what a change did, simulate again and choose "Compare > …, the run before": a signal that differs has the one of that run below it,
grey, and is red where they are apart. The cursor goes to the first difference; D goes to the next one, Shift+D back; the right-click menu
adds the signals that differ.

Any two waves compare: another test bench's, or another file's. The button with their name lists all those there are: the simulations, the
run before of each, each simulation of a Python file that has several, and the files you opened.

Agents: `against="counter_tb, the run before"` tells them what differs and when.

### Amaranth and LiteX

A Python project whose `pyproject.toml` asks for `amaranth`, `litex` or `migen` is one too, without a `fpga.toml`: its test benches are the
files that run a simulation (`Simulator(…)` or `run_simulation(…)`), and its design is the only module that no other uses. When there are
several, Candide says so and does not choose: a `fpga.toml` does, with `top` and `sources` as above, and `tests = ["test/*_sim.py"]`.

They run in the project's own Python environment ("Run > Python Environment…" makes it), in a folder you trust. A test bench needs not write
its waves: Candide does, up to the first simulation that fails; `stop` counts there only when the file says it. Without a board, "Build"
makes the design and says what is wrong in it.

- **The block diagram.** "View > Block Diagram" draws the top module, read by GHDL and Yosys: the modules in it with their ports, the logic
  written between them, the blocks of the chip, and the wires. Double-click a module to go in, "Back" to come out; choose a box and "Code"
  to go to its line. Click a wire to read what it carries; "Waves" shows it in the last simulation.
- **From the code.** "Show in Block Diagram", in the code's right-click menu, opens the diagram at the module under the caret. The diagram
  follows the files as you save them.
- **Clocks, and two languages.** Clocks and resets go everywhere, so they are written on the ports (`clk = fast`) and not drawn, but for a
  clock to what reads it as data. A design may be in both VHDL and Verilog, one using the other: the diagram and the bitstream have both.
- **The schematic.** Double-click the logic of a module to see its schematic: registers, choices, sums and memories, with what is wired to
  each. A register that keeps a state is marked "state machine"; double-click it to see the states, by the names the code gives them, and
  what leads from one to the other. "Code" opens the lines the chosen box comes from.
- **LiteX.** A design made with LiteX shows its system first: the processor, the memories, the peripherals with their class, interrupt and
  registers, and the address of each. Double-click a peripheral to go into its module. "System" off shows the top module instead, box by box.

Agents: they read the diagram as text with `fpga.blocks`; with `fpga.soc`, they and whoever writes the program read the whole map.

### Where the design is on the chip

Once a project was built for a board, "View > Chip" shows where nextpnr put it: each cell is a box in its tile, registers on the right, in
the colour of its module.

- **The slowest path.** The red line is the slowest path, the one that limits the clock, along the wires nextpnr gave it (on a chip that is
  neither an ECP5 nor a Gowin, through the tiles they pass); the "Slowest Paths" list says how long each step of it takes, and a double click
  on one opens its line. With several clocks it offers a path of each, the nearest to its limit first, then those between clocks and to the
  pins; "Used" says how much of the chip is taken, kind by kind.
- **The whole chip behind the cells.** The whole chip is drawn behind the cells, tile by tile, in quiet colours, so that one sees where its
  blocks of memory, its multipliers, its pins and its clock lines are, and how much of the chip the design leaves empty; each row of "Used"
  takes the colour of its kind.
- **Clicks.** A click on an empty tile says what the chip has there ("X4 Y22: an empty block of memory"). A click on a cell says what it is,
  draws the wires it drives, and "Code" opens its line; a click on a module, in the list, lights its cells.
- **Between the code and the chip.** "Show on the Chip", in the code's right-click menu, lights what the line under the caret became, and in
  the one of a box of the block diagram the cells of that module; a right click on a cell goes the other way, to its box. The wheel zooms, a
  double click shows the whole chip.
- **The change since the build before.** Each build is compared with the one before: "Change", in the lists of the modules and of what is
  used, says how many cells more or less, the title how slow the slowest path was, and the line said when a build ends the logic and the
  clock, as in "1.4 % of the chip's logic (+192) used, clock up to 98 MHz (25 needed, 100 before)".

Agents: they read the modules' sizes and the slowest path with `fpga.chip`.

### Boards

Name the board with three more lines of `fpga.toml`; "Build > Board…" and "New Project… > FPGA board" write them:

```toml
board = "ulx3s"  # or tangnano20k, gatemate_evb, icebreaker, icestick, ice40_hx8k, upduino
chip = "12F"  # for a board sold with several
pins = "pins/ulx3s.lpf"  # which pin is which port of the top module: a .cst, .lpf, .ccf or .pcf file, as nextpnr reads it
```

Two more lines, when the design needs them:

```toml
clock = 48  # MHz the chip must reach; without it, the board's own clock
free_pins = ["mspi"]  # a chip of Gowin's: pins it keeps for itself, here the SPI flash's, that the design uses
```

`free_pins` takes `jtag`, `sspi`, `mspi`, `ready`, `done`, `reconfign`, `cpu` and `i2c`. A design in LiteX needs neither line: its `sys_clk_freq` and
its platform's options, as `use_mspi_as_gpio`, are taken. So are the pins that an Amaranth platform frees with `gowin_pack_opts`. A `.lpf` or a
`.pcf` file may say the speed of a clock itself, and that is what is checked.

When the project already has one such file for the board's family of chips, "Board…" names it and writes none.

- **In Python.** The board can be described there instead, and "Board…" writes `board.py` beside the design: `platform = "board:Platform"` is
  what makes the description, a class or a function without arguments, in the project's `board.py` or in a package
  (`"amaranth_boards.ulx3s:ULX3S_85F_Platform"`).
- **What Python boards lack.** Amaranth knows no chip of GateMate: there its top module has ports, and `pins` names their file. The template
  has all of it. LiteX has no description of the iCEstick nor of the iCE40-HX8K board. LiteX comes from its own releases on GitHub, since
  those on PyPI are old; its processor needs a RISC-V GCC too, which Set Up Tools looks for.
- **Build and load.** "Build" then also makes the bitstream, in `build/board`, and says how much of the chip is used and how fast the clock
  could be; what Yosys and nextpnr say goes to Problems. "Build > Load into the Board" builds and writes the chip's memory: the design runs
  until the power goes off.
- **Flash.** On an iCEBreaker, an iCEstick or a UPduino the USB reaches the flash only, so that "Load into the Board" writes it, and the
  design stays. "Write to Flash…" asks first, and takes the place of what the board starts with.
- **The limits.** An agent's request to load or to write the flash always waits for your yes, also when you let it work without asking. On
  Linux the board's USB must be allowed once: when it does not answer, the Build console shows the lines to run.
- **The Board panel.** The Board panel, on the right, is there in a project that has a board: which one, whether it is plugged in (on Linux,
  which tells it), Build, Load and Write to Flash, how full the chip was at the last build, and its serial port. "Open" shows what the board
  writes there; the port of the board is chosen for you, and its speed is 115200 unless you pick another.
- **Typing to the board.** What you type below is sent with Enter; the button beside it says what follows the line (CR, LF, both or nothing),
  and a click takes the next one. The port is given up while the board is loaded, and opened again when it comes back.
- **Curves.** When the board writes numbers, a "Curves" button draws them as they come: `temperature:21.3,humidity:40`, `21.3 40` or
  `temperature: 21.3 °C`, a line at a time, each name its curve. Lines that say anything else are left out of the drawing.
- **A board of your own.** A board is a file of plain data. For one of your own, copy
  [one of Candide's](../../src/candide/boards) into `boards/` beside your `settings.toml`; `family` is `gowin`, `ecp5`, `gatemate` or `ice40`,
  and `pins` says which pins are its clock, LEDs, buttons, switches and serial port, so that "Board…" can wire them.

Agents: they read what came with `board.serial`; they cannot open the port.
