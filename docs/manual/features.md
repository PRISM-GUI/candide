# What Candide does

A tour, one subject after the other. The other pages of [the manual](README.md) say more on some of them.

## Editing

Files open in tabs you can move and split; each opens again where its caret was. Syntax is coloured for 280 languages (KDE's
definitions) and code folds with the triangles beside the lines. Drop files on the window to open them, or a picture to show it to the
agent. A Markdown page is shown beside its source as on GitHub, with its pictures and badges; one that cannot be shown is in Problems.
The settings above a page (`title: ...` between two `---`) are a block of code there, and the links of Obsidian and Quartz lead to the page or
picture they name: `[[Page]]`, `[[folder/Page#Heading|words]]`, `![[picture.png]]`.
So is a reStructuredText one (`.rst`), with Sphinx's directives and roles: links between the pages, tables, cards, notes, formulas, files that
are included. What Sphinx works out from the code (`autoclass`) or an extension draws is named by its line, and the project's `conf.py` is never run.
Issues, pull requests and releases show the pictures GitHub hosts.

| To do this | Keys |
| --- | --- |
| Find any command, by its words | Ctrl+Shift+P |
| Go to a file, or to a place: `app.py:42`, or a line pasted from a compiler or a traceback | Ctrl+P |
| Go to a line | Ctrl+G |
| Next error, previous error | F4, Shift+F4 |
| From a file to its tests, and back: `names.py` and `test_names.py`, `http.go` and `http_test.go`; without such a name, the tests that import it | Ctrl+Alt+Shift+T |
| New file (`folder/name.py` makes the folder) | Ctrl+N |
| Open another project (or File > Open Recent) | Ctrl+O |
| Save all | Ctrl+Alt+S |
| Open the closed tab again | Ctrl+Shift+T |
| Put a tab beside the others, and back | Ctrl+Alt+\ |
| Show or hide the last panel | Ctrl+J |
| Select more, select less | Shift+Alt+Right, Shift+Alt+Left |
| Fold, unfold | Ctrl+-, Ctrl+= |
| Format the selected lines (ruff, black, clang-format or the language server) | Ctrl+K Ctrl+F |
| Organize the imports (the settings can do it at each save) | Shift+Alt+O |
| Mark a line with a bookmark, go to the next one (Go > Bookmark > Bookmarks… lists them) | Ctrl+Alt+B, Ctrl+Alt+J |

## Writing pages

