# Unfinished work and bugs

What was built but not finished, or is known to be wrong, in Candide and in PRISM. These are not "minors" nor "known
limits": each is to be fixed (user, 2026-12-23). New features are in `backlog.md`. A line leaves this file when a test
shows it is fixed. What a review or a feature leaves behind is added here the same day.

Shortcuts in the code carry a `simplify:` comment that names what they cost (`grep -rn "simplify:"`, about 50 here and 150
in PRISM). Those a user can notice are listed below; the others are about speed at sizes not met yet.

## The tests on Windows

- The whole suite runs there since 2026-12-29, by hand and in two halves: 238 tests failed the first time. What they skip there is not known to work:
  debugging with lldb-dap, C++ with clang beside a newer Visual Studio, coverage and "Find Errors" with Microsoft's compiler, the file a crash leaves.
- Meson asked for `python3` does not find the project's environment there, which has only `python.exe`: another Python may be taken.
- A C++ function made by a compiler for Visual C++ keeps the name it has in the program (`?half@@YAMM@Z`) in the assembly: `c++filt` does not know
  these names, LLVM's `llvm-undname` does.

## Sub-agents

- Tried with the fake agent only: Claude starting Vibe or opencode, each signed in with the user's own account, was never run.
- A worker on another machine starts from the project's branch only; a leader on another machine cannot give its work to a sub-agent.
- A sub-agent started from its leader's work and merged brings the leader's commits and changes it was given along with its own.
- Another kind is asked for once per leader and per kind while Candide runs; a restarted Candide asks again.

## Reviewing a change with an agent

- Never run with a real agent.

## Pictures and data files

- FITS: a compressed image needs astropy in the project's Python. The axes of a turned image, or of a sky seen through a projection, are pixels.
- A time written as text without a time zone is taken for UTC, and so is one of a clock without leap seconds. Only dates that start with the year
  are read (`2025-01-03T04:05:06`, `2025-003`), known by the first 1000 rows.

## Run options

- "In the Terminal panel": gdb cannot run its program there (it is said). lldb-dap does (tried with 22 on Linux, not on a Mac).

## Debugging a program that runs already

- Tried with gdb 18, lldb-dap 22 and debugpy on Linux; never on macOS or on Windows. JavaScript programs are not joined; Go ones are, by delve (tried on Linux).
- gdb stops the program where it is, debugpy lets it go on until a breakpoint or Pause.

## What the threads wait for

