# Unfinished work and bugs

What was built but not finished, or is known to be wrong, in Candide and in PRISM. These are not "minors" nor "known
limits": each is to be fixed (user, 2026-12-23). New features are in `backlog.md`. A line leaves this file when a test
shows it is fixed. What a review or a feature leaves behind is added here the same day.

Shortcuts in the code carry a `simplify:` comment that names what they cost (`grep -rn "simplify:"`, about 50 here and 150
in PRISM). Those a user can notice are listed below; the others are about speed at sizes not met yet.

## Reviewing a change with an agent

- Never run with a real agent.
- "Review > Conversation Below or Beside" is the user's to choose: a window that gets narrow does not do it by itself (PRISM
  does not tell a window's width to Python).

## Pictures and data files

- The time axis of a data file's plot shows seconds since 1970 until PRISM has dates on its axes (written, not connected yet), and
  the two plots are not lined up nor zoomed together.
- Sorting a table by a click on a column reads every cell: slow on a file of millions of rows ("order by" in the field is quick).
- A picture cannot be zoomed: PRISM draws one no wider than the page and cannot move it. It needs a picture that is zoomed and dragged.
- CDF, HDF5, NetCDF and FITS files: plots below each other start with the same time range, but are zoomed each on its own and are not lined up
  (the colour bar and the numbers beside them take what room they need): PRISM's Python has no shared x axis and no range to read or set.
- Powers of ten are drawn as their logarithm, on both the energies and the colours: PRISM has no logarithmic axis, and its colours are in dB.
- FITS: no compressed images, no ASCII tables, no columns of varying length, no file inside a .gz; an image's axes are pixels, not its sky or
  wavelengths (WCS). A table's TIME is taken for UTC, up to 70 s off.
- A time in an HDF5 file is known as numbers only, not when it is written as text.

## Run options

- "In the Terminal panel" is for Run and Debug: a profiled program cannot be answered. gdb cannot run its program there (it is said); lldb-dap
  is asked to in the words of its documentation, but was never tried.

## Profiles

- `perf` was tried by hand on one Linux machine only (perf 7.3), not in the tests: they use a fake one. Its refusal
  (`perf_event_paranoid`) was never seen for real.
- perf 7.3 loses most stacks of some programs (CPython, for one): their time shows as `[stack not read]`, and the tab says how many.
- Functions the compiler put inside others count for the one that holds them (`perf script --no-inline`).
- C and C++ on macOS and Windows; a program that already runs.
- A program that starts others (`multiprocessing`, `subprocess`): only the first process of a Python file is measured.
- A cell of a notebook that asks for input, or a kernel other than the project's Python: not profiled. With IPython 7, the functions written in
  cells have the names of temporary files.
- A test of Meson or CMake is debugged and profiled with the environment the project sets for it, not with what CMake's
  ENVIRONMENT_MODIFICATION changes; one that a script starts can be profiled, not debugged.
- PRISM's raw dumps go through `prism-trace` first. A Python or perf profile has no timeline: only a recording knows when each step ran.
- "Profile Compile Time" needs clang, and code that clang compiles: a file with GCC's reflection cannot be timed.
- The Python profile was tested on Linux with Candide's own Python only, not on 3.8, macOS or Windows.

## Projects in the background

- Never run on macOS or Windows; there, a folder written in two cases (`Prog`, `prog`) and an entry file replaced while another
  process reads it are handled, but tested on Linux only.

## Manager window

- Never run with a real manager agent, on macOS or on Windows.

## Agent sessions

- An agent on another machine (ssh): never run with a real machine nor a real agent, only with a fake `ssh`. The other machine needs `sh` (no Windows).
  Git's filters, hooks and merge drivers do not run for its files, there or here, since the files of the other machine could name what runs. So
  Git LFS does not work for them: the agent and the review see pointers, Keep and Merge write pointers into the user's folder (`git lfs pull`
  makes the files), and a real file the agent adds comes as it is. The chat and Merge say which files have a filter. Large files it makes and git does not ignore are copied here after each turn, whatever their size.