In a Markdown file, Enter goes on with a list, a task list or a quote, and leaves it when the item is empty; Tab puts an empty item under the
one above. After `](` the list offers the files of the project (its pictures after `![`), and after `#` the headings of the page. An
address pasted on selected words makes them a link; `*`, `_`, `` ` `` and `~` typed on them go around. A picture you paste is
saved beside the page, where its other pictures are or in `images/`, and shown at the caret: type what it shows. It works in LaTeX and
reStructuredText files too, and in a text cell of a notebook, which keeps the picture itself. "Format Document" aligns the columns of the tables.

## Two files compared

Right-click a file in the Files panel, "Compare with…", or File > Compare With… for the one shown: the
difference opens in a tab, what is not saved yet included. File > Compare With Clipboard, also on a right click in the text, does it
with what you copied: against the selected lines, or the whole file when none is.

## Pictures and data files

A picture opens as one, with its size. A CSV, TSV, JSON lines or Parquet file opens as a table: type
`speed > 400 order by time` to see only those rows (it is SQL's WHERE), and choose the columns to plot. Millions of rows are read
in the background. "Open as text" is there too. A SQLite or DuckDB database and an Excel file open the same way, with a choice of the table or of the
sheet; nothing is written to them. A CDF, HDF5, NetCDF or FITS file shows its variables, with what they are and their
units; the one you select is drawn against its time, as curves or as a spectrogram, and Ctrl+click draws several: together when
they have the same unit, else one below the other over the same time. A variable with more axes (a particle distribution) has a
choice of the two that are drawn, and of where the others are cut. "About the file" unfolds what the file says of itself. This
needs `pycdfpp` (CDF), `h5py` (HDF5, NetCDF 4) or `numpy` (NetCDF 3, FITS; `astropy` for its compressed images) in the project's Python: the page offers to install it.

## PDF files

A PDF opens in a tab. The wheel goes through the pages, Ctrl+wheel zooms, "Chapters…" goes to one, and the field at the top finds words.
Drag over the text to select it, Ctrl+C copies it, as the right-click menu does, for a whole page too. Links are followed, those of the web in the browser. A PDF written again is read again, at the same place. An agent can read its text.
One with a password asks for it; it is kept while the tab is open, and nowhere else.

A [LaTeX paper](languages.md#latex) has its PDF beside its text.

## A project just opened?

The Start page says what Candide found (build system, Python, tests, GitHub) and what is left
to do, a build folder say; a click on a line does it. It shows while no file is open, and beside them with
the first button of the status bar or View > Start Page.

## Something failed?

A program that fails has "Debug It" in the Run panel: it runs again and stops where it fails, with the variables there.

The panel that shows a failed build, test run or program has "Ask an agent…": you read and
change what it is told, then a new agent takes it, or one that already runs: a conversation of the Agents panel, or an
agent in a Herdr terminal. Lines you select in the editor go the same way, by a right click.

## Missing a tool?

Candide says what a project needs and is not installed. "Set Up Tools…" lists everything in use and
puts the right command for your system in a terminal; you run it, and the list looks again. It also says whether each agent
is logged in, when that can be known, and offers again what you once refused for the project.

When a build or its set-up fails, the Build panel says why above the output, in the tool's own words. When a library, a program or a compiler is missing, the line has
the command that installs it on your system, and *In a terminal* types it for you.

A folder that nothing builds may hold projects that are built each from its own folder, with PlatformIO or a Makefile: one line offers to open the one you choose, in a
window of its own.

## Python environments

A project without one gets an offer: Candide makes `.venv` with uv (or pip) and
installs what the project asks for; it shows the commands first. When the dependencies change later, after a pull say, it offers to install them. The status bar says which Python is used.
A folder of notebooks or scripts says nothing of what it needs: its environment begins empty, made when you first run something that needs one.
When no file says what the code needs, Candide then offers to install what it imports, of the packages everybody knows.
A repository of several packages (a uv workspace) gets all of them, as they are in the folder.
A project that still keeps what it needs in `[tool.poetry]` (Poetry 1) is read as any other: its dependencies, extras and groups are installed,
the Python it asks for is proposed, and the indexes it names are used; its file stays Poetry's, written by `poetry add`.
An old project may import a module that Python itself no longer has (`imp`, `distutils`, `cgi`…): one line says since which version, and offers to make the environment
with the last Python that has it. The same when it asks for a package too old for your Python (`matplotlib==3.2.2` cannot be built with Python 3.14): PyPI is asked
for which Python that version was last made. uv downloads that Python when it is not there. And when a package has to be compiled and the library it wraps is not on
your computer (`psycopg2` needs PostgreSQL's), the line names the library, and *In a terminal* types the command that installs it.

Some modules are not on PyPI at all: they come with a package of the system, as `rpm`, `gi`, `dnf`, `selinux`, `libvirt` or `systemd` on Fedora, Debian and
Arch. When the tests of a project lack one that such a package already brought, one line makes its environment again with the system's own `/usr/bin/python3`,
which sees them; when that package is not installed, or the environment sees the system already, the line names it, with the command that installs it.

The Python project may be a folder below the one you opened, as the bindings of a C++ or Rust library are (`python/`, `crates/demo-py`): its `.venv` is made there.
When there are several, the form lists them: name those to install, that of the file you work on is proposed.

The Python proposed is the one the project asks for: in `requires-python`, `.python-version`, `runtime.txt` or conda's `environment.yml`. When it is not on your
computer and the uv of your system may not fetch one by itself, as Fedora's, one line offers to. A package pinned at a version that is not made for your Python is
compiled, for half an hour sometimes: one line says so while it is, and offers the newest Python that has it ready.

A package written in C++ with pybind11, nanobind or scikit-build-core is a CMake project too: once its Python environment is made, CMake finds there what it needs.

When tests, a program, a notebook's cell or the Console fail because packages are missing, Candide offers to install those the project names in an extra, a group, a requirements file, a `setup.py` (read, never run) or the `pip install`
lines of its CI, and those everybody knows (NumPy, Matplotlib, pandas…). It never guesses another package from the name of a module, and offers nothing in a project that uses another index than PyPI.

## Search

Ctrl+Shift+F searches the project's files as you type: whole words, case, regular
expressions, in the folders or file patterns you name. Ctrl+Shift+H replaces too, in one go; lines you leave
out stay as they are. Files git ignores are skipped unless you give a path to them (`./build`).

## Languages

Python through basedpyright (or ty, pyright, pylsp: "Choose Language Server…"),
C and C++ through clangd with the active build folder's `compile_commands.json`, Rust, Fortran and more: see
[Languages](languages.md). Hover, go to
definition and declaration, implementation (the methods that override this one, the classes made from this one: Ctrl+Alt+F12), type definition, references, symbols, rename, problems as you type, and the quick fixes and refactorings each server knows (Ctrl+.). One that creates, renames or deletes files is shown first, and Edit > Undo File Changes takes it back.
Types, functions and macros have the colour the server gives them. "View > In the Editor > Types and Argument Names" shows, within the lines, what the
code leaves out. The completions open as you type a name, after a dot (`->` and `::` in C++), and with Ctrl+Space. Beside the list is what the name picked is: its signature and its documentation, which
the wheel scrolls. A function picked from the completions brings its arguments: Tab goes from one to the next. A name that is not
imported yet is among them too, with where it comes from beside it: taking it adds the import, or the `#include`, at the top of the file. One Ctrl+Z
takes both back (in TypeScript and Rust, two). In a notebook the import goes to the cell that has the others.