- Tried with gdb 18 and lldb-dap 22 on Linux, with GCC's library. With LLVM's (libc++, a Mac's) the lock is named, and on Linux who has it. Never on macOS.
- A lock taken with `pthread_mutex_lock` is known from the line that takes it: not when several are taken on one line, nor through a macro. Locks written with
  a futex or an atomic of one's own, Rust's, and semaphores: nothing is said. The first 64 threads.

## Values that stop the program, memory and crashes

- Go: neither (delve can: an address is `uintptr(&x)`, and it watches a name in a frame); no core file.
- Tried with gdb 18 and lldb-dap 22 on Linux, on small programs; never on macOS, where a crash leaves no core file by default, nor on Windows.
- The processor's four places are counted for x86; another processor may have fewer, and the debugger then says so when the program goes on.
- A variable of a function that ended is still watched, though its place holds something else by then: lldb stops there.
- Memory is read, never written.

## Show Value as Table

- Tried with gdb 18, lldb-dap 22 and debugpy, on Linux. delve (Go) too: 300 rows of structs, 100,000 plain values. What js-debug lists was only read about, and is at most 2,000 values. An array of more than two axes is shown one part at a time (`name[0]`).

## Profiles

- `perf` was tried by hand on one Linux machine only (perf 7.3), not in the tests: they use a fake one. Its refusal
  (`perf_event_paranoid`) was never seen for real.
- perf 7.3 loses most stacks of some programs (CPython, for one): their time shows as `[stack not read]`, and the tab says how many.
- A program that runs already is joined by `perf` on Linux, or by Python itself from 3.14 on; an older Python, or a compiled program elsewhere, cannot be.
- Functions the compiler put inside others count for the one that holds them (`perf script --no-inline`).
- C and C++ on macOS and Windows.
- The Python processes a file, a test or a notebook's cell starts are measured with it, but not one started with `-I` or `-E`, nor those that were there
  before the cell (a pool kept from an earlier one, a "forkserver" started earlier: Python 3.14's usual way on Linux); a copy made by a bare
  `os.fork` that ends with `os._exit` loses up to its last second.
- A cell of a notebook that asks for input, or a kernel other than the project's Python: not profiled. With IPython 7, the functions written in
  cells have the names of temporary files.
- A test of Meson or CMake is debugged and profiled with the environment the project sets for it, not with what CMake's
  ENVIRONMENT_MODIFICATION changes; one that a script starts can be profiled, not debugged.
- The time of each line: a file edited while its program ran shows them where the lines were. Not in a notebook's cells (the list has them), nor in what clang is timed on.
  On macOS and Windows compiled programs are not profiled at all.
- PRISM's raw dumps go through `prism-trace` first. A Python or perf profile has no timeline: only a recording knows when each step ran.
- "Profile Compile Time" needs clang, and code that clang compiles: a file with GCC's reflection cannot be timed.
- The Python profile was tried on Linux with Python 3.8 to 3.15, free-threaded ones and PyPy (within 3 % of the true time; one or two runs in thirty lost 0.4 s of 5 on a busy machine, not measured again since the last
  stretch of a program is counted too); never on macOS or Windows.

## Projects in the background

- Never run on macOS or Windows; there, a folder written in two cases (`Prog`, `prog`) and an entry file replaced while another
  process reads it are handled, but tested on Linux only.

## Manager window

- Never run with a real manager agent, on macOS or on Windows.
- The open chats and their places are not kept: opened again, the window shows *All projects* alone. The manager's own
  workers, if it had any, are not in the list; a worker is not written to, its project's agent is.
- A tab's title is words only: its state is a mark after the name (⋯, ● asks), and the manager's ◆, as PRISM gives a dock
  document no icon nor colour of its own. A tree row has no colour but its icon's, and no bold: the manager is told by
  its icon, its ◆ and its place.
- The tree's source has no `parent()`: PRISM 0.1.18, the one on PyPI, fails (std::bad_cast) on the None of a root; 0.1.19 does not.

## Agent sessions

- A chat's tab: when another tab opens or closes, or its title changes, the chat is built again, losing its scroll and
  selection. Candide keys the tabs by session for PRISM's `document_tabs(title=)`, but PRISM still builds the pages again (asked of PRISM).
- Attachments: files copied in a file manager and pasted, files dropped on the prompt or dragged from the file tree, and
  chips with thumbnails need a PRISM after 0.1.19 (`on_paste_files`, `on_files_dropped`, `chip`, a tree's `drag`); before,
  a pasted file is its path as text, only pictures dropped on the window go with the message, the file tree's menu
  attaches, and above the prompt they are names with a cross. Six chips show, the others are counted: PRISM has no
  list of chips that grows. The drag from the tree is tested by its two ends only, as PRISM's `_drag_text` lays out
  one frame, before the dock shows its panels; a chip's cross is not clicked in a test either. The manager's window takes none.
- An agent's chat is drawn whole at each change (PRISM's `set_text`): while you select in it, it waits, and shows nothing
  new until the selection is gone; a chat followed at its end may also go back to its top when drawn while you read above
  (not seen in a test). Asked of PRISM: adding at the end of a Markdown document, or keeping the selection and the
  scroll across `set_text`.
- The timeline: the manager's window has none yet. PRISM's graph cells take a wire colour, not a tone, so "now" and
  "stopped" are words, not a pulsing or red dot (asked of PRISM); a step's tool calls open by a click, as rows below
  it, not folded in place. It follows the agent shown in the Agents panel only. Only an agent in a worktree has its
  commits shown; a commit's time is in whole seconds, so one made in the same second as a step may be drawn under it.
- The chat's messages: a PRISM tone is a box as wide as the chat with square corners, two in a row are one box, and a
  block of code inside one breaks it; the time is in italics, not dim. Bubbles that fit their text are asked of PRISM.
- Lists of a few rows: a PRISM list or tree takes its share of a column whatever its rows (a height that follows its rows is
  asked of PRISM). The projects at work on the start window, the matches under an agent's prompt, the exception filters
  of the Debug panel and the leftover worktrees are lines instead, which do not scroll; in a narrow panel, a leftover's
  words and its branch are cut. The module map's list of uses and the symbol graph's list can be long, so they stay
  lists and take half the diagram's column, even for a row.
- An agent on another machine (ssh): never run with a real machine nor a real agent, only with a fake `ssh`. The other machine needs `sh` (no Windows).
  Git's filters, hooks and merge drivers do not run for its files, there or here, since the files of the other machine could name what runs. So
  Git LFS does not work for them: the agent and the review see pointers, Keep and Merge write pointers into the user's folder (`git lfs pull`
  makes the files), and a real file the agent adds comes as it is. The chat and Merge say which files have a filter. Large files it makes and git does not ignore are copied here after each turn, whatever their size.
- File writes through the client (`fs/write_text_file`): never tried with a real agent.
- Pasted pictures: never tried on a Mac.
- The user's own Claude Code given to the adapter (`CLAUDE_CODE_EXECUTABLE`, when newer than the adapter's): tried with a fake agent only,
  not with a real session. The version is asked once per update of the program, and its `--version` is trusted to say it.
