# Opening, building and running a project

Open a folder, build what is in it, and run it.

## The first minutes

![The start window: New Project, Open Folder, Clone from GitHub, Several Projects, and the folders opened before](../pictures/start-window.png)

1. Start Candide. Choose "Open Folder…", or a folder you opened before.
2. Candide asks whether you trust the folder. Trust turns on git, GitHub, the agents and the language servers, which may run programs that
   the project names, as builds and tests do. Say yes when you know where it comes from.
3. Press Ctrl+B to build, when the project is one that is built.
4. Press Ctrl+Shift+F10 to run the shown file, or choose Run > Run Target… for a program of the build.

## The Start page

![The Start page of a C++ project: how it is built, its tests, the files to begin with, and the keys of the usual actions](../pictures/start-page.png)

The Start page says what Candide found (build system, Python, tests, GitHub) and what is left
to do, a build folder say; a click on a line does it. It shows while no file is open, and beside them with the first button of the status bar or
View > Start Page.

## Something failed?

A program that fails has "Debug It" in the Run panel: it runs again and stops where it fails, with the
variables there.

### Ask an agent about a failure

The panel that shows a failed build, test run or program has "Ask an agent…". You read and change what it is told, then a new agent takes it, or
one that already runs: a conversation of the Agents panel, or an agent in a Herdr terminal. Lines you select in the editor go the same way, by a
right click.

### When old C code fails

Old C code that GCC 15 refuses (it reads C as C23 when a project names no standard) is known as such:
"Build as C17", beside the failed build, sets the folder's options and builds again, and the same goes for the errors that were only warnings
before GCC 14, when there are many.

## Missing a tool?

Candide says what a project needs and is not installed.

![The list of Set Up Tools: three tools are missing, seven are there, each with what it is for](../pictures/tools.png)

"File > Set Up Tools…" lists everything in use and puts the right command for your system in a terminal; you run it, and the list looks again. It also says whether each agent is logged in, when
that can be known, and offers again what you once refused for the project.

### When a build or its set-up fails

When a build or its set-up fails, the Build panel says why above the output, in the tool's own words. When a library, a program or a compiler is
missing, the line has the command that installs it on your system, and *In a terminal* types it for you.

### A folder that nothing builds

A folder that nothing builds may hold projects that are built each from its own folder, with PlatformIO or a Makefile. One line offers to open
the one you choose, in a window of its own.

## Python environments

A project without one gets an offer: Candide makes `.venv` with uv (or pip) and installs what the
project asks for; it shows the commands first. When the dependencies change later, after a pull say, it offers to install them. The status bar
says which Python is used.

### A folder of notebooks or scripts

A folder of notebooks or scripts says nothing of what it needs: its environment begins empty, made when you first run something that needs one.
When no file says what the code needs, Candide then offers to install what it imports, of the packages everybody knows.

### Several packages in one repository

A repository of several packages (a uv workspace) gets all of them, as they are in the folder. The Python project may be a folder below the one
you opened, as the bindings of a C++ or Rust library are (`python/`, `crates/demo-py`): its `.venv` is made there. When there are several, the
form lists them: name those to install, that of the file you work on is proposed.

### Which Python is proposed

The Python proposed is the one the project asks for: in `requires-python`, `.python-version`, `runtime.txt` or conda's `environment.yml`. When it
is not on your computer and the uv of your system may not fetch one by itself, as Fedora's, one line offers to.

### Poetry 1

A project that still keeps what it needs in `[tool.poetry]` (Poetry 1) is read as any other: its dependencies, extras and groups are installed,
the Python it asks for is proposed, and the indexes it names are used. Its file stays Poetry's, written by `poetry add`.

### When the project is old

An old project may import a module that Python itself no longer has (`imp`, `distutils`, `cgi`…): one line says since which version, and offers
to make the environment with the last Python that has it. The same when it asks for a package too old for your Python (`matplotlib==3.2.2` cannot
be built with Python 3.14): PyPI is asked for which Python that version was last made, and uv downloads that Python when it is not there.