"Go > Show Definition Here" (Alt+F12) opens the definition of the name at the caret in a window over the file, to read it without leaving where you
are; "Go There" goes to it. "Go > Last Edit" (Ctrl+K Ctrl+Q) goes back to where you typed last, and again to the place before.

While you scroll in a long function, its first line stays at the top of the editor, below those of its namespaces and of its class.
A click on one goes there. A brace alone on its line shows as the line that names what it opens.
"View > In the Editor > Function Headers at the Top" turns this off. With Neovim's keys it is always off.

Thin lines show the steps of the indentation in code; "View > In the Editor > Indentation Lines" turns them off. "View > In the Editor > Spaces and Tabs" shows each space as
a dot and each tab as an arrow, and underlines in red the no-break spaces that come with code pasted from a web page. "Go > Go to Matching Bracket"
(Ctrl+Shift+\) goes from a bracket to the other of the pair, or to the one open around the caret; "Edit > Selection > Select to Matching Bracket" selects
all that is between.

## Extract a variable or a function

Select an expression, then "Edit > Refactor > Extract Variable" (Ctrl+Alt+V): it gets a name, on a line of its own above. Select statements, then "Edit >
Refactor > Extract Function" (Ctrl+Alt+M): they become a function above the one they were in, or a method of the same class when they use `self`. It takes what
they read, and gives back what is read after them. The new name is selected in both places: type a better one. When it cannot be done without
changing what the program does, the status bar says why.

"Edit > Refactor > Inline Variable" (Ctrl+Alt+I) is the way back: with the caret on a variable, its value is written wherever it is read, and its line goes. The status
bar says so when that value is now computed later, or more than once. The three are in Quick Fix too.

Candide does this itself for Python. For the other languages it asks the language server: clangd, rust-analyzer, gopls and TypeScript's know how.

## Misspelt words

"View > In the Editor > Misspelt Words" underlines the mistakes one makes when typing, in the code as in the text. "Quick Fix" (Ctrl+.) on such a word
corrects it, or keeps it as right in this project. "Go > Misspelt Words of the Project" lists those of all its files in the Search panel. They
are found by [typos](https://github.com/crate-ci/typos), which Candide offers to install for itself the first time: it knows the usual mistakes
of English rather than every word there is, so names and other languages are left alone. A `typos.toml` in the project is followed.

## Snippets

"Edit > Document the Function" (Ctrl+K Ctrl+D, and in the list of Ctrl+.) writes the documentation of the function or the class at the caret, to fill in: Tab
goes from one place to the next. In Python it has the parameters with their types, what is returned, yielded and raised, in the way of the
file or of its folder: numpy's, Google's or Sphinx's (numpy's when nothing says). In C, C++, JavaScript and TypeScript it is a comment above, with
`@param` or `\param`, `/** */` or `///` as the file does; in Rust and Go, a comment to write in.

What you write often comes back under a short name. Select it, then "Edit > Insert Snippet…" and "New Snippet from the Selection…": give it a
name, and the language it is for. From then on the name is in the completions while you type it, and in that list. `${1:name}` is a place
to fill in: Tab goes from one to the next, and the same number is filled in everywhere at once. `$0` is where the caret ends. The lines take the
indentation of the place where it goes. A right click in the list changes or removes one. They are yours, for every project, and work in the
cells of a notebook too.

## Renaming files

Rename or move a file from the Files panel: its tab (with what can be undone), its breakpoints, its open diff and what names it follow: Python's
imports, the code below them and modules named in strings, CI files and Markdown pages, `#include` lines, JavaScript's and TypeScript's imports (by an alias of `tsconfig.json` or `package.json` too),
the sources in Meson's and CMake's files, also those put together from a variable. What only you can tell is
said. A Rust file or folder takes its
`mod` and `use` lines along, by rust-analyzer. A Python, C, C++, JavaScript or TypeScript file renamed in a terminal or by an agent is noticed, and one line offers the same.

## Exploring code

The Outline panel lists what the shown file is made of, its classes and functions, a page's headings or a paper's sections, and follows the caret.
The symbol graph shows who calls what, around the symbol under the caret.
The module map shows which folders and files use which, at the scale of the whole project, what all the others use last. A click on
a link, or on a number of the matrix, lists where: the lines of the first that import the second, or name something of it. Red links
close a circle, faint ones repeat what others say, and a click on a box shows its own links;
click a folder to go inside it. When all the code is in one folder, `src` say, the map opens there. As a matrix, it stays readable when thirty folders all know each other.

## Assembly