- An agent's shell commands in the chat: with PRISM 0.1.19 and before, its shell colours are its keywords and strings only, not
  flags, variables, pipes or redirections, and the command and its output have the same background; an "Output" line parts
  them, since that PRISM draws two blocks in a row as one. An output keeps its last 20,000 letters. Tried with
  the Claude adapter's way of sending them (`rawInput.command`, a fenced output) only, not with opencode's or Vibe's.

## PDF files and LaTeX

- No printing. An agent cannot read a PDF that has a password.
- latexmk was never run, only read about; tectonic was, on a small paper. A paper made in another folder (`$out_dir` of a latexmkrc) is
  found from what LaTeX says once it is made in this window, not before.

## Dots and notifications

- Never seen on a real desktop (tests only): Linux's notification and its click, macOS's, Windows', the blinking icon.

## Markdown pages

- AVIF pictures and videos: the words only. Of an animated WebP, the first picture (a GIF and an animated PNG play).
- In issues, pull requests, releases and reviews, only the pictures GitHub hosts load (another host would learn who reads): not a
  badge, nor those pasted in a private repository, which GitHub gives to a signed-in browser only.
- PRISM's own SVG decoder (nanosvg) draws no text: a C++ program has no badge. Candide draws SVG with resvg.

## Notebooks

- Another kernel (R, Julia) needs `jupyter_client` in the project's Python, and gets no hover or problems; its completions are
  those the kernel knows, once it runs. Tried with a bash kernel only. One that is inside the project must be chosen again in each window.
- Widgets in JavaScript do not show. Plotly's figures are drawn without what follows the pointer, and not its 3D ones, maps, violins and the like; Altair's
  and Bokeh's are not (a line says what to run for Plotly's and Altair's). Formulas are not numbered.
- The Variables panel: of a Python kernel only. Of an object of a class it does not know it says the type, since reading more would run the class's code.
- A name renamed in a cell (F2) stays in the lines only IPython reads (`%time f()`), and the status bar says so. The problems of a notebook are
  known while it is open only.
- In a review a notebook's text cells have no colours with a PRISM that has `set_semantic_spans`, those of its code before. Beside Keep and Drop its
  lines are not typed in, those of any other file are.
- With hundreds of cells PRISM lays out all of them at each change, also those out of sight (300 cells: about 9 ms a frame).
- The tests need a Python with ipykernel (`CANDIDE_KERNEL_PYTHON`) to try a real kernel; the CI has none. Only tried on Linux.

## Web requests

- No script runs: a `> {% … %}` or `> ./file.js` line after a body is dropped, and the answer's line says it was not run. No proxy is used, and
  no cookie of one answer is kept for the next.
- `< ./file` sends one file as the whole body: several parts of a multipart body cannot each come from a file. WebSocket, gRPC and GraphQL
  lines are not read.
- Tried against a Python `http.server` only: redirects, gzip, environments and a stop are tested there, never against a real service nor a
  certificate the user had to trust.

## Python environments

- Windows: an environment in use when it is made again cannot be set aside; when the install then fails, nothing is left of it.
- Making the environment again with `uv sync` takes out what was added by hand, as uv does; the form only shows the command.
  (Installing what changed keeps it, since 2026-12-25.)
- Without uv, the environment has Candide's own version of Python unless another is asked for and is on the PATH as `python3.12`, or on Windows is one
  that the `py` launcher lists.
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

## MicroPython

- CircuitPython is not known: its files are read as MicroPython's, and its boards are not in the list. Tried on an emulated Pico only, never
  on a board. On Windows, Stop ends the connection but not the program on the board. What it writes is not read as its program's lines
  when it crashes.
- The names of the board's modules, which the editor reads, are those of the latest MicroPython, not of the version that is on the
  board: a module that version has not, or has otherwise, is marked as wrong or left out of the completions.

## Set Up Tools

- With Homebrew's Python, the tools' environment links to `opt/python@3.15`, which stays from one update to the next: tried with made-up folders only, not on a Mac.
- Never run on macOS or Windows; the package names of apt, pacman, Homebrew and winget were not tried.
- On Windows the C++ compiler is looked for with Visual Studio's own `vswhere`, and installed with winget: read from their
  documentation, never run.
- Whether an agent is logged in: Claude Code is asked when `claude` is on the PATH; else, and for opencode and Vibe, only a kept
  login is seen (it may have expired), and without one Candide says it cannot tell.