- File writes through the client (`fs/write_text_file`): never tried with a real agent.
- Pasted pictures: never tried on a Mac.

## Dots and notifications

- Never seen on a real desktop (tests only): Linux's notification and its click, macOS's, the blinking icon.
- Windows has no notification: the window's icon blinks instead.

## Markdown pages

- AVIF and animated WebP pictures, animated GIFs, videos: the words, or the first picture.
- In issues, pull requests, releases and reviews, only the pictures GitHub hosts load (another host would learn who reads): not a
  badge, nor those pasted in a private repository, which GitHub gives to a signed-in browser only.
- PRISM's own SVG decoder (nanosvg) draws no text: a C++ program has no badge. Candide draws SVG with resvg.

## Notebooks

- Another kernel (R, Julia) needs `jupyter_client` in the project's Python, and gets no completions, hover or problems. Tried with a
  bash kernel only. One that is inside the project must be chosen again in each window.
- Widgets and plots in JavaScript do not show. Formulas are one line of text: a matrix or a tall fraction is hard to read.
- What a cell's threads print after the cell has ended is lost.
- In a cell: no rename; its problems are known while the notebook is open only.
- A review shows what changed in one as its JSON (its diff and the History show cells): a comment goes to a line of the file, which cells do not have.
- With hundreds of cells PRISM lays out all of them at each change, also those out of sight (300 cells: about 9 ms a frame).
- The tests need a Python with ipykernel (`CANDIDE_KERNEL_PYTHON`) to try a real kernel; the CI has none. Only tried on Linux.

## Python environments

- Windows: an environment in use when it is made again cannot be set aside; when the install then fails, nothing is left of it.
- Making the environment again with `uv sync` takes out what was added by hand, as uv does; the form only shows the command.
  (Installing what changed keeps it, since 2026-12-25.)
- Without uv, the environment has Candide's own version of Python unless another is asked for and is on the PATH as `python3.12`,
  a name Windows does not give it.
- A script with its own dependencies (`# /// script`): the language server knows its packages once it ran, and only in a
  project without an environment of its own (one server checks a folder with one environment).