Right-click in a C or C++ file > Show Assembly: what the compiler makes of the function, or of the selected lines, beside
the code and kept up to date while you type. A line chosen on one side lights up the other. Choose the optimisation level, another compiler
or more flags there; Compare puts a second result beside the first and marks what differs. Nothing is written in the build folder.

Right-click in a struct or a class > Show Structure Layout: the end of each line says where the field starts, its size, and the bytes lost after
it. The first line has the whole size, and the size it would have with the most aligned fields first. "Cache line 2" marks the field that starts
the second 64 bytes. It follows your edits, for the machine the project is built for, a microcontroller too. The same item takes it away.

With `llvm-mca` installed (it comes with LLVM), the inner loops say how long they take: "~16 cycles a turn: waits for the turn before
(else 3)" means that each turn needs a result of the previous one, as a sum of floats does, and that its instructions alone would take 3.
"The processor is full" means that it cannot start more of them at once. The cycles after an instruction are those until its result is ready.
It is an estimate, for the processor compiled for (yours, if the flags name none), when the memory never makes it wait.

The first choice of the Assembly tab shows something else of the same lines:

- **Macros replaced**: the code as the compiler reads it, once the macros and the `#if`s are gone.
- **Optimizer**: below each line, what GCC or clang did (✓: a loop vectorized or unrolled, a call inlined) and which loops it could
  not vectorize, and why (✗). When the project does not optimize, it is shown as if it did, with `-O2`.

"Edit > Lines" also sorts the selected lines, joins them, and makes the selection (or the word at the caret) upper or lower case.
The status bar says how much is selected.

## Building and running

Meson, CMake, Make, Cargo, Go and Node projects build and test from the Build menu ([Arduino sketches and FPGA designs](boards.md) too),
with errors listed in Problems. The first build asks how to set the build folder up, then goes on by itself: the form lists the
options of the project with their defaults, its cross and native files or its toolchain files, and CMake's presets. When a
`meson.build` or a `CMakeLists.txt` changes later, one line offers to configure again: a build does it too, but until then C and
C++ files may show old errors. What Meson or CMake finds wrong in these files is in Problems, at its line. One line also says when the C or C++ file you look at is not compiled by the build folder in use: Candide
then reads it as it does a neighbour, and some of its errors may not be real.

A project may have nothing to build at its top, and folders below that are each a project of Meson or CMake: `firmware/` and `simulator/`, or the
lessons of a course. The form then asks which one to set up, and begins with that of the file you look at. All their build folders are in one list; the
board, the targets and the tests are those of the one in use, and one line offers the other when you open a file of it.

The Meson or CMake panel, on the right, begins with the build folder in use, another one a click away, and how it is set up. Below:

- **Targets**: programs first, then libraries, then the rest, and last the libraries kept in the project; each opens on its source files.
  The buttons of a row build, run and debug it. A right click also goes to the line of the build file that makes it, and lists what it
  uses (the libraries it is linked with, what is generated for it) and what uses it.
- **Options**: the project's own first. Change as many as you like, then Apply: the build is configured once. What differs from the
  project's default has a colour, and says that default under the pointer.
- **Libraries** (Dependencies for CMake): what the build found on the computer, with versions, and what the project downloads.
- **Wraps** for Meson: the libraries it downloads in `subprojects/`, which are out of date, and their update. When a build fails in one
  of them, the Build panel says so, and "Update It and Build" takes the newest one, configures and builds again.

Its "…" menu, and the Build menu, also clean, install (into a folder aside, to look at what it installs, or for good; all of it, or one
component of CMake, one tag of Meson), make a package (`meson dist`, `cpack`) and delete a build folder. Build > Build Folders > "Compare Build
Folders…" shows the options that two folders do not have alike. "Terminal With Its Environment", beside it, opens a shell that finds
what a Meson project built, with its libraries and Python modules (`meson devenv`). Build > "Preset…" sets up, builds, tests or packages
with one of CMake's presets, or runs all the steps of a workflow.

**A project with only a Makefile**, or a `configure`, needs nothing more. In a folder you trust, Candide asks make what it would do, without
building. From that it knows the programs, their source files, and how each file is compiled, so that errors, completion and "Go to
Definition" are right in C and C++. The Make panel lists the programs, then the other commands of the Makefile (`clean`, `install`). `configure` runs
before the first build. When the Makefile changes, one line offers to ask make again, and a build does it too: a Makefile can run commands as it
is read, so Candide does not do it by itself. A Makefile in a project of another build system, or in a Python one, is left alone.

The status bar says how far a build is, "Build… 37 of 120". On a small machine, Settings > "Files compiled at once" limits how much of it a build takes: a number, or "As the free memory allows", which counts 2 GB for each file when a build starts. It is `build_jobs` in the settings' file. When a build runs out of memory, one click builds again with fewer, and keeps that number for this project alone. The row below, "The same, in this project", shows it: give a heavy project fewer files than the others there. A build of more than 20 seconds ends with the two files that took the longest; Trends has them all.