## Diagrams

- A call the language server cannot see is told from the name in the source's code: one in what a macro leaves out counts.
- Mermaid: `zenuml` and the newest kinds (`venn`, `ishikawa`, `treeView`, `wardley`...) are not read: opening one says so. A `C4` diagram does not
  follow what asks for a side (`Rel_U`, `Lay_R`), and an `architecture` with more than six services in a row is drawn smaller.
- Mermaid: of a `sankey`'s settings the sizes (`width`, `nodeWidth`, `nodePadding`) are not followed, and `nodeColors` takes `#rrggbb` only. In a `block`
  diagram or an `architecture` with very many arrows, the last ones are straight and may cross boxes.
- Mermaid: a `gitGraph` that asks for left to right (`LR`) is drawn so up to 30 commits, from the top down beyond; one that asks for nothing goes
  from the top down (Mermaid's go to the right). A gantt's `tickInterval` that gives more than 150 marks, or less than one, is not followed.

## Symbols, search, code

- Text suggested as you type: not with Neovim's keys. Tried with llama.cpp and Qwen2.5-Coder 0.5B only: Ollama, vLLM and the marks of the other models were never tried with a real server. Only the file one types in is sent, not what
  the other open files say.
- The colours a language server gives are asked for a whole file each time the typing rests, up to 1 MB.
- Python subclasses are read from the project's sources (basedpyright does not tell them): not those of a class from a library, nor a base that
  is computed; a project whose packages are neither in its folder nor in `src` is followed by relative imports only.
- A code action that deletes a folder is refused. Of what a server asks its editor to do after an edit, only a rename is done. Never seen with a
  real server: clangd, basedpyright and pylsp give no action that creates, renames or deletes a file.
- Renaming a file: an `#include` is settled by the include folders of `compile_commands.json`; without one, or in a header the build's folders give
  two answers to, it is said ("still named in ...") and not changed. Of the variables of `meson.build` and `CMakeLists.txt`, those with one value
  in that file and the loops over a list are followed; one with two values, or from another file, is said or missed.
- JavaScript and TypeScript: imports by a path (`./a`) follow, and those by an alias that a `tsconfig.json` or `jsconfig.json` of the project says
  (`paths`, `baseUrl`, `extends`); so do those a `package.json` says (`#a` of its `imports`); one of a bundler's own settings (`@/a` in
  `vite.config.js` only), or that leads to a built file, is said. An import by the name of another package of the project (`exports`) is neither. Rust's
  `mod a;` and `use` follow a new name given here, in the same folder; when the file goes to another folder, the files that name it are said; when it
  was renamed outside, nothing is. Java's, Go's and other languages' names do not follow at all.
- Files renamed outside Candide: Python's, C's, C++'s, JavaScript's and TypeScript's are followed, not one written again under its new name
  (a new file, for the disk).
- A Python module named in a page or a CI file: in a page called CHANGELOG, HISTORY, NEWS or RELEASE it stays, as what it was called then; one
  word alone (`import_module("a")`, `a.py` in the text of a page of another folder) and names put together of parts are neither changed nor said.

## Assembly

- Microsoft's compiler is not read. With link-time optimisation, what is shown is the code before the linker changes it.
- A header is compiled in a file that includes it, with the header as saved: it follows saving, not typing.
- The cycles of a loop: none for a Cortex-M0, a RISC-V chip without a model of its own, or a loop that calls a function; which instruction the turn waits for is not said.
- For agents, a compiler that is neither on the PATH nor out of the user's reach, or a compiler plugin, is refused.
- Never run on macOS or Windows; for a Mac, only stored output of clang was read.

## Languages other than C++ and Python

- latexindent was never run from Candide: only its documentation was read. texlab and neocmakelsp were, on small files. gopls and the TypeScript server were asked
  for the colours of names and for hints only. Nothing of this was tried on
  macOS or Windows.
- Rust: breakpoints, steps and panics were tried with rust-gdb on Linux only, not with lldb-dap from Candide. rustc puts `unwrap` before the first address of its line:
  a breakpoint on such a line is passed over when it fails there (the stop at the panic shows the line).
- Rust on Windows is not debugged at all: rustup's `rust-gdb` is a shell script there, which Windows cannot start, so Candide says
  no debugger is installed. lldb-dap, which Windows can, is what to use there, as Go already does with delve.
- Cargo: no time per test (stable cargo does not say it), no compile time per file in Trends. A benchmark is run, its times are
  not read; a file of tests with a harness of its own is one row, whatever it holds.
- Cargo: the tests are found by reading the sources: one that a macro makes shows after the first run, and one under a `#[cfg]` that is off
  shows and never runs. Two packages with a program of the same name show it twice under one name.