- Of an environment made elsewhere (conda's, a shared one), the packages the project itself asks for are looked for by name and
  version: not those of its extras, nor of a `setup.py`, nor in one that also sees the packages of its base Python.
- Without uv, a package added to
  a `pyproject.toml` is installed and the file does not name it (it is said). A project's `setup.py` is never changed.
- Never run on macOS or Windows.

## Neovim keys

- Never run on macOS or Windows, nor with a large configuration of a user (LazyVim and the like).
- Not shown: signs, virtual text, folds, `:help`, splits, the quickfix list.
- What a search matched has the colour of a name's uses, up to 2000 places around the caret. A pattern over several lines is not lit.
- `:s` shown while typed: 200 lines at most, and not for a replacement that is an expression (`\=`).
- `:saveas` and `:file` are refused: a file is renamed in Candide.
- When an agent and the user change the same line at the same instant, the agent's change stays and the letter typed is lost.
- With several carets (Alt+click), Candide's editor types until Esc: Neovim's commands work at one caret only.
- Two `:q` in the same instant end Neovim; the status bar says how to start it again.
- Undo is Neovim's while its keys are on. What was typed before they were turned on cannot be taken back meanwhile.

## Using the window

- A tab does not say that its file is not saved; the status bar counts those that are not. PRISM asks for a tab's title only when the
  tabs are built again: `document_panel` in `dock_builder.hpp`. A `retitle` of one tab would do.
- A list: a click on the row the arrows already chose does nothing (PRISM tells changes of the selection, not clicks), so the first row of
  Go to File, which Enter takes, is not lit either.
- Go to File, the palette and the lists to pick from sit in the middle of the window and change size at each letter typed: PRISM's popups have no
  place nor least height to ask for.
- The two icons at the end of a row of tabs (fold away, float) have no tooltip.

## Set Up Tools

- Never run on macOS or Windows; the package names of apt, pacman, Homebrew and winget were not tried.
- On Windows the C++ compiler is looked for with Visual Studio's own `vswhere`, and installed with winget: read from their
  documentation, never run.
- Whether an agent is logged in: Claude Code is asked when `claude` is on the PATH; else, and for opencode and Vibe, only a kept
  login is seen (it may have expired), and without one Candide says it cannot tell.

## Diagrams

- In a saved picture, or one for an agent, Chinese, Japanese and Korean letters are narrow: PRISM measures them as Latin ones there.
- A call the language server cannot see is told from the name in the source's code: one in what a macro leaves out counts.
- Mermaid: `sankey`, `block`, `architecture`, `radar`, `treemap`, `requirementDiagram`, `C4...` and `zenuml` are not read: opening one says so.
- Mermaid: a gantt does not follow its `axisFormat` and `tickInterval`, nor shows today; a `gitGraph` goes from the top down whichever way it
  asks, its main branch is always called `main`, and `order:` is not followed.
- A chart is dark when the look is "As the system", in a light window too: PRISM does not say which one it took.

## Symbols, search, code

- Python subclasses are read from the project's sources (basedpyright does not tell them): not those of a class from a library, nor a base that
  is computed; a project whose packages are neither in its folder nor in `src` is followed by relative imports only.
- A code action that deletes a folder is refused. Of what a server asks its editor to do after an edit, only a rename is done. Never seen with a
  real server: clangd, basedpyright and pylsp give no action that creates, renames or deletes a file.
- Renaming a file: an `#include` is settled by the include folders of `compile_commands.json`; without one, or in a header the build's folders give
  two answers to, it is said ("still named in ...") and not changed. Of the variables of `meson.build` and `CMakeLists.txt`, those with one value
  in that file and the loops over a list are followed; one with two values, or from another file, is said or missed.
- JavaScript and TypeScript: imports by a path (`./a`) follow; one by an alias (`@/a`) is said, and `paths` of a `tsconfig.json` is not read.
  Rust's `mod a;` and `use`, and Java's, Go's and other languages' names do not follow a file renamed here or outside.
- Files renamed outside Candide: Python's, C's, C++'s, JavaScript's and TypeScript's are followed, not one written again under its new name
  (a new file, for the disk).
- A Python module named in a page or a CI file: in a page called CHANGELOG, HISTORY, NEWS or RELEASE it stays, as what it was called then; one
  word alone (`import_module("a")`, `a.py` in the text of a page of another folder) and names put together of parts are neither changed nor said.

## Assembly

- A right click does not move the caret (PRISM's editor ignores the right button), so Show Assembly takes the function at the caret,
  not the one under the pointer.
- The lines lit are in the green of changed words: PRISM has no colour of its own for them (`Document.set_uses` is for the name at
  the caret). They are scrolled into sight only with a PRISM that has `Document.scroll_to_line`.
- Microsoft's compiler is not read. With link-time optimisation, what is shown is the code before the linker changes it.
- A header is compiled in a file that includes it, with the header as saved: it follows saving, not typing.
- For agents, a compiler that is neither on the PATH nor out of the user's reach, or a compiler plugin, is refused.
- Never run on macOS or Windows; for a Mac, only stored output of clang was read.

## Languages other than C++ and Python

- gopls, texlab, neocmakelsp and latexindent were never run from Candide: only their documentation was read. Nothing of this was tried on
  macOS or Windows.
- Rust: a breakpoint was never seen to stop (the build machine forbids it): what is started, and with what, is tested. rust-gdb, gdb and
  lldb-dap are tried in this order; how each shows a `Vec` or an `enum` was not looked at.
- Cargo: benchmarks, and tests with a harness of their own (`harness = false`, criterion), are not listed; no time per test (stable cargo does
  not say it), no coverage, no compile time per file in Trends. `cargo clippy` is not offered. The features chosen in the Cargo panel are not told to
  rust-analyzer.
- Cargo: the tests are found by reading the sources: one that a macro makes shows after the first run, and one under a `#[cfg]` that is off
  shows and never runs. Two packages with a program of the same name show it twice under one name.
- A test of a Python package written in Rust needs `maturin develop` first: nobody offers it.
- Fortran: a file alone is compiled alone: one that uses the module of another file needs Meson or CMake. In a project of both C++ and Fortran
  the debugger is chosen as for Fortran.
- JavaScript and TypeScript: no debugger, no `npm test`; Go: neither building nor tests.
- New Project has no template for Rust or Fortran.

## Builds and tests

- CMake: Visual Studio's configurations were never tried.
- A failed test of Meson or CMake opens at its line when it says it as one of the frameworks `plugins/failing_place.py` lists does (read from
  written examples, never from a real run of each).
- MSVC's errors were read from written examples, never from a real build. A compiler's message is put together again from the rows of a narrow
  terminal by GCC's and clang's caret line: without one (`-fno-diagnostics-show-caret`), a column after a tab or a non-ASCII letter is read as clang's.

## Project templates

- An update of a PRISM app where the user changed the lines next to PRISM's version leaves the old version in that
  file: PRISM's template should name the release itself.

## Notifications

- Mac: a click on an older notification opens the panel of the newest one (a script is not told which one was clicked);
  the picture on them is a script's, not Candide's.
- Windows has none.

## Terminal and consoles

- Windows has no terminal (ConPTY not written).
- No pictures.

## Git panel

- Who wrote a line: only the caret's, in the status bar. Every line's author in the margin needs text beside the line numbers, which PRISM
  does not have (its margin takes dots and bars only). Off for a file over 1 MB.
- A right click in the editor, or in a diff, does not move the caret (PRISM): the diff's menu says which line it is about.
- PRISM draws no right-click menu over a modal popup: a branch's actions take the place of the list.
- A long question makes its popup as wide as the window before its text wraps (PRISM).
- A binary file with a conflict: only a whole side can be taken, from its row.
- Conflicts inside notebooks (`.ipynb`): no actions in the page; take a whole side, or solve the JSON as text elsewhere.
- Staging one hunk is not offered for a notebook, a submodule or a binary file.
- A tag is made here only: nothing pushes it. No branch is deleted or renamed from the list, and no rebase reorders or joins commits.
- In a folder that is a part of its repository, Abort, a hard reset and Drop also touch the files outside of it: the local history does not
  have those, and the question says so.
- Commits that are signed with a key that asks for its password in a terminal were not tried.

## History and monitor

- Monitor: on macOS and Windows, memory shared between processes is counted in each (it is said there), and the processor time of compilers
  that live less than 3 seconds is missed.
- Monitor: disk use is not known on macOS, nor for Candide itself; what the disk's cache answers is not counted.
- Versions kept of files (local history): none in a repository that is not trusted, nor until Candide opens it again after "Trust". A shell
  command an agent runs names no file: what changes then is "while the agent worked", even if something else wrote it. Git's text of
  a file changed for the first time is asked one file at a time, for at most 500 files of one change.
- History: a search stops at the newest 200,000 commits, and says so.
  A second read of the whole history draws it, about as long as the list's.
- Trends: the churn reads the last year's newest 5,000 commits; its git commands were never timed on a repository as large as LLVM.
- Trends: the sizes of the functions in the programs are read with `nm` when a chart or an agent asks, not after each build; a stripped program
  tells none, and macOS's `nm` gives no sizes (never tried there). Only the 100 largest functions of a program are kept over time.
- Trends: "Longest functions" opens every file in its language server, one at a time: slow for a large C++ project (it goes on while the
  chart is shown, and keeps what it has).
- Waves: a change inside a column is not placed finer than the column; no right-click menu on the waves; what was chosen is lost when Candide
  closes. A VCD file is read up to 200 MB or 3 million changes, and it is said.
- From the waves to the code: the code is read as text, up to the first line that names the signal in the module; in Python the first file that makes
  a signal of that name is taken, whatever the module. "Show in Waves" shows every signal of that name, not only those of the module.
- Agents cannot read the waves of a VCD or FST file made elsewhere: `fpga.waves` has the simulations only.
- Block diagram: a click on a wire does nothing; in a design of both VHDL and Verilog the modules of the other language have no inside; past 200
  boxes only those nearest the module's ports are drawn, and it is said, without a filter; a clock also used as data is not drawn either.
- FPGA boards: nothing was loaded into a real board yet, nor written to a flash. The size of a ULX3S's chip is asked in New Project, and checked
  against the board before loading, by a name openFPGALoader is expected to say; its flash is not written when the board does not say it. Yosys and nextpnr name lines of the Verilog
  GHDL makes, not of the VHDL. A design in both languages is built from those of the top module's language only.
- Amaranth and LiteX: Candide's own steps make the bitstream (Amaranth's for Gowin asks for a `nextpnr-gowin` that is no longer in the tools), so what a
  platform adds to its tools' command lines (LiteX's `yosys_opts`, Amaranth's `synth_opts`) is not taken; its pins and clocks are. The place of a
  module in the diagram is known for Amaranth; LiteX writes none. A project whose `pyproject.toml` does not name them needs a `fpga.toml`. A
  test bench counts one test, also when its file has several simulations: the waves are those of the first that fails, else of the last.
- LiteX: its processor was built for the three boards with xPack's RISC-V GCC only; those of the distributions were not tried.
- Board panel: no serial monitor on Windows (Python has none of its own there); whether the board is plugged in is known on Linux only, by the USB numbers
  of its own socket: two kinds of boards with the same chip (a Tang Nano 20K shows as any FT2232) look the same. The monitor was tried on a
  pseudo-terminal, never on a real port, nor on a Mac. A line is sent with a carriage return, as a terminal does: no other ending can be chosen.
- Microcontroller boards: no program was loaded into a real board yet, by OpenOCD, dfu-util or esptool; the LEDs were seen to blink in
  emulators only, and the ESP32 ones only compiled. A chip that is not the project's is not noticed before an STM32 is written. The two H7
  boards feed their chip in different ways: a program made for one can lock the other until it is started with BOOT0 held.
- Microcontroller boards: the RAM counted is the chip's main one. The Board panel does not say whether an ESP32 is plugged in: boards of the
  same name were sold with several USB chips; nor a Black Pill, which shows on USB only while BOOT0 waits. There is no debugging on the board yet.
  An agent cannot name a target that loads (`flash`, `erase-flash`): it builds programs and libraries only, and `mcu.load` asks. One that may edit
  the build files could still make the ordinary build do it, and one with a shell of its own runs what that shell is allowed. ESP-IDF on Windows and on a Mac is as its documents say, not tried.
- FPGA tools: the download was tried on Linux only; there is no GHDL in it for Windows. Old copies are replaced when asked, never by themselves.

## PRISM

- Text: pictures show their alt text.
- Code folding: it goes by the indent: a class whose `public:` is as far left as its name, or a namespace whose content is not
  further in, has nothing to fold. The "…" of a closed line is not read by a screen reader.
- Zoom: only an SDL window has it, not a framebuffer target (`FrameOptions::ui_scale`, fixed at the start); never seen on a Mac or with WebGPU.
  A text that wraps gives way in its own row only, not through a column inside a row.
- Accessibility: the rows of a table and the items of a tree are said by their table, and are no elements of their own.
- WebGPU: gradients never checked in a browser.
- Syntax: a folder of definitions cannot be unloaded.
- Python: `on_key` of a text field or text area holds its callback where Python's garbage collector does not see it (`on_submit` and `on_caret` do
  not): a window built and closed but never shown stays in memory, and "nanobind: leaked" shows when the test suite ends.

## Never checked on a real machine

- macOS: the menu bar, the terminal, notifications of quitting, pasted pictures.
- Windows: Candide as a whole since 2026-12-22; that a program of the project's own folder is never taken for git or another tool
  (`complete_path`; a build that counts on the opposite would need `.\tool`). Candide's CI needs prism-gui 0.1.16 to run.