The option `b_coverage` of a Meson folder, `--coverage` of a CMake one, shows in the editors which lines the tests ran; for Rust, Go and
JavaScript, "Coverage" in the Tests panel does.
Run a file or a target from the Run menu. The menus only show what fits the project, and what the View menu shows or hides is ticked when it is shown.
Building, running, testing and debugging save the files you edited first. The status bar says how many are not saved; a click saves them.

When a program you run prints an address of this computer, and something answers there, one line above the files offers to open it in the browser:
"Your program answers at localhost:5173". The line goes away when the program ends. It shows the host and the port only, for the rest may hold a token.

Edits you did not save are kept every two seconds, outside the project, in a folder only you can read. After a crash or a power cut they are back in
their tabs, still unsaved, and one line says so. Where the file changed meanwhile, that line asks before it brings your edits back.
If Candide ended while it opened the files of last time, it asks before it opens them again.
"Quit anyway" drops them.

## Debugging

Breakpoints, stepping, variables and an expression console, through debugpy for
Python, gdb or lldb-dap for C, C++, Rust and Fortran (on a Mac, the one of Xcode or its command line tools), and js-debug for JavaScript and TypeScript.
What you type in the console is a value of the program first, and a command of gdb or lldb (`info locals`) when it is none; a backquote before it makes it a command.
"Debug a Running Program…" (or a right click on its row in the Monitor) joins one that hangs, say: it shows where it is, and goes on when you leave it.

A C or C++ program that hangs: press Pause. Each thread says beside its name what it waits for ("waits for journal, which app #3 has"), and threads that wait for each
other for ever are named in the status bar ("Deadlock: …"). Linux keeps which thread has a lock; elsewhere only the wait is said.

While a program is debugged, a bar over the code continues or pauses it, steps over, into and out of a function, restarts and
stops it. Its buttons name their keys. Drag it by its dots; a double click there puts it back in the middle at the top.

To stop where an exception begins, tick it under "Break on exceptions" in the Debug panel. The status bar then says which one it is, with its message
("std::runtime_error: a mistake"), and the editor goes to the line of your project that led to it.

While the program is paused, **Show Value as Table** opens a list, an array, a data frame or a C++ vector in a tab: its rows, and a
plot of them. An array of many columns is drawn as an image. It is in the Debug menu and on a right click: on a name in the code (or a
selected expression), on a variable, on a watch. The tab is read again at each stop, so beside the code it shows what each step does.
A value that is no table says why. Python, C, C++, Rust and Fortran give up to two million rows; Go and JavaScript the first two thousand.

**Change Value…**, on a right click on a variable or on a watch while the program is paused, asks for another value, written as the
language of the program writes it (`5`, `"text"`, `{1, 2}`); Enter sets it. The panel, the code and the tables read the values again at
once, and a change that the debugger refuses says why in the status bar.

For C, C++, Rust and Fortran, three more, in the same menus:

- **Stop When It Changes**: the program stops each time that value changes, and says from what to what ("total: 2 → 5"). A dot marks it among the
  watches. The processor watches a few values at once, of 8 bytes each; they are forgotten when the program ends.
- **Show Memory**: the bytes of a value, or of what a pointer leads to, in a tab, in hexadecimal and as text. What changed since the last stop
  is marked. An address (`0x20000000`) typed as a watch works too.
- **Open a Crash…** (Debug menu, in a C or C++ project): the project's programs that crashed, from their core files and from what
  Linux keeps of crashes (`coredumpctl`). It shows the line, the calls and the variables, as they were. Nothing runs.

**Step by instruction**: Debug > By Instruction goes on one machine instruction at a time, over it or into the call it makes.
"Show the Instructions Here" opens a tab with the instructions round where the program stopped: an arrow where the program is, and
the line of the code that each comes from. The tab is read again at each step.

**Manual Page** (Go menu, or a right click in a C or C++ file) opens what `man` says of the function at the caret, in a tab.

## Profiles

"Run > Profile > Profile File" runs the shown Python file, "Profile Target…" a compiled program (Linux, with `perf`), and shows where
the time went: a flame graph, and the functions with their own and total time. An agent can be asked how to make
it faster, and the files show the share of each line beside its number. A `.folded` file, as py-spy writes, opens the same way.

"What Fills a Program…" shows its bytes in the same way: what is in the flash and the RAM of a microcontroller, by file and function. "Stack of a
Program…" shows how deep its stack goes, and through which calls.