- A Python package written in Rust: `maturin develop` is offered when the module is missing, not when it is older than the sources.
- Coverage: that of Rust leaves out the examples of the documentation. For JavaScript, a file no test loads is not counted, and `node --test`
  is started with the options of the `test` script, not by it: what the script does before does not run. Windows and macOS were not tried.
- Fortran: a file alone is compiled with the modules of its own folder, not of others. In a project of both C++ and Fortran
  the debugger is chosen as for Fortran.
- Go: delve was tried by hand on Linux, never on macOS nor Windows; the tests use another adapter. The times of a benchmark are read by "Time It…" only, not kept in Trends.
  Several modules without a go.work are built and tested one at a time; one further than two folders down is not seen. A test whose name is made by a program shows after a run.
- QML: tried on Linux with Qt 6.12, on small projects of pages alone. The mistakes in its JavaScript are the server's; it is not debugged, and the server is not told the build folder.
- JavaScript and TypeScript: the debugger was tried with node, vitest 5 and jest 30, on Linux: not on macOS, not with pnpm, yarn or
  bun, nor in a browser. On Windows it is refused: js-debug would listen where the computer's other users can reach it and run programs as
  you; it needs a named pipe that only the user can open, which node does not make. Candide does not say when a newer js-debug than the one it knows is out. A folder has one build system: beside
  Meson, CMake, Cargo or Go, at the root or below, the scripts of a package.json are in Run Target, but its tests are not in the Tests panel. With mocha
  no lines are counted, and a file of tests that does not load leaves no result of any. ava, tap and the others are
  one test, "test". A chosen test runs without what the `test` script starts before it (`pretest`, `tsc && ...`), and
  test files that only a configuration of vitest, jest or mocha names show after a run. pnpm, yarn and bun were never run for real.

## Builds and tests

