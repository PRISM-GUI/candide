# Candide

A code editor built on [PRISM](https://github.com/PRISM-GUI/PRISM), where AI agents edit alongside
you as peers.

> *Il faut cultiver notre jardin.* -- Voltaire, *Candide*

## The name

The IDE is in the word: cand-IDE. In Voltaire's novel, Candide is the optimist who is taught that
all is for the best in the best of all possible worlds. An AI agent reporting that everything went
well is that kind of optimism, so Candide shows you exactly what the agent changed, and you decide.
The book ends with "we must tend our garden": your code is your garden.

## What it aims to be

- **Agents are peers.** An agent edits the same shared document as you, through
  [ycpp](https://github.com/PRISM-GUI/ycpp), PRISM's Yjs-compatible CRDT. Its edits show as
  tracked changes you accept or reject, and you both keep typing meanwhile.
- **Co-editing.** People join the same document over the same protocol, and any Yjs client can too.
- **Desktop and browser.** The same app runs natively and in a web page through Pyodide. Every
  integration (language servers, git, agents) sits behind a small interface with a desktop and a
  browser version; peers meet over the network either way.
- **Useful features, kept simple.** Python decides what happens; PRISM's C++ does the heavy work
  (the text buffer, layout, drawing, merging). Language servers, git, tree-sitter and AI SDKs come
  from Python packages instead of being rewritten.

## What it does today

Candide is early, but it is used every day on its own code and on PRISM's.

- **Editing.** Files open in tabs you can move and split (Ctrl+Alt+\\ puts one beside the others, and back); each opens again where its
  caret was. F4 goes to the next error, Shift+F4 to the one before. Ctrl+Alt+B marks a line with a bookmark: Ctrl+Alt+J goes to the next one, Go > Bookmarks… lists them. Ctrl+J shows or hides the last panel. File > Open Folder (Ctrl+O) and Open Recent open another project. Go to File (Ctrl+P), which takes a place too (`app.py:42`, or a line
  pasted from a compiler or a traceback), Go to Line (Ctrl+G), the command palette
  (Ctrl+Shift+P: everything the menus have, by its words), New File (Ctrl+N; `folder/name.py` makes the folder), Save All (Ctrl+Alt+S), Reopen Closed Tab (Ctrl+Shift+T),
  Expand and Shrink Selection (Shift+Alt+Right and Left), Format Selection (Ctrl+K Ctrl+F: only the selected lines, by ruff, black, clang-format or the language server), Organize Imports (Shift+Alt+O; the settings can do it at each save), syntax colouring for 280 languages (KDE's
  definitions), code folding (the triangles beside the lines; Ctrl+- and Ctrl+=). Drop files on the window to open them, or a picture to show it to the agent. A Markdown page is shown beside its source as on GitHub, with its pictures and badges; one that cannot be shown is in Problems. Issues, pull requests and releases show the pictures GitHub hosts.
- **Two files compared.** Right-click a file in the Files panel, "Compare with…", or File > Compare With… for the one shown: the
  difference opens in a tab, what is not saved yet included.
- **Pictures and data files.** A picture opens as one, with its size. A CSV, TSV, JSON lines or Parquet file opens as a table: type
  `speed > 400 order by time` to see only those rows (it is SQL's WHERE), and choose the columns to plot. Millions of rows are read
  in the background. "Open as text" is there too. A CDF, HDF5, NetCDF or FITS file shows its variables, with what they are and their
  units; the one you select is drawn against its time, as curves or as a spectrogram, and Ctrl+click draws several: together when
  they have the same unit, else one below the other over the same time. A variable with more axes (a particle distribution) has a
  choice of the two that are drawn, and of where the others are cut. "About the file" unfolds what the file says of itself. This
  needs `pycdfpp` (CDF), `h5py` (HDF5, NetCDF 4) or `numpy` (NetCDF 3, FITS; `astropy` for its compressed images) in the project's Python: the page offers to install it.
- **A project just opened?** The Start tab says what Candide found (build system, Python, tests, GitHub) and what is left
  to do, a build folder say; a click does it.
- **Something failed?** The panel that shows a failed build, test run or program has "Ask an agent…": you read and
  change what it is told, then a new agent takes it, or one that already runs: a conversation of the Agents panel, or an
  agent in a Herdr terminal. Lines you select in the editor go the same way, by a right click.
- **Missing a tool?** Candide says what a project needs and is not installed. "Set Up Tools…" lists everything in use and
  puts the right command for your system in a terminal; you run it, and the list looks again. It also says whether each agent
  is logged in, when that can be known, and offers again what you once refused for the project.
- **Python environments.** A project without one gets an offer: Candide makes `.venv` with uv (or pip) and
  installs what the project asks for; it shows the commands first. When the dependencies change later, after a pull say, it offers to install them. The status bar says which Python is used.
- **Search.** Ctrl+Shift+F searches the project's files as you type: whole words, case, regular
  expressions, in the folders or file patterns you name. It replaces too, in one go; lines you leave
  out stay as they are. Files git ignores are skipped unless you give a path to them (`./build`).
- **Languages.** Python through basedpyright (or ty, pyright, pylsp: "Choose Language Server…"),
  C and C++ through clangd with the active build folder's `compile_commands.json`, Rust, Fortran and more: see
  [Languages](#languages). Hover, go to
  definition and declaration, references, symbols, rename, problems as you type, and the quick fixes and refactorings each server knows (Ctrl+.). One that creates, renames or deletes files is shown first, and Edit > Undo File Changes takes it back.
- Rename or move a file from the Files panel: its tab (with what can be undone), its breakpoints, its open diff and what names it follow: Python's
  imports, the code below them and modules named in strings, CI files and Markdown pages, `#include` lines, JavaScript's and TypeScript's imports (by an alias of `tsconfig.json` or `package.json` too),
  the sources in Meson's and CMake's files, also those put together from a variable. What only you can tell is
  said. A source file renamed in a terminal or by an agent is noticed, and one line offers the same.
  Types, functions and macros have the colour the server gives them. "View > Types and Argument Names" shows, within the lines, what the
  code leaves out. A function picked from the completions brings its arguments: Tab goes from one to the next.
- **Exploring code.** The Outline panel lists what the shown file is made of, its classes and functions or a page's headings, and follows the caret.
  The symbol graph shows who calls what, around the symbol under the caret.
  The module map shows which folders and files use which, at the scale of the whole project, what all the others use last. Red links
  close a circle, faint ones repeat what others say, and a click on a box shows its own links;
  click a folder to go inside it. As a matrix, it stays readable when thirty folders all know each other.
- **Assembly.** Right-click in a C or C++ file > Show Assembly: what the compiler makes of the function, or of the selected lines, beside
  the code and kept up to date while you type. A line chosen on one side lights up the other. Choose the optimisation level, another compiler
  or more flags there; Compare puts a second result beside the first and marks what differs. Nothing is written in the build folder.
- **Building and running.** Meson, CMake, Cargo, Go and Node projects build and test from the Build menu,
  with errors listed in Problems. Build options, targets, Meson's wraps and what a CMake project downloads have their own
  panel. The first build asks how to set the build folder up, then goes on by itself; CMake's presets are in the Build menu.
  The option `b_coverage` of a Meson folder, `--coverage` of a CMake one, shows in the editors which lines the tests ran; for Rust, Go and
  JavaScript, "Coverage" in the Tests panel does.
  Run a file or a target from the Run menu. The menus only show what fits the project.
  Building, running, testing and debugging save the files you edited first. The status bar says how many are not saved; a click saves them.
- **Debugging.** Breakpoints, stepping, variables and an expression console, through debugpy for
  Python, gdb or lldb-dap for C, C++, Rust and Fortran, and js-debug for JavaScript and TypeScript.
  "Debug a Running Program…" (or a right click on its row in the Monitor) joins one that hangs, say: it shows where it is, and goes on when you leave it.
- **Profiles.** "Run > Profile File" runs the shown Python file, "Profile Target…" a compiled program (Linux, with `perf`), and shows where
  the time went: a flame graph, and the functions with their own and total time. An agent can be asked how to make
  it faster. A `.folded` file, as py-spy writes, opens the same way.
- **History.** The Git panel's second tab: the project's commits as a graph of its branches, at once on 100,000 commits, with a search over all of them.
  The chosen commit shows its message and files; right-click to see its diff, check it out, start a branch there or ask an
  agent about it. Right-click a file for its own history, through its renames. A click on the bar over time above the list goes to
  that day, week or month; so does a date typed in the search (`2025-11`, `2025-11-03`), then Enter.
  "Change this commit…", in the same menu, gives an older commit another message, joins it with the one before it, moves it by one or takes it out of the
  branch; it says so first when the server has it already. To join several, "Mark" one, then right-click the other end.
  For one file or for the lines you selected ("History of these lines"), it also says how many commits changed them and who made
  them (`git.churn` for agents).
- **What a file was before.** Candide keeps a version at each save, and each time an agent, a tool or git changes a file, with who
  wrote it when it is known. "History of this file" shows them among its commits: open the change since one, or take it back in the
  editor. File, Deleted Files… brings deleted ones back. Kept on this computer only, outside the project, for 30 days (50 versions a file,
  50 MB a project); nothing for files git ignores, binary ones or those over 1 MB.
- **Monitor.** What each program started here uses, with its children: builds, tests, runs, agents, language servers. Curves of
  the last hour, peaks, disk use, and Stop; the peaks of the days before are in the Trends tab. A notification when one takes half of the machine's memory or keeps a core busy for 30
  minutes (`memory_alert_percent` and `cpu_alert_minutes` in the settings file). Agents can read all of it.
  Memory that several processes share is split between them on Linux; elsewhere it counts in each.
- **Git and GitHub.** The Git panel stages, commits, pulls, pushes, switches and makes branches, with diffs in tabs and
  change bars in the editor. With nothing staged, its button commits every change. The GitHub panel lists, checks out and opens pull requests, through `gh`.
  - *Part of a file.* In a file's diff, "Stage" and "Discard" stand above each change; a right click, or Ctrl+Alt+A and Ctrl+Alt+Z,
    does it for the selected lines.
  - *The last commit.* The "…" menu of the Changes tab amends it (its message comes back in the box) or undoes it. When the server has it
    already, Candide asks first, and the next push asks before it replaces it there.
  - *Conflicts.* They are the first rows of the Changes tab. In the editor, each has "Take yours", "Take theirs", "Take both" and "Ask an
    agent…" above it, with the branches' names, the right way round in a rebase too; Alt+F5 goes to the next one. A line above
    the changes says what is under way (a merge, a rebase and how far it is), with Continue, Skip and Abort. A notebook has "Merge cell by
    cell": what each side changed or ran again comes together, and only a cell that both changed asks which text to keep.
  - *Taking it back.* After a branch is deleted, merged or reset, or commits are joined, moved or amended, "Take back" is the first item of
    the pane's "…" menu.
  - *Branches.* A click on the branch's name lists them; a right click on one merges it into yours, rebases yours onto it, renames it or
    deletes it. Commits that are nowhere else are counted before they go, and the server's branch has a question of its own. When you and
    the server both have new commits, a pull asks: merge or rebase, this time or always in this project.
  - *Set aside.* "Set changes aside…" in the same menu puts them away with a name (git's stash); they stay in the list, to look at, take
    back or drop. When they are in the way of a checkout, one line offers to carry them along.
  - *Who wrote this line.* The status bar says it for the caret's line; a click opens the commit in the History tab. "View > Who Wrote Each
    Line" says it for all of them, left of the line numbers.
  - *From an older commit.* A right click in the History tab copies it to your branch, undoes it with a new commit, tags it, or resets the
    branch to it. One on a commit with a tag pushes the tag or deletes it; "Push all tags…" is in the "…" menu.
  - What throws away lines (Discard, Drop, Abort, a hard reset) puts the files in the local history first, and says which ones it cannot keep.
- **FPGA modules.** "New Project… > FPGA module" makes a small module and its test bench, in VHDL, Verilog, Amaranth or Migen. F5 simulates it
  (with GHDL or Icarus Verilog, which Set Up Tools can download, or in Python) and opens its waves: values where they start, zoom, a cursor with each
  signal's value, the time between two places. A test bench is also a test: one that fails opens its waves at the time it failed.
  The design is also a diagram: its modules as boxes, the wires between them with their names and widths.
  "FPGA board" makes a blinking LED for a Tang Nano 20K, a ULX3S or an Olimex GateMateA1-EVB: Ctrl+B makes the bitstream with Yosys and
  nextpnr, "Build > Load into the Board" runs it, and the Board panel shows how full the chip is and what the board writes on its serial port. With LiteX, it can be a small processor with a serial port.
- **Microcontrollers.** "New Project… > Microcontroller board" makes a blinking LED, in C++ or C, for an STM32 (two Discovery kits, four
  Nucleos, the Black Pill), a Raspberry Pi Pico or Pico 2, an Arduino (Uno, Nano, Mega, Uno R4), or an ESP32 (DevKits of the ESP32, S3, C3 and C6, the ESP32-S31-Korvo-1). Ctrl+B builds it and says how full
  the chip is, "Build > Load into the Board" writes it to the board, the Board panel shows what it writes on its serial port, and
  "Debug > Debug on the Board" stops it at your breakpoints. A firmware of your own is recognised too.
- **Tests.** The Tests panel lists the project's tests (Meson, CMake, Cargo, Go, vitest, jest, node or pytest, and test benches) with their last results:
  run all, one, or the failed ones, go to the failing line, debug a test.
- **Diagrams.** A `.mmd` file, or a Mermaid block of a Markdown file, opens as a drawing: flowcharts, class,
  sequence, state, entity, requirement and block diagrams, mindmaps, timelines, git graphs, gantts, journeys, quadrants, boards
  (`kanban`), packets, flows (`sankey`), and charts (`xychart`, and `pie` drawn as bars). A box linked to code opens it with a double click, and
  one whose link leads nowhere turns red. Agents draw them too. A right click saves the whole of a
  diagram, or of the symbol graph and the module map, as SVG or PNG.
- **Terminals.** Real ones (Ghostty's engine), from View > Terminal or the Terminal's tab, in the project's folder, with
  your shell or the one you pick in the settings. On Windows (10 1809 or newer) that is PowerShell 7 when it is there, else Windows
  PowerShell, else cmd. New there, and not tried on a real Windows yet.
- **Trends.** Every build and test run is kept with its date and commit. "Build > Trends" plots
  them: warnings, compile time per file, time per test, tests that got slower or fail now and then. It also has the files
  that change most and have problems, and the project's TODO, FIXME and HACK notes.
- **A Python console** (IPython) in the bottom panel.
- **Jupyter notebooks.** An `.ipynb` file opens as a page: its text, code, tables, pictures and errors, each cell edited
  in its place. Shift+Enter runs a cell and goes to the next one, Ctrl+Enter only runs it, the arrows go from cell to
  cell, Enter edits a text, Ctrl+F finds in all of them; the rest is in the Notebook menu and on a right click. Cells run in the project's own Python, which needs `ipykernel`: Candide offers to install it.
  F12, Shift+F12 and F2 (definition, uses, rename) work in a cell, for all cells and the project's files; a name renamed in a file is renamed in the notebooks that use it.
  Formulas (`$$ ... $$`) are drawn, there and in Markdown pages, where a `math` block is one too; sympy's results as well.
  "Notebook > Kernel" lists the other Jupyter kernels of the machine (R, Julia...). When a cell asks something (`input()`), a line under it takes the answer.
  Nothing runs, and nothing is loaded from the web, when a notebook opens. A saved file only changes where you changed it.
  Agents can read cells, and change and run them once you agree (`notebook.*`).
- **Agents.** Claude Code, opencode and Mistral Vibe side by side in the Agents panel. Each session gets Candide's
  tools over MCP and a preamble saying what to use them for, and works in this folder or in its
  own git worktree.

A missing language server is installed on request, into Candide's own tools environment
(`~/.local/share/candide/tools` on Linux, `~/Library/Application Support/candide/tools` on macOS,
`%LOCALAPPDATA%\candide\tools` on Windows). Nothing goes into your system or your project.
"Update Language Servers" upgrades them. A server found on the PATH is used when the tools
environment does not have it.

## Languages

| Language | Language server | Formatter | Builds and runs |
| --- | --- | --- | --- |
| Python | basedpyright, ty, pyright, pylsp | ruff, black | files, pytest, debugpy |
| C, C++ | clangd | clangd, clang-format | Meson, CMake; gdb, lldb-dap |
| Rust | rust-analyzer | rustfmt | Cargo, a file alone; gdb, lldb-dap |
| Fortran | fortls | fprettify | Meson, CMake, a file and the modules beside it with gfortran; gdb |
| JavaScript, TypeScript | typescript-language-server | prettier | the scripts of package.json, vitest, jest, `node --test`; "Run File" with node (24 runs `.ts` too); js-debug |
| Go | gopls | gopls | go; delve |
| Bash | bash-language-server | shfmt | no |
| LaTeX | texlab | latexindent | no |
| YAML, JSON | yaml-language-server, vscode-json-language-server | the server, prettier | |
| TOML | tombi | tombi | |
| CMake's files | neocmakelsp | gersemi | |
| Meson's files | none that is still maintained | `meson format` | |

"Choose Language Server…" says what the shown file can use. Candide installs those that come from PyPI or npm, once you agree, in its
own tools environment; for the others (rust-analyzer, gopls, texlab, neocmakelsp) it gives the command to type or the page to go to. The
settings, build and data files of the last rows are formatted on save only when you chose a formatter for them. rust-analyzer, gopls, texlab, the
TypeScript server, prettier and gersemi run what the project brings, fortls and neocmakelsp obey settings of the project, and the YAML and TOML
servers fetch the schema a file names: they start only in a folder you trust. The JSON server starts everywhere, but in a folder you do not trust it reads no schema. A language is a small file in
[src/candide/languages](src/candide/languages).

### Rust

A folder with a `Cargo.toml` is a Cargo project, unless it has a `meson.build` or a `CMakeLists.txt` too: those then build it. The crate that a
`pyproject.toml` gives to maturin (`manifest-path`) counts as well. The Cargo panel chooses the profile (debug, release and those of the
project) and the features; "Build Target…", "Run Target…" and "Debug Target…" know the programs and the examples. "Run File" on `src/main.rs`
or on an example runs that program.

The Tests panel lists the tests as they are written in the sources, before anything is built, and those of the documentation once they ran. A
Python package written in Rust shows its Rust tests and its pytest ones together; when those need the module and it is not built, Candide
offers to build it (`maturin develop`). A file of tests with a harness of its own (`harness = false`) is one test. "Run Target…" lists the
benchmarks too.

"Build > Check the Code" runs clippy: what it says is in Problems, and stays there when you build. rust-analyzer reads the code with the
features chosen in the Cargo panel.

Cargo runs programs that a project brings (build scripts, macros). In a folder you do not trust nothing of it runs, not even to list what the
project builds.

### Go

A folder with a `go.mod` or a `go.work` builds with go. "Build > Check the Code" runs `go vet`. The Tests panel lists the tests as they are
written in the sources, then each case of `t.Run` once it ran, with its time. "Debug Target…" and "Debug" on a test need
[delve](https://github.com/go-delve/delve). The programs go in `.candide/go`, nothing in your folders. Candide never lets go download another
version of itself, even when `go.mod` asks for one. In a folder you do not trust, go does not run.

The modules of folders below count too, down to two folders. One is worked on at a time: "Build > Go Module…" chooses which. Those a `go.work` puts
together are worked on as one.

### JavaScript and TypeScript

A folder with a `package.json`, and none of the build systems above at its root, has a Node panel with its scripts: a double click runs one, "Build" runs
the `build` script. npm, pnpm, yarn or bun runs them, by the lock file there is; npm comes with Candide. When the packages are not installed,
one line above the files offers to do it.

The packages of folders below are in the same panel, their scripts named after their folder (`web: build`): those that the project's workspace names
(npm's, yarn's, bun's or pnpm's), and any other down to two folders. Each script and test runs in its package's folder. "Build" is the project's own `build`, or
that of each package when it has none.

Where the `test` script starts vitest, jest or `node --test`, the Tests panel lists the tests one by one, as they are written in the sources,
and runs those you choose. Any other `test` script shows as one test. Installing, running and testing run the project's code: in a trusted
folder only, and an agent asks you first.

"Debug File", "Debug Target…" (a script of `package.json`) and "Debug" on a test use [js-debug](https://github.com/microsoft/vscode-js-debug),
VS Code's own debugger. Candide offers to download it the first time (1.3 MB, one known version, checked). A program made of several processes
is one session: each process is one of its threads, and "Continue" is for all of them. TypeScript stops in the `.ts` file, run by node as it is or
compiled with source maps. This debugger does not start on Windows yet.

### Fortran

Meson and CMake projects in Fortran build, run, test and debug as those in C++ do, and gfortran's messages are in Problems. In a folder without
a build system, "Run File" and "Debug File" compile the shown file with gfortran, with the files of its folder that have the modules it uses, and leave nothing in the folder.

## Agents

The Agents panel runs Claude Code, opencode and Mistral Vibe side by side. Each session is a separate agent
process.

Candide gives each session its own tools over MCP: build, test, finding and renaming names, the symbol
graph, the debugger, diagrams, git, GitHub's issues and failed runs, what you are looking at in the window,
and every other Candide command. A preamble tells the agent what they are for and when to use
them. A command that changes something asks you first, unless auto mode is on.

A session works either in the open folder or in its own git worktree on a new branch. Merge
commits whatever the agent left and merges its branch into yours. Discard removes the worktree and
its branch. Leftover worktrees stay on disk when you close Candide; the panel lists them so you
can merge or discard them later.

**Review.** Instead of merging a worktree session at once, choose Review in its ⋯ menu (or R on a
leftover). The panel lists the changed files. Each opens in a review tab: the agent's version,
with "Keep · Drop" above each change and the removed lines struck through. Keep copies the change
into your file; Drop takes it out of the agent's. The Review menu does the same from the keyboard
on the change at the caret: Keep Change (Ctrl+Alt+K), Drop Change (Ctrl+Alt+R), Next Change
(Alt+F5) and Previous Change (Shift+Alt+F5), which go on to the next or previous file, and Keep
All Changes (Ctrl+Alt+Shift+K), which leaves the changes that conflict with yours. You can edit a
review tab and save it into the worktree. While the agent is working, Drop and saving are refused;
the list refreshes when its turn ends.
In the list, K keeps every change of a file and D drops them. A notebook shows its cells, not its
JSON: new results of a cell are one change, named, and a change that would leave the notebook
unreadable without the others is refused.

**Model, effort, mode and usage.** The menus under the prompt come from the agent itself: its models,
its effort levels, what it may do without asking, and under ⋯ whatever else it offers. The line below
tells what is set, how full the conversation is, what it cost, and how much of your plan's limits is
used, when the agent says so.

The next session of the same agent starts with the model and effort you last picked, never with its mode.

**On another machine.** In the "+" popup, "Runs on: Another machine…" takes a host of your ssh configuration and a clone of this
project there, as `box:~/prog/project`. The agent works there, in a git worktree of its own that starts from your last commit, and you see
its chat, its questions and its changes here: Review, Keep, Drop, Merge and Discard are the same. Its files are copied here after each turn.
`ssh box` has to work without a password, and the agent must be installed and logged in there. It does not get Candide's own tools, and Git LFS files are only pointers there. When the
connection is lost, "Continue" in the ⋯ menu takes the conversation up again.

**In the prompt**, `/` lists the agent's commands, `@` the project's files, `#` its symbols and its GitHub
issues and pull requests (by number, or a word of the title). Up and Down choose, Enter completes. A file
named with `@` goes to the agent along with the prompt.

**Pictures** the agent names show when they are files of the project. One on the web is not asked for by itself, since its
address can carry out what the agent read: right-click the chat, and choose it by its address.

**While the agent works** you can go on writing: Enter puts the message in line, and it goes when the turn ends.
The line above the prompt shows the next one; its button brings it back to the prompt. When you cancel the turn,
nothing in line is sent.

**Continuing a session.** "Continue" in the ⋯ menu takes up a session that just ended. For an older one, press + and choose a past session under Session: the agent shows the
conversation again and goes on from there. A worktree session goes back to its worktree, as long as
you have not discarded it.

Auto mode is off by default. Turn it on to approve tool calls without asking. Every permission
decision still shows in the transcript.

Sessions need a trusted folder.

**Claude Code.** Candide installs the Claude Code ACP adapter on first use. You must be logged in
to Claude Code: run `claude` once in a terminal and log in.

**opencode.** Install opencode, then run `opencode auth login`.

**Mistral Vibe.** Install it with `uv tool install --python 3.13 mistral-vibe`, then run `vibe --setup`
once. Vibe starts in its own Accept Edits mode: it edits files without asking. The Mode menu under the
prompt changes that.

## GitHub

Candide uses GitHub's own [`gh`](https://cli.github.com) program: install it and run `gh auth login`
once. Candide never sees your password or token.

**Start window.** "Clone from GitHub…" lists the repositories you can work on, last pushed first. Type to
search them, or type `owner/name` or any git address. The clone opens when it is done, and Candide asks whether you trust it, even inside a folder you trust.

**GitHub panel**, in a trusted folder that has a GitHub remote: the open issues or pull requests. Double-click
one to read it with its comments, write a comment, or check a pull request out. The + makes a new issue or a new pull request.

**Reviewing a pull request.** "Review…" on its tab opens the review: the files on the left, the changes of one
file in the middle, what was said on the right. Lines that did not change are folded, a click shows them; the words
that changed in a line stand out. A file that is not text shows what it was beside what it is: its size, and the picture when it is one. A notebook shows the lines of its cells, and says when only results changed. Put the caret on a line, or select several, and write your comment on the right.
"Next file" (Ctrl+Alt+N) marks the file as seen and opens the next one you have not seen; Alt+F5 goes to the next
change, Alt+F8 to the next conversation. "Review > Review Uncommitted Changes" (Ctrl+Alt+G) and "Review Branch" show your own
changes the same way, and follow the files as you or an agent save them. Your comments and what you saw stay on this computer until "Submit…" sends the comments all at once, with a
comment, an approval or a request for changes. Nothing is checked out: your own files do not move. In a
narrow window, "Review > Conversation Below or Beside" puts what was said under the changes.

"Ask an agent" in the review starts an agent that reads the change, orders its files and points at the lines that
deserve your attention. Its remarks show on their lines, and on the right with a box to answer; "Ask the agent" begins
a conversation on any line of the file. "Resolve" closes one. The conversations stay on this computer: only what you
"Add to my review" goes to GitHub.

**CI runs.** The panel's "CI" tab. A run opens with the log of its failed jobs, then its jobs and errors:
click an error to go to its line. Those errors also show in the Problems panel, for files that have not changed
since. "Rerun failed jobs" asks GitHub to run them again.

**Releases.** The fourth list: a release opens with its notes, its files and how often each was downloaded, and
its tag's CI runs.

**A manager and its workers.** Ask an agent to split a job: it can
start other agents (`agents.start`), each in a worktree of its own, wait for them and read what they changed.
Starting one asks you first, and one on another machine always does, even with auto mode on. Each worker shows in the panel like any session, asks you its questions, and
its branch is yours to review and merge; at most four run at once. The "+" popup also starts a
session of yours in another project you opened lately and trust. For work in several projects, see
[Several projects at once](#several-projects-at-once).

**Agents on other machines.** With [Herdr's core](https://github.com/herdrdev/herdr-core) (`hc`) installed, the
Herdr panel lists the terminals it keeps, here and on every machine you added, and says which agent needs you.
"+" starts Claude Code, opencode, Vibe or a shell on one of them, in a folder, with a task; "⋯" adds a machine
over ssh. Double-click opens the terminal in a tab. The agent goes on when you close the tab, Candide or the
laptop; its work comes back through git. These are plain terminals: no Candide tools and no Keep/Drop review.
No agent can use this panel.
A failure, an issue, a pull request or the lines you selected can go to an agent there that already runs. Candide offers only
terminals where an agent it knows runs (its own, and those of your Herdr templates) and says what it does, and gives nothing to one that waits for your answer. Such an
agent does not ask you in Candide before it runs a command.

**What agents know of GitHub.** In a trusted folder on GitHub, agents can read the open issues and pull requests, a
discussion, the CI runs and the log of a failed one. They get it as quoted text, marked as written by others, and
these tools change nothing on GitHub.

**From an issue to a pull request.** "Give to an agent…" on an issue starts an agent in its own worktree with
the issue as its prompt. Anyone can write an issue, so its text is given as a quote and auto-approve starts
off: look at what the agent asks to run. When you like the result, "Pull request…" in the session's ⋯ menu
lists the files, then commits, pushes and opens a pull request that closes the issue.

On a pull request, a right click has the same. The agent is asked to do what the repository's owner, members and collaborators
wrote there; what anyone else wrote is given as information only.

**From a failed CI run to its repair.** "Give to an agent…" in a failed run's tab does the same with the run's
log: the agent looks for the cause in its own worktree. The log is a quote too, since a pull request can print
anything in it.

## Dots and notifications

A dot on a panel's icon or tab says that something there is new: an agent answered or asks, a build or
the tests failed, a file that is not open has new errors, GitHub has a new issue, pull request, failed
CI run or commit. Showing the panel clears it. GitHub is looked at every five minutes, every minute
while a CI run goes on.

While you are in another program, the desktop tells you when an agent asks or is done, when a build,
the tests or a program of more than ten seconds ends, and what is new on GitHub. A click brings Candide forward
and opens the panel; macOS asks once whether Candide may notify you. On Windows an icon beside the clock says it, and stays up to ten
minutes for your click (not tried on a real Windows yet); when Windows does not take it, the window's icon blinks. "File > Settings…" turns each kind off.

## Neovim keys

Your hands know Vim? "Neovim keys" in the settings, or in the palette, lets your own Neovim (0.10 or newer) edit the text of the
editors: every motion, macro, register, `.`, mapping and text plugin is the real one. The status bar shows the mode, the command
line and the messages.

- `:w`, `:q`, `:e file` and `gf` save, close and open in Candide; `:e` of a new name makes the file, `:w other-name` writes a copy
  in the project. Language servers, agents and formatters go on as before: what
  they change reaches Neovim, and the other way round. Ctrl+Space, and typing, open Candide's completions.
- What a search found is lit, `:s` shows what it would do while you type it, and Ctrl+N's words show above the caret.
- Undo, with `u`, Ctrl+Z or the Edit menu, is Neovim's. Several carets (Alt+click) type together until Esc.
- Neovim has the plain keys and Ctrl with a letter, except Ctrl+S, Ctrl+P and Ctrl+Q and the keys you gave to actions
  yourself. The others stay Candide's (Ctrl+Shift+P, F12…). Ctrl+V is Vim's in normal mode and pastes in insert mode.
- Your configuration is loaded in folders you trust. `vim.g.candide` is set before it, to leave out what Candide does already:

```lua
if not vim.g.candide then
  -- language servers, completion, a file tree, a status line
end
```

## Settings and keys

"File > Settings…" (Ctrl+,) sets the theme, the font of code, the shell of the terminals, the language server and the formatter of each language, format on save and the
keys. It says what is not installed, and installs what you pick (ruff, black, clang-format) into Candide's tools environment. Keys start from Candide's
own, VS Code's or JetBrains'; the table lists every action, and you type a new key in its Key cell.
A key given to one action is taken from the other that had it. Commands without a menu can have a key
too: they then show in a "My Keys" menu.

The settings are one file, `settings.toml`, in Candide's settings folder (`~/.config/candide` on
Linux). A project can turn format on save on for itself in `.candide/settings.toml`; it cannot
change your keys, your font or your theme.

```toml
theme = "light"
font = "Fira Code"        # of code, one this machine has; Candide's own without it
keymap = "vscode"
format_on_save = true
wrap = "prose"            # long lines go on in the next row: in "prose" (text and Markdown), "always" or "never"
servers = { python = "ty" }
formatters = { python = "black", cpp = "nothing" }  # by default the first one found, or the language server
close_pairs = false       # a bracket or a quote typed brings the one that closes it
neovim = true             # your own Neovim edits the text

[keys]
"window.go_to_file" = "Ctrl+Shift+J"
"meson.build" = ""           # no key
```

## Tests

A project with pytest files has a Tests panel; so has one of Meson, CMake, Cargo, Go or Node, with the tests of its build. "Run all" runs them with the project's own Python
(its virtualenv, else the one Candide runs on, which needs pytest); results show while they come.
"Find" lists the tests without running them. The arrow on a row runs a file, a class or one test;
a double-click goes to the line that failed; a right-click debugs it. "Run > Run Test at Cursor"
(Ctrl+Alt+T) runs the one you are writing. The failures are in the Problems panel too, and agents
have the same commands (`tests.run`, `tests.run_failed`, `tests.list`, `debug.test`).

Tick "Coverage" to also see which lines the tests ran (the project's Python needs pytest-cov). The
line numbers turn green for the lines run and red, with a stripe, for those no test ran. They show
the last run: run one test and you see what it alone covers. A line you edit loses its colour, and
a file changed since shows none. The Trends tab has the total over time and the files with
the most lines no test ran.

The same box counts the lines of Go, of Rust and of JavaScript. Go needs nothing more. Rust needs cargo-llvm-cov, which "File > Set Up Tools"
offers; it builds in a folder of its own, so the first run is long. For JavaScript, vitest needs `@vitest/coverage-v8` in the project; jest
and `node --test` need nothing. When something is missing the tests run all the same, and the status bar says what.

For C and C++, set the Meson option `b_coverage` to true (Meson panel, Options): "Build > Test" then
colours the lines the same way. It reads the counters with the compiler's own gcov (llvm-cov for
clang), and forgets those of the runs before.

Once the tests are listed, a saved test file is looked at again by itself, in a folder you trust.

## Trends

Candide keeps the result of each build and of each test run in `.candide/facts.duckdb`. The command
`facts.snapshot` keeps the current problems too. "View > Trends" shows a chart; double-click a row
to follow one test or one file over time.

"Compile time per file" is a bar for each file, the slowest first; "Steps of the last build" shows what ninja ran and when, a row
for each job at once: what the others waited for stands alone at the end. A click opens the file.

Warnings are counted on full builds only: a build of the changed files does not repeat the others'.

In a git repository you trust, "Hot spots" lists the files that changed often in the last year and have problems now: where a
clean-up pays most. "TODO, FIXME and HACK notes" lists the notes, a double-click opens the line, and "Notes over time"
counts them. Folders of somebody else's code (`subprojects`, `third_party`, `vendor`, `node_modules`…) and files
git ignores are left out. Agents have the same as `facts.hot_spots` and `facts.notes`.

The peaks of memory and CPU of each program are kept every half hour, and when Candide closes: "Memory peak per program", then a
double-click for one program over the days (also a right-click in the Monitor panel).

"Longest functions" asks the language servers for the length of every function, the largest files first, and shows what it has
meanwhile. A file is read again only once it changed. For agents: `facts.longest_functions`.

"Largest functions in the programs" and "Code size of the programs" read what the active build folder made with `nm`, and
`change` says what each gained or lost since the time before; a double-click follows one over time. Agents: `facts.binary_sizes`.

Your own charts go in `charts.toml`, next to `settings.toml`:

```toml
[[chart]]
name = "Slow files"
kind = "bars"          # or "line"; "timeline", which needs `start = "its column"` too; "rows" for a list without a plot
y = ["seconds"]
sql = "select path, max(seconds) as seconds from compile_times group by path order by seconds desc"
```

The tables are `runs`, `fact_history` and `facts` (the latest); `test_results`, `compile_times` and
`diagnostic_history`, `file_churn`, `hot_spots`, `notes`, `function_sizes` and `usage_history` are easier views on them. From the Python console or an agent:
`run("trends.plot", sql="...")`.

## Running with arguments

"Run > Run Options…" says how the shown file, or a target of the build, runs: its arguments (as in a shell; under the form, each one as
the program gets it), its variables (`LOG=debug`), its folder, and whether it runs, is debugged and profiled in the Terminal panel, for a program that asks for
something to be typed. `{file}` stands for the shown file, `{project}` for the project's folder, and what a program ran with before is in a list.
It is kept for each program in `.candide/run_options.json`, follows a file that is renamed, and Run, Debug and
Profile all use it. Agents read it with `run.options`, and change it with `run.set_options` once you agree.

## Profiles

"Run > Profile File" runs the shown Python file as "Run File" does, in the project's Python, with nothing to install. Its time is the
clock's: a function that waits (a download, a sleep, another thread) counts too. "Stop" ends the program and shows what it did until then;
"Run Again" measures again. The Python processes it starts (`multiprocessing`, `subprocess`) are measured too, together under one name beside its threads.

"Profile Cell", in the Notebook menu, runs the chosen cell in its kernel, with what the others left there, and shows the same for it. "Profile", in the right-click menu of the Tests panel, does it for one pytest test, or a file of them; what pytest itself does is one box. For a
test of Meson, CMake, Cargo or Go it uses `perf`, as below; "Debug", beside it, builds and debugs that test's program with its arguments, folder and environment.

"Run > Profile a Running Program…" looks for ten seconds into one that runs already, and leaves it running: with `perf`, or from inside for a
program in Python 3.14 or later.

"Run > Profile Target…" builds a C, C++, Fortran or Rust program, runs it and measures it with Linux's `perf`, which "File > Set Up Tools" lists. Its time is
the processor's: waiting does not count. A build with debug symbols (`buildtype=debugoptimized`, `RelWithDebInfo`) gives the best names.
Some systems do not let programs be measured; Candide then says the command an administrator can run, and never runs it.

In the Profile tab each box is a function, as wide as the time it took, above those it called; a click on one goes in and names it under the graph;
"Open its code" there goes to it. The table under it has the same functions, with a filter; a double-click opens the code. For C and C++ the language server says where a function
is, so one of the project's C++ files must have been opened. "Ask an agent…" hands over the hottest functions.

"Run > Profile Compile Time" compiles the shown C or C++ file with clang, by the project's own command, and shows where the compiler's time
goes: each header it reads, each template it makes. GCC cannot say it: a GCC project is timed with clang when that is installed.

Recordings in Chrome's trace format (a `.json`) open as profiles too: what PRISM's `prism-trace`, clang's `-ftime-trace` and viztracer
write; "When each step ran" shows them along time, a row for each level. A `.folded` or `.collapsed` file opens as a profile from the Files panel: what `py-spy record --format raw` and the stackcollapse scripts
write. The last ten profiles are kept in `.candide/profiles`. Agents measure with `run.profile_file` and `run.profile_target`, once you agree,
and read `run.hottest`.

## FPGA modules

A project is one when it has a file `fpga.toml`; New Project writes it, and a few lines are enough for a design you already have:

```toml
top = "counter"
sources = ["src/**/*.vhd"]
tests = ["test/*_tb.vhd"]
stop = "1 ms"  # a simulation that does not end by itself is stopped there
```

A test bench is a module of the `tests` files that has no port. "Run > Simulate" (F5) runs the one in the shown file, else the
last one. "Build" (Ctrl+B) compiles them all without running them. A Verilog test bench needs no `$dumpfile`: Candide adds it.

In the Waves tab: a click puts the cursor, and each signal's value at that time is beside its name; dragging moves, the wheel
zooms where the pointer is; Left and Right go to the selected signal's change before and to the next one; M marks the cursor's
place, to read the time from there; R, or a click on a value, changes how it is written (hex, dec, signed, bin); Delete takes a signal
off. The tree on the left has every signal, with a filter; a tick shows it. Your choices stay when you simulate again
and when you open the project again. The right-click menu of a signal has the same, and more: Go to Code, Show as Decimal, Move Up or Down, Remove.
"Show in Waves", in the code's right-click menu, shows the signal under the caret; C in the waves, or a double click in the tree, goes to its code,
for the waves of a file too when the folder has the sources; when several modules have a signal of that name and it is not known which is meant, a list asks.
A `.vcd` file made by another program opens there too, from Files, in any project, and is read again when it changes; so does an `.fst` file where
`fst2vcd` is installed (GTKWave has it, and so have the FPGA tools of Set Up Tools).

To see what a change did, simulate again and choose "Compare > …, the run before": each signal has the one of that run below it, grey, and red
where it differs. The cursor goes to the first difference; D goes to the next one, Shift+D back; the right-click menu adds the signals that differ. Any
two waves compare: another test bench's, or another file's. The button with their name lists all those there are: the simulations,
the run before of each, each simulation of a Python file that has several, and the files you opened.

Agents simulate with `fpga.simulate` and read the waves as text with `fpga.waves`; `against="counter_tb, the run before"` tells them what differs and when.
A `.vcd` or `.fst` file another program wrote opens as waves too, in any project, and agents read it with `fpga.waves(file=...)`. For an FST
file Candide needs GTKWave's `fst2vcd`, which Set Up Tools offers with the FPGA tools.

### Amaranth and LiteX

A Python project whose `pyproject.toml` asks for `amaranth`, `litex` or `migen` is one too, without a `fpga.toml`: its test benches are the
files that run a simulation (`Simulator(…)` or `run_simulation(…)`), and its design is the only module that no other uses. When there are several,
Candide says so and does not choose: a `fpga.toml` does, with `top` and `sources` as above, and `tests = ["test/*_sim.py"]`.

They run in the project's own Python environment ("Run > Python Environment…" makes it), in a folder you trust. A test bench needs not write
its waves: Candide does, up to the first simulation that fails; `stop` counts there only when the file says it. Without a board, "Build" makes
the design and says what is wrong in it.

"View > Block Diagram" draws the top module, read by GHDL and Yosys: the modules in it with their ports, the logic written between them,
the blocks of the chip, and the wires. Double-click a module to go in, "Back" to come out; double-click logic, or choose a box and
"Code", to go to its line. Click a wire to read what it carries; "Waves" shows it in the last simulation. "Show in Block Diagram", in the
code's right-click menu, opens the diagram at the module under the caret. Clocks and resets go everywhere, so they are written on the ports (`clk = fast`) and not drawn, but for a clock to what reads it as data. The diagram
follows the files as you save them. A design may be in both VHDL and Verilog, one using the other: the diagram and the bitstream have both. Agents read the same as text with `fpga.blocks`.

### Boards

Three more lines of `fpga.toml` name the board, so "New Project… > FPGA board" writes them:

```toml
board = "ulx3s"  # or tangnano20k, gatemate_evb
chip = "12F"  # for a board sold with several
pins = "pins/ulx3s.lpf"  # which pin is which port of the top module: a .cst, .lpf or .ccf file, as nextpnr reads it
```

In Python the board can be described there instead: `platform = "board:Platform"` is what makes the description, a class or a function without
arguments, in the project's `board.py` or in a package (`"amaranth_boards.ulx3s:ULX3S_85F_Platform"`). Amaranth knows no chip of GateMate:
there its top module has ports, and `pins` names their file. The template has all of it, for the three boards. LiteX comes from its own releases on
GitHub, since those on PyPI are old; its processor needs a RISC-V GCC too, which Set Up Tools looks for.

"Build" then also makes the bitstream, in `build/board`, and says how much of the chip is used and how fast the clock could be; what Yosys
and nextpnr say goes to Problems. "Build > Load into the Board" builds and writes the chip's memory: the design runs until the power goes
off. "Write to Flash…" asks first, and takes the place of what the board starts with. An agent's request to load or to write the
flash always waits for your yes, also when you let it work without asking. On Linux the board's USB must be allowed once: when it does not answer,
the Build console shows the lines to run.

The Board panel, on the right, is there in a project that has a board: which one, whether it is plugged in (on Linux, which tells it), Build, Load
and Write to Flash, how full the chip was at the last build, and its serial port. "Open" shows what the board writes there; the port of the board is
chosen for you, and its speed is 115200 unless you pick another. What you type below is sent with Enter. The port is given up while the board is
loaded, and opened again when it comes back. Agents read what came with `board.serial`; they cannot open the port. There is no serial monitor on Windows yet.

A board is a file of plain data. For one of your own, copy
[one of Candide's](src/candide/boards) into `boards/` beside your `settings.toml`; `family` is `gowin`, `ecp5` or `gatemate`.

## Microcontrollers

"New Project… > Microcontroller board" asks for the board and the language. Ctrl+B sets the build folder up the first time, builds,
and says how much of the flash and the RAM is used; errors go to Problems. "Build > Load into the Board" builds, then writes the program to
the board's flash, where it takes the place of the one before, and starts it. An agent's request to load always waits for your yes.
"File > Set Up Tools…" says what is missing and how to get it.

Before an STM32 is written, OpenOCD (0.12 or newer) asks the chip which one it is: when it is not the project's, nothing is written and Candide
says which one answers. This matters most for the two H7 boards, whose chips are fed in different ways: the program of one can lock the other.
By its own USB, the Black Pill's chip only says how much flash it has.

"Debug > Debug on the Board" builds, writes the program and stops it before its first instruction: Continue goes to your breakpoints, and the Debug
panel shows the variables, as for any program. Stop lets the board run on by itself. OpenOCD speaks to the chip, and gdb has to be one made with
Python (`arm-none-eabi-gdb-py3` in some toolchains). The Discovery kits and the Nucleos have what it takes on them, and so do the ESP32-S3, C3, C6 and
S31, by their own USB port. The Black Pill needs an ST-LINK, a Pico a Raspberry Pi Debug Probe. An agent asks each time.
While a program is debugged on a board, the conditions of breakpoints, the log points, the watches and what an agent evaluates only read: no
call and no change, a hit count is a plain number. What you type in the debug console is yours. OpenOCD opens no port on your computer.

To see the chip's registers by name, put the SVD file its maker publishes anywhere in the project (`STM32F7x6.svd` for an STM32F746): "Peripherals",
under the variables, then has each peripheral, its registers and their fields. Only the registers of a peripheral you open are read, since reading some changes them.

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
- **Arduino**: any folder with a sketch, `blink/blink.ino`, built and loaded by
  [arduino-cli](https://arduino.github.io/arduino-cli/latest/installation/). `sketch.yaml` keeps the board: "Build > Board…" writes it there, from the
  usual ones and those of the platforms you installed. "File > Set Up Tools…" gives the command that installs the board's compiler. The
  Board panel listens to the serial port at the speed of the sketch's `Serial.begin`. With several boards plugged in, open the port of the one to load there.

`board.toml` makes a Meson or CMake project one for a board:

```toml
board = "nucleo_f446re"  # one of Candide's, or yours
cross = "cross.ini"  # the cross file the first build folder is set up with, if any
program = "blink"  # which one to load, when the project makes several
```

Without it, an ESP-IDF project is recognised by its `CMakeLists.txt` and its `sdkconfig`, one of the Pico SDK by its `CMakeLists.txt` and its
`PICO_BOARD`, and a firmware for several boards by its
`boards/<name>` folders and a Meson option `board`, where the names are Candide's.

A board is a file of plain data. For one of your own, copy
[one of Candide's](src/candide/boards/mcu) into `boards/mcu/` beside your `settings.toml`. For a Black Pill with an ST-LINK on its four pins, copy
`blackpill_f411.toml` there and write in it `usb = "0483:3748"`, `loader = "openocd"` and `scripts = ["interface/stlink.cfg", "target/stm32f4x.cfg"]`. `debug` names
OpenOCD's files to debug a board with, when they are not those that load it.

## New Project

"File > New Project…" and the "New Project…" button on the Start panel make a project from a template.
Candide uses Copier for this.

The list holds a C++ or C project built with Meson, a Python package, a Rust crate, a Fortran project built with Meson, TypeScript for Node, an FPGA module, a blinking LED for an FPGA or a microcontroller board, and two PRISM templates: a C++ app and a Python app.
It also lists the online templates you used before. Another template goes in the field below:
a git URL, `gh:owner/repo`, `gl:owner/repo` or a local folder.

Candide then shows the template's questions as a form, with the destination folder first.
The destination must not exist or be empty. The new project opens in a new window.
Until you trust a template, its form shows plain values; Copier fills in the rest.

A template can run commands on your computer. Candide asks before it runs one.
Only a shipped template, or one you trusted, makes the new folder a trusted folder.

The command `project.new(template, destination, answers)` does the same without the window.

"File > Update from Template" merges the template's newest release into a project made from one (`project.update` for agents). Your changes
stay; the Git panel shows what came, and nothing is committed.
It never trusts anything.

## Install

**Download the app.** Each release has a Linux AppImage, a macOS disk image and a Windows installer
on the [releases page](https://github.com/PRISM-GUI/candide/releases). Each carries their own Python and
everything Candide needs; nothing else is installed.

- Linux (x86_64): `chmod +x Candide-x86_64.AppImage`, then run it, with a folder to open if you
  like: `./Candide-x86_64.AppImage ~/my/project`.
- macOS (Apple Silicon, macOS 26 and later): open the disk image and drag Candide to Applications.
  The app is not signed yet, so the first time, right-click it and choose Open.
- Windows (x64): run `Candide-x86_64-setup.exe`. It installs for you alone, with no admin
  prompt, and adds Candide to the Start menu. The installer is not signed yet, so Windows
  SmartScreen warns the first time: choose More info, then Run anyway.

**Or install the Python package**, on Linux, macOS or Windows:

```sh
uv tool install candide      # or: pip install candide
candide ~/my/project
```

`candide` alone opens a start window to choose the folder, with the recent ones listed;
`candide .` opens the current folder.

PRISM comes as a dependency (`prism-gui` on PyPI).

### A project in the background

`candide --background FOLDER` works on a folder with no window: its agents run, and other programs of yours can
talk to it. The folder must be one you already trust in Candide.

- `candide FOLDER` then shows its window, with the conversation going on.
- Closing that window asks whether to close the window only, or to stop the project too.
- The start window lists the projects at work: working, asks you, or idle. A click opens one, the button on its row stops it.

A folder is open in one Candide at a time: a second one says so.

### Several projects at once

`candide --manager`, or **Several projects…** in the start window, is one window for the agents of several projects.

- **+** adds a project and says which agent works there. It must be a folder you already trust.
- Write what you want: it goes to the **manager**, an agent of its own that gives the work to the projects' agents,
  waits for them and tells you. The first message asks which agent it is. You see all it writes to them; it reaches only
  the projects of the list, cannot answer their questions, and stops after 20 rounds without a word from you.
- Its model and its effort are chosen under the prompt, before its first message too once that agent has run in any window of Candide. A right click on it, **Its agent, its conversation…**, takes another
  agent, or goes on with one of its past conversations.
- Write `@project` first to speak to that project's agent yourself. It starts in the background with its first message.
- *All projects* shows what you said and what each agent answered in the end. A click on a project shows its whole
  conversation, and what you write then goes to it without the `@`.
- A message its agent does not have yet says so: *being sent*, *waiting* for the turn to end (**Take back**), or *not
  sent* and why (**Send again**, **Edit**, **Drop**).
- What an agent asks shows above the prompt, whichever project it is in. Only you answer.
- Right-click a project: open it in Candide, see its changes, stop its turn, auto-approve, stop it.
- Closing the window asks whether the projects go on. Opened again, it finds them and the chat.

## Work on Candide

Against a local PRISM build: `pip install -e . --no-deps`, then run with
`PYTHONPATH=/path/to/PRISM/builddir/python`. Tests: `python -m pytest`.

The app bundles are built by `packaging/appimage/build.sh`, `packaging/macos/make_dmg.sh` and
`packaging/windows/make_installer.sh` (the `bundles` workflow runs them on every version tag).

## License

MIT