More: [Profiles](tests-and-runs.md#profiles).

## The window of a PRISM program

"Run > Show Its Window…" keeps the window of a program made with PRISM, in C++ or in Python, beside its code: a picture of it, drawn again after each save.

More: [The window of a PRISM program](tests-and-runs.md#the-window-of-a-prism-program).

## History

The Git panel's second tab: the project's commits as a graph of its branches, at once on 100,000 commits, with a search over all of them.
The chosen commit shows its message and files; right-click to see its diff, check it out, start a branch there or ask an
agent about it. Right-click a file for its own history, through its renames. A click on the bar over time above the list goes to
that day, week or month; so does a date typed in the search (`2025-11`, `2025-11-03`), then Enter.
"Change this commit…", in the same menu, gives an older commit another message, joins it with the one before it, moves it by one or takes it out of the
branch; it says so first when the server has it already. To join several, "Mark" one, then right-click the other end.
For one file or for the lines you selected ("History of these lines"), it also says how many commits changed them and who made
them (`git.churn` for agents).

## What a file was before

Candide keeps a version at each save, and each time an agent, a tool or git changes a file, with who
wrote it when it is known. "History of this file" shows them among its commits: open the change since one, or take it back in the
editor. File, Deleted Files… brings deleted ones back. Kept on this computer only, outside the project, for 30 days (50 versions a file,
50 MB a project); nothing for files git ignores, binary ones or those over 1 MB.

## Monitor

What each program started here uses, with its children: builds, tests, runs, agents, language servers. Curves of
the last hour, peaks, disk use, and Stop; the peaks of the days before are in the Trends tab. A notification when one takes half of the machine's memory or keeps a core busy for 30
minutes (`memory_alert_percent` and `cpu_alert_minutes` in the settings file). Agents can read all of it.
Memory that several processes share is split between them on Linux; elsewhere it counts in each.

## Git and GitHub

The Git panel stages, commits, pulls, pushes, switches and makes branches, with diffs in tabs and
change bars in the editor. With nothing staged, its button commits every change. The GitHub panel lists, checks out and opens pull requests, through `gh`.
A right click > "Copy GitHub Link" copies the address of the selected lines, at the last commit GitHub has: it goes on showing the same lines when the file changes.

A commit that the project's own hooks refuse is not lost in the status bar: all they said is in the Run panel, and what they found is in
the Problems, on their lines; your message stays in its box, and
nothing is staged that was not before. A project that has a `.pre-commit-config.yaml` but no hook in this copy is
offered to have each commit checked, and [pre-commit](https://pre-commit.com) is written into its `.git/hooks/pre-commit`. Git > Check
the Changes as a Commit runs the same checks without committing: on the files changed since the last commit, or on every file of the
project.

The workflows in `.github/workflows` are read as one types them: [actionlint](https://github.com/rhysd/actionlint) underlines what is
wrong in them, and lists it in the Problems panel, before the workflow is pushed. Candide offers to install it for itself the first time
such a file is opened. A key that does not exist, an input an action does not have, a `needs:` of no job, a runner's name it does not
know are what it says. In a trusted folder it also follows the project's `.github/actionlint.yaml`, and reads its own actions and the scripts of the steps.

- *Part of a file.* In a file's diff, "Stage" and "Discard" stand above each change; a right click, or Ctrl+Alt+A and Ctrl+Alt+Z,
  does it for the selected lines. A notebook goes cell by cell.
- *The last commit.* The "…" menu of the Changes tab amends it (its message comes back in the box) or undoes it. When the server has it
  already, Candide asks first, and the next push asks before it replaces it there.
- *Its message.* "Ask an agent for the message…", in the same menu: the agent reads what is staged and how the last commits are written, and its
  message comes in the box. You read it and commit; what you typed there meanwhile stays.
- *Conflicts.* They are the first rows of the Changes tab. In the editor, each has "Take yours", "Take theirs", "Take both" and "Ask an
  agent…" above it, with the branches' names, the right way round in a rebase too; Alt+F5 goes to the next one. A line above
  the changes says what is under way (a merge, a rebase and how far it is), with Continue, Skip and Abort. A notebook has "Merge cell by
  cell": what each side changed, moved or ran again comes together, and only a cell that both changed asks which text to keep, or an agent to solve that one.
  A notebook is merged cell by cell; when both sides changed its kernel or a cell's tags, it says whose were kept, and "Take the Other Side" swaps them.
- *Taking it back.* After a branch is deleted, merged or reset, or commits are joined, moved or amended, "Take back" is the first item of
  the pane's "…" menu.
- *Branches.* A click on the branch's name lists them; a right click on one merges it into yours, rebases yours onto it, renames it or
  deletes it. Commits that are nowhere else are counted before they go, and the server's branch has a question of its own. When you and
  the server both have new commits, a pull asks: merge or rebase, this time or always in this project.
- *Submodules.* A project may keep others inside of it, which a clone leaves empty. One line above the files offers to fetch them, and
  after a pull or a change of branch, to move them to the commit the project now asks for. A submodule where you work is left alone.
- *Set aside.* "Set changes aside…" in the same menu puts them away with a name (git's stash); they stay in the list, to look at, take
  back or drop. When they are in the way of a checkout, one line offers to carry them along.
- *Who wrote this line.* The status bar says it for the caret's line; a click opens the commit in the History tab. "View > In the Editor >
  Who Wrote Each Line" says it for all of them, left of the line numbers.
- *From an older commit.* A right click in the History tab copies it to your branch, undoes it with a new commit, tags it, or resets the
  branch to it. One on a commit with a tag pushes the tag or deletes it; "Push all tags…" is in the "…" menu.
- What throws away lines (Discard, Drop, Abort, a hard reset) puts the files in the local history first, and says which ones it cannot keep.

More: [GitHub](github.md).

## FPGA modules

"New Project… > FPGA module" makes a small module and its test bench, in VHDL, Verilog, Amaranth or Migen. F5 simulates it
(with GHDL or Icarus Verilog, which Set Up Tools can download, or in Python) and opens its waves: values where they start, zoom, a cursor with each
signal's value, the time between two places. A test bench is also a test: one that fails opens its waves at the time it failed.
The design is also a diagram: its modules as boxes, the wires between them with their names and widths.
"FPGA board" makes a blinking LED for a Tang Nano 20K, a ULX3S, an Olimex GateMateA1-EVB, an iCEBreaker, an iCEstick or an iCE40-HX8K board: Ctrl+B makes the bitstream with Yosys and
nextpnr, "Build > Load into the Board" runs it, and the Board panel shows how full the chip is and what the board writes on its serial port. With LiteX, it can be a small processor with a serial port.

More: [FPGA modules](boards.md#fpga-modules).

## Microcontrollers

"New Project… > Microcontroller board" makes a blinking LED, in C++ or C, for an STM32 (two Discovery kits, four
Nucleos, the Black Pill), a Raspberry Pi Pico or Pico 2, an Arduino (Uno, Nano, Mega, Uno R4), or an ESP32 (DevKits of the ESP32, S3, C3 and C6, the ESP32-S31-Korvo-1). Ctrl+B builds it and says how full
the chip is, "Build > Load into the Board" writes it to the board, the Board panel shows what it writes on its serial port, and
"Debug > Debug on the Board" stops it at your breakpoints. A firmware of your own is recognised too.

More: [Microcontrollers](boards.md#microcontrollers).

## Tests

The Tests panel lists the project's tests (Meson, CMake, Make, Cargo, Go, vitest, jest, mocha, node or pytest, and test benches) with their last results:
run all, one, or the failed ones, go to the failing line, debug a test.

More: [Tests](tests-and-runs.md#tests).

## Diagrams

A Mermaid block is drawn in its page: in Markdown files, notebooks, the chats with agents, and GitHub's issues, pull requests, reviews and
releases. A click opens it in a tab, with zoom. One that cannot be read, or with more than 300 boxes and arrows, stays as text. A `.mmd` file opens as a
drawing too. Those that are read: flowcharts, class,
sequence, state, entity, requirement and block diagrams, architectures, C4 models, mindmaps, timelines, git graphs, gantts, journeys, quadrants, boards
(`kanban`), packets, flows (`sankey`), radars, treemaps, and charts (`xychart`, and `pie` drawn as bars). A box linked to code opens it with a double click, and
one whose link leads nowhere turns red. Agents draw them too. A right click saves the whole of a
diagram, or of the symbol graph and the module map, as SVG or PNG.

## Terminals

Real ones (Ghostty's engine), from View > Terminal or the Terminal's tab, in the project's folder, with
your shell or the one you pick in the settings. On Windows (10 1809 or newer) that is PowerShell 7 when it is there, else Windows
PowerShell, else cmd. New there, and not tried on a real Windows yet.

## Trends

Every build and test run is kept with its date and commit. "View > Trends" plots
them: warnings, compile time per file, time per test, tests that got slower or fail now and then. It also has the files
that change most and have problems, and the project's TODO, FIXME and HACK notes.

More: [Trends](tests-and-runs.md#trends).

## A Python console

The Console panel, at the bottom, runs lines of Python in the project's own environment: `import` finds its packages and the files of the folder.
Enter runs the line, Shift+Enter goes to a new one, Up and Down bring back the ones before. Results show as in a notebook, with their tables, plots and errors,
and the Variables panel lists what is in memory. The buttons beside the line interrupt what runs, restart Python and clear the results.
It needs `ipykernel` in that environment: Candide offers to install it.

A second console, in Candide's own Python, is for scripts that drive Candide itself: View > Panels > Candide Console. There, `run("trends.plot", sql="...")`
runs a command, as an agent does.

## Web requests

A `.http` or `.rest` file, as JetBrains' HTTP Client and VS Code's REST Client write them, is read as requests: there is a Send above each
one, and the answer shows beside the code. `@name = value` lines hold what the whole file uses, `{{name}}` puts it in a request, and a line
beginning with `###` begins another one, the words after it naming it. Run > Send Request sends the request the caret is in.

```http
@host = http://127.0.0.1:8000

### List the missions
GET {{host}}/missions?limit=3
Accept: application/json

### Add one
POST {{host}}/missions
Content-Type: application/json

{"name": "{{$uuid}}"}
```

`http-client.env.json`, in the folder of the file or the nearest above it in the project, names environments: `{"dev": {"host": "http://127.0.0.1:8000"}}`.
The words above a request then read "With: dev", and a click on them lists the environments. `http-client.private.env.json` wins over it, name by name.
The answer reads as JSON with its indentation, or as what it is when it is a picture; Headers and What was sent stand beside it, with what proves
who asked hidden. A value nobody gives stops the request, and its name is said. A JetBrains script beside a request is not run.

A redirect to another server gets none of what may prove who asks, and no body: the answer is then the redirect itself.

An agent sends one with `http.send`, and you are asked each time: the question says where it goes, what goes along, and which private values it uses.

## Jupyter notebooks

An `.ipynb` file opens as a page: its text, code, tables, pictures and errors, each cell edited
in its place. Shift+Enter runs a cell and goes to the next one, Ctrl+Enter only runs it, the arrows go from cell to
cell, Enter or a double click edits a text, Ctrl+F finds in all of them; the chosen cell has a bar on its left, and in its corner small buttons to run, move, add and delete; the rest is in the Cells menu and on a right click. Cells run in the project's own Python, which needs `ipykernel`: Candide offers to install it.
F12, Shift+F12 and F2 (definition, uses, rename) work in a cell, for all cells and the project's files; a name renamed in a file is renamed in the notebooks that use it.
Formulas are drawn, there and wherever Mermaid is: `$ ... $` in a sentence, `$$ ... $$` alone, GitHub's ``$` ... `$`` and `math` blocks; sympy's results as well.
In what others wrote on GitHub, a formula or a diagram that does not show all its words (`\phantom`, white letters, a link's description) stays as it is written: an agent reads that text too.
"Cells > Kernel" lists the other Jupyter kernels of the machine (R, Julia...). When a cell asks something (`input()`), a line under it takes the answer.
Nothing runs, and nothing is loaded from the web, when a notebook opens. A saved file only changes where you changed it.
Agents can read cells, and change and run them once you agree (`notebook.*`). In an error, "Cell In[3], line 2" and the files it names lead there.

### Running a script part by part

A line `# %%` in a Python file begins a cell, as in Spyder and VS Code; what follows it on the line is its name (`# %% Plot`).
"Run Cell", "Run Above" and "Debug Cell" are written over each. Ctrl+Enter runs the cell of the caret, Ctrl+Shift+Enter goes on to the next one; the Cells menu has the rest.
The results show beside the script, one under another in its order: text, tables, plots, errors. A figure of Plotly is drawn too,
without a browser (not its 3D ones nor its maps: a line then says what to run to see it as a picture). They stay with their cell while you edit,
and say "changed since" when its code is no longer what ran. A click on a name goes to the cell, and an error has the line numbers of the script.
A text cell (`# %% [markdown]`, its lines written as comments) reads as a page among them. What a cell leaves in memory is there for the next ones, until "Restart Kernel". The edited files are saved before a cell runs.
The results are back when the script is opened again, on this computer only and outside the project; "Clear All Results" forgets them.

The line under the results tries something with what is in memory, without writing it in the script: Enter runs it, Shift+Enter goes to a new line, Up and
Down bring back the ones before, and so does a click on one's name.

Once a cell has run, the completions also have what its kernel knows: the columns of a data frame (`table.pri`, `table["pri`), the keys of a dictionary, the
names a cell made. It is so in a notebook, in a script with cells and in the line under its results, and for the kernels of other languages. A kernel that is
running a cell is not asked. The **Variables** panel, at the bottom once a cell of a script or of a notebook has run, lists what is in memory: type, size, value. A
double click opens an array, a data frame or a list as a table with its plot, which follows the cells that run.

"Debug Cell" runs one cell under the debugger, with all that the cells before it left in memory. It stops at the breakpoints of the cell, or at its first
line when it has none, and also in a function that another cell made. Debug > Stop ends the cell; the kernel and its memory stay. A cell that begins with
`%%` cannot be debugged. It needs `debugpy` in the project's Python.
Cells > "Profile Cell" runs one and shows where its time went, in the Profile tab.

Cells > "Save as a Notebook" writes the script beside itself as a `.ipynb`, with the results of the cells that did not change since. In a notebook,
"Save as a Python Script" does the opposite. Neither ever writes over a file.

Without any `# %%`, select lines and press Alt+Shift+E ("Run Selected Lines", also on a right click); with nothing selected, the line of the caret runs.
It uses the project's own Python with `ipykernel`, as notebooks do, in the script's folder.

## Agents

Claude Code, opencode and Mistral Vibe side by side in the Agents panel. Each session gets Candide's
tools over MCP and a preamble saying what to use them for, and works in this folder or in its
own git worktree.

More: [Agents](agents.md).