- A project whose builds are all below its top: only Meson or only CMake, not one of each (a project below that the top's build leaves out is opened in its own window); presets are those at the top; a project of ESP-IDF or of the Pico SDK
  below the top is not set up with its tools.
- Projects with a Makefile were tried on Linux only, with GNU make: never with the make 3.81 of a Mac, nor on Windows. The checks of the compiler for memory errors
  are not offered for them, valgrind is. A program whose link command make does not print is not listed. "Wipe and Rebuild" needs a `clean` command in the Makefile.
- What the first build of an automake project prints is longer than usual: the flags of each file are read from it.
- "Check the Code" with clang-tidy was tried on Linux only, and never on firmware: clang may not find the C library of another processor. Its fixes are offered in Problems, one
  or all of a kind, as it proposes them; the other ways a note proposes are left out, and clippy's fixes are not offered this way.
- "Find Memory Errors": a Mac's report does not name a function the compiler put inside its caller, so the error is shown at the line of the caller.
- "Find Memory Errors" was tried on Linux with GCC and on a Mac by its tests only; on Windows only AddressSanitizer exists, and it was
  never tried either. In Rust, Miri was tried on Linux only, with a nightly toolchain: the whole set of tests runs (no test alone), the crates that run their tests with a
  harness of their own are left out, and it is slow, as every round of the tests goes through cargo and runs in an interpreter.
- An object that ccache gives from another folder (`hash_dir = false`) names that folder in its debug information: the errors found in it are not on the project's line.
- CMake: Visual Studio's configurations were never tried.
- A failed test of Meson or CMake opens at its line when it says it as one of the frameworks `plugins/failing_place.py` lists does (read from
  written examples, never from a real run of each).
- MSVC's errors were read from written examples, never from a real build. A compiler's message is put together again from the rows of a narrow
  terminal by GCC's and clang's caret line: without one (`-fno-diagnostics-show-caret`), a column after a tab or a non-ASCII letter is read as clang's.
- JavaScript: a `test` script that runs a framework twice (Vite's: the unit tests, then those in a browser) gives the results of its last run only. The browsers of
  Playwright are named when they are missing, not looked for before the tests run. yarn 2 and later is installed for Candide, from npm's
  `@yarnpkg/cli-dist`, in a place of its own for each version; it was never run for real, only as the stand-in the tests make, and a `yarnPath` is
  looked for in the folder the packages are installed from only, not in the folders above it.
- "Find the Commit That Broke It": never the tests of Make, Arduino, PlatformIO or an FPGA, nor an example of Rust's documentation; a crate, a package or a test
  file that had another name in older commits stops the search there. The packages the project is installed with are those of today,
  not those of the commit tried, a Node project's `node_modules` being linked into the copy; submodules are not fetched; only the first parents are walked,
  so a merge is named and never the commit inside it; of a longer history the last 1000 commits.
- A test of Meson or CMake is tried with a build folder of Ninja, made with the options chosen for today's build folder: a folder
  that a multi-config generator makes, or a preset of CMake, is not tried as it is. The archives Meson downloaded are used again when the project has
  a `subprojects/packagecache`; what CMake fetches is downloaded again in the copy.
- Meson's wraps with a `patch_directory` (#1): a wrap file that changed does not copy its patch files again by itself, nor offer to; whether the
  folder was downloaded with the wrap as it is now (Meson's `.meson-subproject-wrap-hash.txt`) is not said.

## Project templates

- An update of a PRISM app where the user changed the lines next to PRISM's version leaves the old version in that
  file: PRISM's template should name the release itself.

## Notifications

- Mac: a click on an older notification opens the panel of the newest one (a script is not told which one was clicked);
  the picture on them is a script's, not Candide's.
- Windows (an icon beside the clock, `core/win_notifier.py`): never run on a real Windows, only its calls with Wine. To see there: the
  notification itself, that a click brings the window to the front, and whose name and icon Windows puts on it (Python's, maybe). A click on
  an older one opens the panel of the newest one, as on a Mac.

## Terminal and consoles

- Windows: never run on a real Windows. PRISM's part ran with Wine, which has no new sizes; Candide's panel there only has tests that the
  CI must run. To see there: PowerShell 7 from the Store, the text after the panel changes its size, Ctrl+C, and closing Candide with a
  program that runs.
- Windows: a shell with a window it opened (an editor) counts as busy, and closing asks; that window is ended too when the shell takes
  more than a second to end.
- Windows: in cmd, a program of the project's folder needs `.\` before its name, as in PowerShell (Candide sets
  `NoDefaultCurrentDirectoryInExePath`).
- No pictures.

## Git panel

- Who wrote each line: off for a file over 1 MB, and not in the cells of a notebook.
- A binary file with a conflict: only a whole side can be taken, from its row.
- Conflicts inside notebooks (`.ipynb`), merged cell by cell: when both sides changed a cell's tags in an older notebook, whose cells have no
  names, yours stay and it is not said.
- Staging one hunk is not offered for a submodule or a binary file. A notebook is staged by cells: a new one, or a change of its kernel, goes as a
  whole, and agents have no command for one cell (`git.stage_lines` counts the lines of the file).
- A commit is moved one step at a time, and not across a merge; nor are commits joined across one.
- "Take back" knows the last thing done from this window only: not a rename, a branch deleted on the server, nor a rebase or merge that
  stopped at conflicts and went on.
- In a folder that is a part of its repository, Abort, a hard reset and Drop also touch the files outside of it: the local history does not
  have those, and the question says so.
- Commits that are signed with a key that asks for its password in a terminal were not tried.
- What the hooks of a commit found is read from a few shapes of line only (`path:line:col: words`, `path:line: words`, ruff's and rustc's
  ` --> path:line:col`, check-yaml's `in "path", line N, column M`, check-json's). What a hook says otherwise is in the Run panel, not in the Problems, and at most 500 problems
  are kept. A Windows path (`C:\a\b.py:3: ...`) is not read as one.
- The hooks of a push are not read this way, only those of a commit: git's output there is the status bar's last line.
- A repository whose top is above the opened folder is not offered the hook: pre-commit reads its configuration at the top.

## GitHub workflows

- Only the files directly in `.github/workflows` are read: those of another CI (GitLab's, Jenkins'), and the `action.yml` of a composite
  action, are not checked.
- Tried with actionlint 1.7.12 on Linux only: on 43 workflows of real projects.
- In a folder that is not trusted only the workflow's own text is checked: neither the scripts of its steps nor the project's own actions.
- A workflow over 1 MB is not checked, and a project with more than 200 of them has only the first 200 read; nothing says so.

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
- What Fills a Program reads ELF files only: not the programs of macOS and Windows. The lines of its 1,500 largest functions are asked for; a variable
  has none, and the language server finds it. A program that was stripped shows its sections only.
- Stack of a Program compiles every file of the build again, those of its other programs too (105 s for a firmware of 225 files, of PRISM). The
  C library's own functions are not known, nor what a pointer calls: "+" says so. Of functions that call each other in a circle, some are given less
  than the longest way round. Inlining across files (`-flto`) is left out: the real stack is another one then. Compared with no measure on a board yet.
- Trends: "Longest functions" opens every file in its language server, three at a time: slow for a large C++ project (it goes on while the
  chart is shown, and keeps what it has).
- Waves: a change inside a column is not placed finer than the column. A VCD file is read up to 200 MB or 3 million changes, and it is said.
- From the waves to the code: the code is read as text. In Python a module's label is followed when `m.submodules.name = ...` says its class, or a
  name set to it in the same class; for one added without a name, one of a base class, and Migen's waves, which name no module, a list of the modules that
  have such a signal is shown. "Show in Waves" in the code shows every signal of that name (from a wire of the block diagram, those of its module only).
- Waves compared: only the last run and the one before are kept, so after two tries the run before both is gone (copy its file from `build/sim` to keep
  it). Two simulations are compared time by time: one that is late by a clock differs everywhere after. Of a Python file the first 50 simulations are kept.
- Libraries of VHDL: when many designs in one repository have modules of the same names, the language server gets one library for each folder, so what one
  folder uses of another as `work.x` is not found there (GHDL finds it). A library outside the project (GRLIB, `unisim`) cannot be named yet. Tried on LPP's VHD_Lib.
- A design of both VHDL and Verilog has its diagram and its bitstream, but a test bench in VHDL cannot use a module in Verilog, and
  it is said. One in Verilog gives a module in VHDL the same values everywhere, each a number, a text or a constant that is one, and simulates
  what GHDL can synthesize. From Verilog, a generic is a number, a boolean, a bit, bits or a text; a Verilog module used in VHDL is spelled in its component as it is in Verilog.
- Block diagram: past 200
  boxes only those nearest the module's ports are drawn, and it is said (a filter shows the others). A clock is drawn to what reads it as data; what a
  block of the chip does with one is not known, so its pins only name it.
- FPGA boards: nothing was loaded into a real board yet, nor written to a flash; those of the iCE40 are written by `iceprog`, never tried. The size of a ULX3S's chip is asked in New Project, and checked
  against the board before loading, by a name openFPGALoader is expected to say; its flash is not written when the board does not say it.
- The chip and VHDL: a cell leads to its line with the GHDL that Set Up Tools gets; older ones, as the distributions have, were not tried.
- Amaranth and LiteX: Candide's own steps make the bitstream (Amaranth's for Gowin asks for a `nextpnr-gowin` that is no longer in the tools). What a
  platform adds to Yosys's synthesis is taken when it is an option Candide knows that names no file; the others are said in the build's result. What it
  adds to nextpnr or to the packer (`nextpnr_opts`, `ecppack_opts`), and scripts of its own, are not taken. The place of a
  module in the diagram is known for Amaranth; LiteX writes none. A project whose `pyproject.toml` does not name them needs a `fpga.toml`. A
  test bench counts one test, also when its file has several simulations: the waves shown first are those of the first that fails, else of the last.
- LiteX: its processor was built for the three boards with xPack's RISC-V GCC only; those of the distributions were not tried.
- Board panel: the serial port of Windows was never tried there, only its reader on Linux; whether the board is plugged in is known on Linux, and on Windows once it shows a serial port, by the USB numbers
  of its own socket: two kinds of boards with the same chip (a Tang Nano 20K shows as any FT2232) look the same. The monitor was tried on a
  pseudo-terminal, never on a real port, nor on a Mac.
- Zephyr: tried with 4.5 on Linux (set up and built for two Nucleos; `west flash` up to the maker's program, which was not there), never on a real board. A
  board Candide has no file for is loaded, not debugged. Its build with `--sysbuild` (several programs in one) is not known, nor a project with several applications below its top before one is set up. A program in
  QEMU (`run_qemu`) is debugged on Linux only so far (tried with a Cortex-M4), when ninja builds it and its console is the usual one. A Mac was not tried, Windows is refused.
- Microcontroller boards: no program was loaded into a real board yet, by OpenOCD, dfu-util, esptool, picotool or arduino-cli; the LEDs were seen to blink in
  emulators only; the ESP32 ones and the Pico 2's only compiled. The chip is asked before an STM32 is written, tried with the real
  OpenOCD but no chip; by its USB, a Black Pill says only its flash: an STM32F401CE passes for an STM32F411CE. An STM32H745 or H747 has the number of
  the H743, and some boards feed it as the H7B3I-DK does: there, the Nucleo-H743ZI's program can still lock it until it is started with BOOT0 held.
- Microcontroller boards: the RAM counted is the chip's main one. The Board panel does not say whether an ESP32 is plugged in: boards of the
  same name were sold with several USB chips; nor a Black Pill or a Pico, which show on USB as a board to load only while they wait for a program. A Pico 2 is built for its ARM cores,
  not its RISC-V ones, and `picotool` is not told which chip to expect.
  An agent cannot name a target that loads (`flash`, `erase-flash`): it builds programs and libraries only, and `mcu.load` asks. One that may edit
  the build files could still make the ordinary build do it, and one with a shell of its own runs what that shell is allowed. ESP-IDF on Windows and on a Mac is as its documents say, not tried.
- Debugging on a board: tried with the real gdb on an emulated STM32F4 and an emulated Pico, never with OpenOCD holding a chip; an ESP32 only with stand-ins. An ESP32,
  an ESP32-S2, an ESP32-C2 and an Arduino are not debugged: they need a probe Candide does not know. The chip's registers are shown by the maker's SVD
  file; they are read, not written; many files
  do not say which registers change when they are read, and opening their peripheral then reads them. What the program
  prints comes by its serial port only: neither RTT nor SWO is read. Stop does not cut the writing of the program short.
- Faults, FreeRTOS tasks and the lines of a crash: tried with the real gdb and FreeRTOS 11 on an emulated Cortex-M4; never on a chip, nor with the
  FreeRTOS of ESP-IDF, whose second processor's task is shown as ready. The variables of a task that waits, and where it is in the code, are not shown. The tasks of
  Zephyr, ThreadX or RTX have no list. An address the board writes is looked up in the program as last built, which may be newer than the board's.
- STM32 chips named by `board.toml`, a `.ioc` file or a linker script: OpenOCD 0.12 takes the files Candide gives it for each family, but none was loaded for real.
  Neither the WBA, N6, H5 and H7RS families nor the processors of an MP1 are known. A project of STM32CubeIDE or of Keil µVision is
  built from the CMake files Candide writes once: what is changed later in the other program is not followed. Of 27 Keil projects of GitHub, most take the headers of
  the chip from Keil's own packages, which Candide names and does not download; functions in ARM's assembly are named with their line, and only the smallest are given
  in the words of GCC. The start of such a program was tried on an emulated STM32F100, never on a chip. IAR's projects are not read.
- What a linker says: seen with GNU's, lld and mold on Linux, and with ARM's. What Apple's and Microsoft's say is read as their manuals show it, never tried.
- Arduino: a sketch's completion and errors come from arduino-language-server, tried on Linux only and with an Uno; it is installed by hand, from its
  releases page. The .cpp and .h
  files beside a sketch have clangd with the board's headers, tried with an Uno only; a library installed in the terminal is seen there after
  a build, and a sketch with profiles has them after its first build. A folder of several sketches is not built: open the folder of one. A sketch in a
  folder of another name, as an agent's copy, is built from a copy, made again each time. A sketch whose `sketch.yaml` has a profile takes only the libraries written there: Candide installs one, but does not write it in the profile.
- cocotb: a test that a `TestFactory` makes, and the cases of one written for several (`@cocotb.parametrize`), are rows of the Tests panel once a run
  told them; a design in both VHDL and Verilog is not simulated with it; no parameters of the design may be chosen; only a Makefile's TOPLEVEL is read.
  Tried on Linux only, with cocotb 2.1 and 1.9.
- Proofs: a design in both VHDL and Verilog is not proved; the immediate `assert` inside a VHDL process is dropped by GHDL without a word, only PSL
  counts; `|->`, `|=>` and sequences of SystemVerilog are not read by the free tools. SymbiYosys was tried on Linux only.
- Language servers from GitHub: tried on Linux only. No VHDL server for a Mac with an Intel processor nor for Linux on ARM. A Coq file (`.v`) counts as Verilog.
- FPGA tools: the download was tried on Linux only; there is no GHDL in it for Windows. Old copies are replaced when asked, never by themselves.

## PRISM

- Code folding goes by the indent and the braces, not by what a language server says.
- Zoom: only an SDL window has it, not a framebuffer target (`FrameOptions::ui_scale`, fixed at the start); never seen on a Mac or with WebGPU.
  A text that wraps gives way in its own row only, not through a column inside a row.
- WebGPU: gradients never checked in a browser.
- The file watcher on a Mac and Windows says nothing of a folder or file made and removed within a moment. Who listed the folder in between, as Candide
  may, keeps it until the next change.
- Fields made while a window runs (`Model.new_field` in Python) stay until the window closes, also once nothing shows them: each notebook cell or
  CI run opened leaves a few. Let one go when nothing holds its handle and no widget shows it.
- A file that is one line of 2 MB: with View > In the Editor > Wrap Long Lines each letter typed takes about 0.4 s, as the whole line is laid
  out again (0.1 s without wrapping). A line of more than 20,000 bytes has no colours.

## Never checked on a real machine

- macOS: the menu bar, the terminal, notifications of quitting, pasted pictures.
- Windows: Candide as a whole since 2026-12-22; that a program of the project's own folder is never taken for git or another tool
  (`complete_path`; a build that counts on the opposite would need `.\tool`). Candide's CI needs prism-gui 0.1.16 to run.