### When a package must be compiled

A package pinned at a version that is not made for your Python is compiled, for half an hour sometimes: one line says so while it is, and offers
the newest Python that has it ready. When a package has to be compiled and the library it wraps is not on your computer (`psycopg2` needs
PostgreSQL's), the line names the library, and *In a terminal* types the command that installs it.

### A package written in C++

A package written in C++ with pybind11, nanobind or scikit-build-core is a CMake project too. Once its Python environment is made, CMake finds
there what it needs.

### Modules that only the system has

Some modules are not on PyPI at all: they come with a package of the system, as `rpm`, `gi`, `dnf`, `selinux`, `libvirt` or `systemd` on Fedora,
Debian and Arch. When the tests of a project lack one that such a package already brought, one line makes its environment again with the system's
own `/usr/bin/python3`, which sees them. When that package is not installed, or the environment sees the system already, the line names it, with
the command that installs it.

### When packages are missing

When tests, a program, a notebook's cell or the Console fail because packages are missing, Candide offers to install those the project names in
an extra, a group, a requirements file, a `setup.py` (read, never run) or the `pip install` lines of its CI, and those everybody knows (NumPy,
Matplotlib, pandas…). It never guesses another package from the name of a module, and offers no guessed package in a project that uses another
index than PyPI.

## Building and running

Build, and go from error to error.

![A failed build: a wrong name is underlined in red in the code, and the Problems panel lists the error with the right name](../pictures/building-error.png)

1. Press Ctrl+B (Build > Build).
2. When it fails, the errors are in the Problems panel and on their lines. F4 goes to the next one.
3. Correct them and press Ctrl+B again: it saves the files and builds what changed.

Meson, CMake, Make, Cargo, Go and Node projects build and test from the Build menu ([Arduino
sketches](microcontrollers.md) and [FPGA designs](fpga.md) too), with errors listed in Problems.

### Where the errors go

The errors of webpack, esbuild, Vite, Rollup, Next.js, Babel and ESLint go to Problems, each at its line, as those of a compiler. The compiler's
warnings about libraries kept in the project (`subprojects/`, `third_party/`…) are under one row at the end of Problems, and counted apart.

### The first build

The first build asks how to set the build folder up, then goes on by itself: the form lists the options of the project with their defaults, its
cross and native files or its toolchain files, and CMake's presets. Projects written for CMake 3.4 or older are set up by CMake 4 too.

### When a build file changes

When a `meson.build` or a `CMakeLists.txt` changes later, one line offers to configure again: a build does it too, but until then C and C++ files
may show old errors. What Meson or CMake finds wrong in these files is in Problems, at its line.

One line also says when the C or C++ file you look at is not compiled by the build folder in use. Candide then reads it as it does a neighbour,
and some of its errors may not be real.

### Several projects in one folder

A project may have nothing to build at its top, and folders below that are each a project of Meson or CMake: `firmware/` and `simulator/`, or the
lessons of a course. The form then asks which one to set up, and begins with that of the file you look at. All their build folders are in one
list. The board, the targets and the tests are those of the one in use, and one line offers the other when you open a file of it.

### The Meson or CMake panel

See what the build makes, and change its options.

![The Meson panel beside the code: the program, three tests and the library that the build makes](../pictures/building-panel.png)

The Meson or CMake panel, on the right, begins with the build folder in use, another one a click away, and how it is set up. Below:

- **Targets**: programs first, then libraries, then the rest, and last the libraries kept in the project; each opens on its source files. The
  buttons of a row build, run and debug it. A right click also goes to the line of the build file that makes it, and lists what it uses (the
  libraries it is linked with, what is generated for it) and what uses it.
- **Options**: the project's own first. Change as many as you like, then Apply: the build is configured once. What differs from the project's
  default has a colour, and says that default under the pointer.
- **Libraries** (Dependencies for CMake): what the build found on the computer, with versions, and what the project downloads.
- **Wraps** for Meson: the libraries it downloads in `subprojects/`, which are out of date, and their update. When a build fails in one of them,
  the Build panel says so, and "Update It and Build" takes the newest one, configures and builds again.
  A wrap whose `patch_directory` files differ from those in its folder says "patch files differ": Copy Patch Files copies them there again, and is offered above the files as soon as they differ. "downloaded with an older wrap": the wrap file changed since; Redownload brings what it says now. When
  Meson stops because such a subproject has no `meson.build`, the Build panel names the wrap.

### Cleaning, installing, packaging

- **Clean, install, package, delete**: its "…" menu, and the Build menu, also clean, install (into a folder aside, to look at what it installs,
  or for good; all of it, or one component of CMake, one tag of Meson), make a package (`meson dist`, `cpack`) and delete a build folder.
- **Compare build folders**: Build > Build Folders > "Compare Build Folders…" shows the options that two folders do not have alike.
- **A terminal with its environment**: "Terminal With Its Environment", beside it, opens a shell that finds what a Meson project built, with its
  libraries and Python modules (`meson devenv`).
- **Presets**: Build > "Preset…" sets up, builds, tests or packages with one of CMake's presets, or runs all the steps of a workflow.

### A project with only a Makefile

**A project with only a Makefile**, or a `configure`, needs nothing more. In a folder you trust, Candide asks make what it would do, without
building. From that it knows the programs, their source files, and how each file is compiled, so that errors, completion and "Go to Definition"
are right in C and C++.

The Make panel lists the programs, then the other commands of the Makefile (`clean`, `install`). `configure` runs before the first build.

When the Makefile changes, one line offers to ask make again, and a build does it too: a Makefile can run commands as it is read, so Candide does
not do it by itself. A Makefile in a project of another build system, or in a Python one, is left alone.

### Files compiled at once

The status bar shows how far a build or a run of tests is, yours or an agent's: a bar, and "37 of 120". The bar slides while nothing is counted.

On a small machine, Settings > "Files compiled at once" limits how much of it a build takes: a number, or "As free memory allows", which counts
2 GB for each file when a build starts. It is `build_jobs` in the settings' file.

When a build runs out of memory, one click builds again with fewer, and keeps that number for this project alone. The row below, "The same, in
this project", shows it: give a heavy project fewer files than the others there. A build of more than 20 seconds ends with the two files that
took the longest; Trends has them all.

### Coverage

The option `b_coverage` of a Meson folder, `--coverage` of a CMake one, shows in the editors which lines the tests ran. For Rust, Go and
JavaScript, "Coverage" in the Tests panel does.

### Running and saving

Run a file or a target from the Run menu. The menus only show what fits the project, and what the View menu shows or hides is ticked when it is
shown. Building, running, testing and debugging save the files you edited first. The status bar says how many are not saved; a click saves them.

### A program that answers on a port

When a program you run prints an address of this computer, and something answers there, one line above the files offers to open it in the
browser: "Your program answers at localhost:5173". The line goes away when the program ends. It shows the host and the port only, for the rest
may hold a token.

### Your unsaved edits

Edits you did not save are kept every two seconds, outside the project, in a folder only you can read. After a crash or a power cut they are back
in their tabs, still unsaved, and one line says so. Where the file changed meanwhile, that line asks before it brings your edits back.

### The files of last time

If Candide ended while it opened the files of last time, it asks before it opens them again. "Quit anyway" drops them.

## Errors in templates

An error inside a library's template is shown on the line of your code that uses it, `std::sort(all.begin(), all.end())`
for example, and once however many times the compiler says it. The arrow beside it in Problems opens what the compiler noted: first why, such as
"no match for operator<", then the way from your line to the library's, then the candidates. A click on one goes there.

### When a program does not link

When a program does not link, each missing function is in Problems once, at the first line that uses it, with the other uses. When a file of the
project defines it, the message names that file: it is not among the sources of the program, or it is C that C++ was not told of. A variable
defined twice, a library that is not there and a firmware too large for its chip are said in the same way.

## Running with arguments

"Run > Run Options…" says how the shown file, or a target of the build, runs: its
arguments, its variables (`LOG=debug`), its folder, and whether it runs, is debugged and profiled in the Terminal panel, for a program that asks
for something to be typed. The arguments are written as in a shell; under the form, each one is as the program gets it.

`{file}` stands for the shown file, `{project}` for the project's folder, and what a program ran with before is in a list. It is kept for each
program in `.candide/run_options.kept`, follows a file that is renamed, and Run, Debug and Profile all use it.

### A file inside its own package

A Python file that imports from its own package (`from . import main`) runs, is debugged and is profiled as a part of it, as `python -m package.file`
does. Python refuses such imports in a file run by its path.

Agents: they read the options with `run.options` and change them with `run.set_options`, once you agree.

## Your own commands

"Run > My Commands…" keeps it: build the manual, start a server, copy to
another machine. Give it a name, the line as in your shell, and a folder if it is not the project's.

From then on it is in that list and in the command palette, with what it runs. Its lines go to the Run panel, or it runs in the Terminal panel
when it asks for something. "Run Again" and "Stop" work as for a program.

### Variables in a command

`{file}` stands for the shown file and `{project}` for the project's folder; a script it starts finds them in `CANDIDE_FILE` and `CANDIDE_PROJECT`.
In a line for another shell, write the variable, in single quotes: `sh -c 'cat "$CANDIDE_FILE"'`. The project's Python environment is active.

### Changing a command

A right click in the list changes or removes a command. They are kept in `.candide/commands.kept`, and run only in a folder you trust.

Agents: they see the commands with `run.own_commands` and run one with `run.own`, once you agree.

## Terminals

Type commands in the project's folder.

![The Terminal panel, where a Python program printed its report](../pictures/terminal.png)

View > Terminal (Ctrl+`) or the Terminal's tab opens a real one (Ghostty's engine), with your shell or the
one you pick in the settings. On Windows (10 1809 or newer) that is PowerShell 7 when it is there, else Windows PowerShell, else cmd. New there,
and not tried on a real Windows yet.

## The window of a PRISM program

"Run > Show Its Window…" shows the window of a program made with
[PRISM](https://prism-gui.readthedocs.io): the Python file that is shown when it imports `prism`, else a program of the build, which you pick.

Candide builds it and runs it without opening anything; PRISM draws the window aside, writes its picture once nothing moves in it, and ends. The
arguments, variables and folder of "Run > Run Options…" count. The item is in the menu when the project or the shown file uses PRISM.

### The tree of widgets

Tick "Widgets", beside the title, and a tree of the widgets stands at the left of the picture: each has a row, under the widget that holds it,
with the last part of its name and its size. The widget of the selected row is outlined in the picture. A double click on a row goes to its code,
as a click in the picture does: a widget hidden under others has a row too.

### Drawn again after each save

It is drawn again each time you save a file of the project, as long as the tab is open and "After each save" is ticked. When the program no
longer builds or starts, the tab says why over the last picture there was.

Two lists beside the title draw it at another size, as a narrow window, and with PRISM's light or dark theme; the
program itself is not changed.

### From a widget to its code

Rest the pointer on a widget of the picture: it is outlined, with its name in the code (`Lab::rate`, `Lab.rate`). Click it: the line that makes
it. In a C++ program the names come from reflection (GCC 16 with `-freflection`, which PRISM's build turns on by itself).

Agents: `run.window_picture` gives it the picture and the place of each widget in it, once you agree. What it writes is not run by itself: the
window is drawn again when *you* save.
