# The release after Candide 0.0.13

Not released yet. It needs prism-gui 0.1.18.

- **MicroPython, on the board that is plugged in.** A project whose files import `machine` or another module of a board is run there by
  "Run File", its `print` in the Run panel and its traceback with the names of your files; Stop stops it on the board. "Build > Load into the Board"
  copies what the board reads, at the paths of the project, and says what is more than it takes. mpremote is installed in one click.
  **The board's names** come in one click too: the editor reads the type stubs of that kind of board, so `time.sleep_ms` is right and
  `machine.` completes. Modules in the project's `lib/` folder are found, as the board finds them.
- **Waves** closer to GTKWave: rows with colours, curves for numbers, marks, headings, values in hexadecimal, decimal, binary, octal or
  text. A value that has a name in the code shows it, as the states of a machine: from VHDL types, Verilog constants, SystemVerilog
  enumerations, packages and included files.
- **Projects with only a Makefile**, in C and C++, or with a `configure`: programs, commands, tests, errors in Problems, and the right flags for each
  file, without anything to set up. Tried on Lua, kilo, jq and Redis.
- **Memory errors, leaks and data races** in C and C++: "Run > Find Memory Errors…" runs the tests with the compiler's checks in a build folder
  of their own, or a program or a single test under valgrind. Each error is in Problems, on your line, with where the memory was freed and asked for.
- **One machine instruction at a time**: "Debug > By Instruction" steps over or into a single instruction, and "Show the Instructions Here" opens a tab with the
  instructions round where the program stopped: an arrow where it is, and the line of the code each comes from. The tab follows each step.
- **Debugging C and C++**: stop when a value changes, see the memory of a value or behind a pointer with what each step changed, and open what is left of a
  crash (a core file, or the crashes Linux kept) to see where it was, with its variables.
- **A program that does not link** has its errors in Problems: each missing function at the line that uses it, with the project's file that defines it if there is
  one; what is defined twice, the libraries not found, a firmware too large for its chip. The assembler's errors are there too.
- **STM32CubeMX projects**, and any project for an STM32 whose linker script has the chip's name, are built, loaded and debugged as they are. `board.toml` may name
  a chip and a probe for a board of your own.
- **Projects with several builds and none at the top** (`pc/`, `stm32/`, `tests/`): each folder with a `meson.build` or a `CMakeLists.txt` of its own can be
  set up, built and tested, without opening it by itself. The board shows while the firmware is what is built.
- What is wrong in a `meson.build` or a `CMakeLists.txt` when a build is set up is in Problems and on its line, and F4 goes there. When a module of CMake
  complains, it is at the line of the project that asked for it.
- A picture of Qt (a `QPixmap` or a `QImage`, what `widget.grab()` gives) shows as a picture in the Console, in notebooks and in script cells.
- The offer to update a library in `subprojects/` that no longer compiles is made for wraps written before Meson 0.60 too.
- **Projects written for CMake 3.4 or older** are set up by CMake 4 too.
- A compiler or a program that prints hundreds of megabytes no longer holds the build, nor fills the memory; colours are read five times faster.
- **Microcontrollers that crash**: the debugger stops on the line that did it and says why, the tasks of FreeRTOS are listed with the stack each never used, and the
  addresses an ESP32 or another board writes on its serial port as it crashes are followed by their functions and lines.
- **The time of each line**: after "Profile File" or "Profile Target…" the files show the share of the time of each line beside its number, and the Profile tab lists the slowest lines. For compiled
  programs it also says how many instructions the processor did in a cycle, the branches it guessed wrong and the cache misses; and each new profile, how much faster it is than the one before.
- **What fills a program, and how deep its stack goes**: two items of the Run menu show, in the Profile tab, the bytes of each section, folder, file and
  function, for the flash and the RAM of a microcontroller, and the deepest calls of `main`, of each task and interrupt.
- **A program that hangs**: pause it, and each thread says which lock it waits for and which thread has it; a deadlock is said as such (C and C++).
- **From a widget to its code**: click a widget in the picture of a PRISM program's window, and the line that makes it opens.
- **Notebooks and scripts alone in a folder**: running one that needs a Python environment offers to make it, installs `ipykernel`, then the packages it lacks
  among those everybody knows, one click each, and goes on. Packages that are installed are no longer underlined as missing.
- **The registers of a board's chip in one click**: while you debug on a board, Candide offers the file that names them (STM32, ESP32, Pico) and fetches it.
- **Is it faster?** "Run > Profile > Time It…" runs a program many times, says how long it takes and whether a change made it faster than the time before, or than at another
  commit; each benchmark of Google Benchmark, nanobench, Criterion, Rust or Go has its own line.
- **The window of a PRISM program beside its code**, in C++ or Python, drawn again after each save: "Run > Show Its Window…", at another size or
  in the light or dark theme too. An agent can look at it too.
- **Candide opens again at the size and place you left it**, and larger the first time.
- **Manual Page**: what `man` says of the C function at the caret, in a tab.
- **Check the Code** is there for C and C++ too: clang-tidy reads the files you changed, the open one or the whole project, several at once. Candide installs it in one click.
- **Show Structure Layout**: right-click in a struct or a class of C or C++. Each field says where it starts, its size and the bytes lost after it; the
  first line says how small the structure would be in another order.
- **The Assembly tab says how long the inner loops take**, with `llvm-mca`: the cycles of a turn, whether it waits for the turn before or fills the processor, and how long each
  instruction takes. It also shows two more things of the lines you ask for: the code with its macros replaced, and what the optimizer did or could not do (loops vectorized or not, and why; calls inlined). The assembly of files full of templates, once refused as too long, is shown.
- **Errors in templates** are on the line of your code that uses the template, not in the library's header, and the hundreds of lines the compiler says about one are
  under it, the reason first. What a compiler notes elsewhere shows under any problem.
- **Debugging** has its buttons over the code: continue or pause, step over, into and out, restart, stop. Drag the bar by its dots; it is found
  again where you left it. "Debug > Stop" ends the debugged program only, no longer one that runs beside it.
- **The header of the function you read** stays at the top of the editor, with those of its namespaces, of its class and of the loop you are in, also
  where braces stand alone on their line or the arguments take several. A click on one goes
  there. "View > In the Editor > Function Headers at the Top" turns it off.
- **Thin lines show the indentation**, and "View > In the Editor > Spaces and Tabs" each space and tab. **Go to Matching Bracket** (Ctrl+Shift+\) goes to the other of the pair.
- **Text suggested as you type**, greyed at the caret, from a model server of your own (llama.cpp, Ollama, vLLM): Tab takes it. Off until you name one in the settings.
- **An agent writes the commit message**, if you ask in the "…" menu of the Git pane: it comes in the box, for you to read and commit.
- **Go to Implementation** (Ctrl+Alt+F12) and **Go to Type Definition**: from a method to those that override it, from a class to those made from it, from a variable to its class.
- **Show Definition Here** (Alt+F12) reads a definition without leaving the file; **Last Edit** (Ctrl+K Ctrl+Q) goes back to where you typed.
- **A name from the completions brings its import**, or its `#include`: Python, C, C++, Go, TypeScript, Rust. The list says which module each comes from.
- **The completions open after a dot**, `->` and `::`, with nothing typed yet, in the order the language server means. The list scrolls with the wheel, and what the name
  picked is, its signature and its documentation, shows beside it.
- **The completions know what is in memory** once a cell of a script or of a notebook has run: the columns of a data frame, the keys of a dictionary. The line
  under a script's results has them too, and takes several lines (Shift+Enter).
- A completion replaces all of what it stands for: `"./big-f` no longer becomes `"./big-big-file`, nor `d["a-k"]` a key with four quotes.
- **A test that fails now and then** can be run until it does, up to 100 times: right-click it in the Tests panel (pytest, Meson, CMake).
- **Tests of Meson and CMake** are listed by suite or label, and a whole suite runs from its row.
- **Switch Code/Test** (Ctrl+Alt+Shift+T) goes from a file to its tests, and back.
- **Extract Variable, Extract Function, Inline Variable** (Ctrl+Alt+V, Ctrl+Alt+M, Ctrl+Alt+I), for Python without any tool to install, and for C, C++, Rust, Go and TypeScript
  through their language servers. The new name is selected where it is used too: type a better one.
- **Python scripts part by part.** A line `# %%` begins a cell, as in Spyder and VS Code: Ctrl+Enter runs it, and its text, tables and plots show beside
  the script. Alt+Shift+E runs the selected lines, and "Debug Cell" stops in one with all that the others left in memory; one is profiled
  too. The results are there again when the script is opened the next time. A line under the results tries something without writing it in the script. Text cells (`# %% [markdown]`) read as pages among the results. A script is saved as a notebook, and back. The Notebook menu is the Cells menu now.
- **Plotly's figures** show in notebooks and beside scripts, without a browser: lines, dots, bars, histograms, boxes, heat maps, pictures, pies. An agent is told what is on one.
- The last value of a script's cell is no longer called unused: it is what the cell shows.
- A PDF with a password opens: the tab asks for it.
- The errors a C++ file had before its project was configured go away when it is, instead of staying until the file is edited. So do those of any
  language whose server starts again.
- In a window too narrow, a long message is cut with "…" and no longer pushes the rest of the status bar out; the pointer over it shows it whole.
- A failed test of Meson, CMake, Cargo or Go says why in the Tests panel, and each check that failed is in Problems and on its line, also when Catch2 or doctest
  wrote it to a file (`-r xml -o x.xml`).
- A Python package that Meson builds (meson-python) no longer fails with "rebuilding the editable package failed" when it is imported: what builds it is kept in
  its environment. One made before: "Make it again" in the Python panel.
- The compiler's warnings about libraries kept in the project (`subprojects/`, `third_party/`…) are under one row at the end of Problems, and counted apart: your own
  are no longer lost among them.
- When tests fail because Python packages are missing, one click installs them, if the project names them somewhere: in an extra, a group, a requirements file or the
  `pip install` lines of its CI. This works for the Python tests of Meson and CMake projects too, for a file you run, and for a cell of a notebook, a script or
  the Console. When it is the project itself that is not installed, it says so and installs it.
- **A Python file inside a package** (`from . import main`) can be run, debugged and profiled: Candide starts it as a part of its package.
- A Meson project that asks Python for modules (`find_installation(modules: …)`) and does not find them is offered a Python environment, or the packages.
- A new Python environment gets the project's group that has pytest, whatever its name (`ci`, say).
- The status bar says how far pytest is, and why packages do not go together when an environment cannot be made.
- A CMake build folder that is deleted while its tests are being listed no longer comes back.
- Run All Tests in a Meson or CMake build that leaves the project's own tests out (`with_tests`, `BUILD_TESTING`…) says which option is off, and turns it on in a click.
- A Python repository of several packages (a uv workspace) gets an environment with all of them, as they are in the folder: before, the released ones from PyPI could be installed instead.
- What Candide runs, tests, debugs or profiles in Python finds the programs of the project's environment by their names, as in a terminal where it is activated.
- A package that a `conftest.py` needs and the project names, in an extra say, is offered too.
- A missing package that an extra or a group of the project names is offered with the rest of it: one click, not one a package.
- In a folder with several Python packages side by side, the form of a new environment names them and proposes the one of the file you work on.
- In a project of Node, Cargo, Go or make, the tests of helper scripts deep in the folder are no longer run with the project's.
- A part of Qt that CMake does not find is named, with the package that has it, or Qt's Maintenance Tool when Qt came from its own installer.
- An error of CMake in a function of the project is told at the line that calls the function, with the name of the target or package it is about.
- The `requirements_dev.txt` beside a `pyproject.toml` is proposed for a new environment too, and a package named there is offered when a test lacks it.
- A pytest that the project pins and that is too old for its Python is said so, and a newer one is a click away.
- A warning of a file that several programs compile is in Problems once, not once a program.
- A compiler that is not where the project's toolchain file says is told with that file, which one click opens, also when the project chooses the file itself.
- In an ESP-IDF project, completion, hover and jumps work for the newest chips and the first ones too: Candide uses the clangd that ESP-IDF brings.
- An `#include` that is not used directly is a hint in the editor, no longer a warning: an umbrella header is no mistake. A `.clangd` with `UnusedIncludes` keeps the warnings.
- A file of a project inside the project (the firmware of a board beside a desktop program) says so when the build leaves it out, and one click opens that project in its own window.
- A language server that crashes is started again by itself, with the open files; one that keeps crashing is tried again when you save.
- Rust: when the toolchain has no sources of the standard library (rustup leaves them out), Candide offers to add them. Without them, macros such as `println!` were shown as errors.
- The status bar says how far a build of Rust is.
- A mistake in Verilog or VHDL no longer goes from Problems when a build ends at the same moment as the check made at each save.
- A Rust file or folder that you rename takes its `mod` and `use` lines along, by rust-analyzer. The status bar names the files that still say
  the old name: rust-analyzer leaves out what is in `println!`, and what names a file that went to another folder.
- **Go's race detector**: "Run > Find Memory Errors…" runs a Go project's tests with `go test -race`, and each race is a problem on your line, with what the other goroutine did and where each was started.
- Trends: the tests run with memory or data race checks are no longer counted as ordinary runs, which looked like a sudden slowness.
- What a language server has to say ("gopls not found") leaves the status bar after 20 seconds: it stayed there for ever, also once it was no longer true.
- Debugging: Pause shows the line of your code that waits, not the inside of the library it called. Go programs and tests were debugged with the real delve.
- Debugging Go: long slices and maps are listed whole (64 values were shown, and nothing said so), "Show Value as Table" has the keys of a map and the fields behind pointers, and a program that runs already can be joined.
- **Go's benchmarks** are in "Run > Run Target…", each named with its package (`BenchmarkJoin (geo)`), and in "Time It…", which compares its times with those measured before.
- Meson: tests that lack a package ("No module named numpy") because the build folder was set up with another Python than the project's environment are offered the environment. The package was offered again and again, though it was installed.
- **Rust in Miri**: "Run > Find Memory Errors…" runs a Cargo project's tests in Miri, Rust's interpreter, which finds undefined behaviour, data races between threads and memory that was never freed. Each shows on your line, with where the memory was allocated or freed. A test that Miri cannot run is skipped, not failed. It needs a nightly toolchain, which "File > Set Up Tools…" installs.
- A Rust crate in a folder below the opened one (`native/`, `crates/core`) is built, tested and debugged when nothing else builds the project, without opening its folder.
- Markdown preview: the settings above a page (`title: ...`) are a block of code, no longer words run together, and links by name (`[[Page#Heading|words]]`, `![[picture.png]]`, as Obsidian and Quartz write them) can be followed.
- Node projects: tests that a script runs with `tsx --test` are listed and run one by one.
- A folder cloned inside a trusted one is never taken for that folder's project before it is trusted itself.
- After the tests of a build, the status bar says how many passed, or how many of them failed.
- A folder of scripts whose packages only its CI names gets them all with the first one that is missing.
- **All the packages a notebook, a script or the tests need** are offered at once, with the first one that is missing. Before, it was one click for each.
- When a cell stops "Run All Cells", the notebook says which one, and "Show It" goes there.
- Profiling a Python program that uses `multiprocessing.Pool` could wait for ever at the end of the pool. It no longer does.
- **Each test of a file in Python with cocotb** is a row of the Tests panel, with its result, its line and its own time, under the name of the file; one
  runs alone, and the waves of a test are those of its bench. A test written for several cases shows each of them once it ran.
- Markdown preview: a link as the web site has it (`/guides/First-steps`, `setup.html`) opens the page it is made of.
- **A tree of the widgets of a PRISM program's window** stands at the left of its picture, under the widget that holds each: a widget hidden
  under others, or too small to click, has a row with its name and size. A click outlines it in the picture, a double click goes to its code.
- When a debug session ends, the program that serves the board to gdb ends with it. An emulator (QEMU) went on for ever, with a whole processor. So does what that program started itself.
- **Files compiled at once** can be fewer for one heavy project: see "The same, in this project" in the Settings window. When a build runs out of memory, the button that
  builds again with fewer sets it for that project only.
- **The debugger stops where a Rust program panics**, a failing test too, on the project's own line. "Rust panics" in the Debug panel turns it off.
- **Debugging C, C++ and Rust with gdb, expressions that call a function of the program** (`v.size()`, `name == "x"`): a watch with one was asked again
  for ever, one with a text in it could make the whole session answer no more, and one that crashed (a null pointer) left the program inside the crash.
- With gdb, a name typed in the debug console shows the variable: before, `s` stepped the program and `total` was an "undefined command". gdb's commands still work
  there; with a backquote before it (`` `s ``), a word is a command whatever the variables are called.
- **How long each thread of a compiled program waited, and for what**: "By thread", over the table of the Profile tab, lists the
  threads with the time each ran, the time it was ready to run while every processor was taken, and the time it waited, and what for: a
  lock, a pause, data, the disk...
- **Debugging C, C++ and Rust, a struct or a container says what is in it**, with gdb and with lldb: `sides = {1, 2, 4.5}` instead of `std::vector of length 3, capacity 3`,
  and `{name = "a", next = 0x0}` instead of `geo::Shape`. A map has its keys as the names of its rows, types come without the arguments nobody wrote, and
  "Add watch" works on every row: the values of a map too, and those of Fortran (`grid(:,2)`, `p%x`).
- **A stop where a C++ exception is thrown or caught says which one**: "std::runtime_error: a mistake" instead of "breakpoint" or "C++ Throw".
- **Debugging Rust with lldb, as on a Mac**: a `String`, a `Vec` or an enum shows as Rust has it (`"text"`, `{1, 2, 3}`, `Some(4)`), not the parts it is made of.
- With lldb, a watch with a cast to a const type (`*(const double*)p`) no longer makes the whole session answer no more.
- What a thread waits for is named in programs made with LLVM's C++ library too, a Mac's: which lock and, on Linux, which thread has it.
- **Change Value…**: a right click on a variable or on a watch of the paused program gives it another value, written as the language of the program
  writes it, and the panel, the code and the tables show it at once. An agent has `debug.set_value` for it.
- **Zephyr projects** are recognised by their `CMakeLists.txt`. "Build > Build for a Board…" lists the boards Zephyr has, from the one
  it installs and the project's own, sets a build folder up for the one you pick and builds it; a second board gets a folder of its
  own. Built for `native_sim`, the program is run and debugged as any other. A mistake in `prj.conf` or in an overlay is
  shown at its line, and so is an option that Zephyr silently leaves out. The program may be in `app/`, as in Zephyr's example-application. "Build > Load into the Board" writes the program with `west flash`, as the board's maker wants. Zephyr, the Zephyr SDK and
  `west` are looked for without a shell to prepare, and Set Up Tools says what is missing.
- **The whole chip** is drawn behind the cells of View > Chip, with what each of its tiles holds: its memories, its multipliers, its pins and its
  clock lines, so that one sees what the design leaves empty. A click on an empty tile says what it is, and each row of "Used" takes the colour
  of its kind.
- A package too old for the project's Python is named with the Python it was last made for, which one click takes.
- A mistake in a C++ template is one problem, with how many times it was said and where each came from below it, not a hundred alike.
- A cross compiler that a CMake project names after its `project()` line is known to the code help: its headers are no longer "not found".
- Old C code that GCC 15 refuses (it reads C as C23 when a project names no standard) is known as such: "Build as C17", beside the failed build, sets
  the folder's options and builds again. The same for the errors that were only warnings before GCC 14, when there are many.
- Dockerfiles and Containerfiles are a language: colours, completion, help and mistakes (`docker-langserver`, installed when you agree), formatting on request.
- "Run File" on a Dockerfile makes its image with podman or docker, from the folder that has the files it copies; when a step fails, the reason is on its line.
  One line then offers to run it, with its ports open on this computer.
- A Zephyr program for an emulated board (`qemu_…`) is started in the emulator with Run, and debugged there with Debug: breakpoints, variables, and what it writes.
- **Web requests** kept in an `.http` or `.rest` file are sent from the editor, as JetBrains' HTTP Client and VS Code's REST Client write
  them: a Send above each request, its answer beside the code as JSON, Headers or What was sent, environments from `http-client.env.json`,
  and what proves who asked hidden from an agent. Nothing is sent by itself.
- A mistake in a GitHub workflow (a key that does not exist, `${{ matrix.pyton }}`, an input an action does not have, a runner's name) is
  underlined as it is typed, and listed in the Problems panel, by actionlint, which Candide offers to install for itself.
- **QML**: completion, mistakes, renaming and formatting by Qt's own language server, which Candide installs with PySide6; "Run File" shows the page.
- **A failed test says which commit broke it**: right-click it in the Tests panel, "Find the Commit That Broke It". The test, as it is written now, runs
  on the commits before, in a copy of the repository made elsewhere, and the commit opens in the Git panel; your files and `.git` are never touched. A test of Meson or CMake too, and then it is the test that each commit has, built in a folder of its own with the options of your build folder. A test of Cargo or Go too, and then `cargo test` or `go test` runs it, with what Rust compiled kept from one commit to the next. A test of Node too, and then vitest, jest or `node --test` runs it with the packages you installed today. An agent has it as `tests.find_breaking_commit`.
- A commit that the project's own hooks refuse shows all they said in the Run panel and what they found in the Problems, on their lines; a project that checks its commits with pre-commit but whose copy has no hook is offered to turn it on, and "Git > Check the Changes as a Commit" runs the same checks without a commit.
- **clang-tidy's own fixes** for what "Build > Check the Code" found: Quick Fix at the caret, or a right click on a row of Problems, makes the change it proposes, and "Fix all 200 of performance-unnecessary-value-param" every one of that check in the project.
- A design for an FPGA with no test bench and no board said "Build: done" though nothing was made: it says now what is missing, and where to choose it.
- The tests of a React app made with `create-react-app` (`react-scripts test`) run once and end, instead of waiting for ever for a file to change;
  each has its row, runs or is debugged alone, and tells which lines it runs.
- A CMake project that needs an older Python: once Candide has made the environment, the build uses it and goes on by itself. A project that looks
  for Python the old way (an old pybind11 does) took the newest one of the system whatever was offered.
- Closing Candide while a script or the tests of a Node, Go or Make project ran waited for them to end, for ever when they do not: they are stopped.
- **A program that serves pages** (React or vite, uvicorn, Flask, Django, `python -m http.server`): one line above the files says where it answers,
  as `localhost:5173`, with a button that opens it in the browser. It goes when the program ends.
- A Python project that declares nothing: once its environment is made, Candide offers to install what the code imports. Its list of the packages that
  everybody knows went from 51 to 179 (numexpr, Flask, Django, IPython, PyQt…), and all that the project's own modules need is asked for at once.
- HTML, CSS, SCSS and Less have code help: tags, properties and what they mean, mistakes in styles, the Outline, formatting.
- **HTML pages** open with "Run File": a page of the project is served on this computer and shown in the browser, where its modules and its `fetch` work as on
  a web site, and it shows itself again when you save it or a file it uses.
- Profiling a program that closes all its files, as a daemon does, can no longer take what it writes in a pipe of its own.
- Python projects with a `setup.py`: its extras can be chosen as the environment is made. Tests in files that pytest's settings name (`python_files = tests.py`) are found.
- One test of a JavaScript project alone, run or debugged, gets the variables its `test` script gives (`NODE_OPTIONS=--experimental-vm-modules jest`): without them jest could
  not read its files.
- ESP-IDF and Pico SDK projects in folders below the top, as the examples of a driver, are set up with their SDK. When the compiler of a chip is missing, the line offers
  ESP-IDF's own command for that chip.
- When a Python package has to be compiled and the library it wraps is not on the computer (psycopg2, mysqlclient, lxml, python-ldap, PyAudio…), the line under the
  toolbar names it and types the command that installs it in a terminal.
- With CMake, the tests of a library are no longer offered as the project's own.
- **The tests of a Django project, and of one whose tests are in `tests.py`**, are found and run: the Tests panel no longer says the project has none. A Django project's tests use pytest-django, which Candide offers to install, and the settings module its `manage.py` names.
- **mocha**: its tests are in the Tests panel one by one, with their result; one, a file or all are run, and one is debugged. A script that starts mocha behind `nyc` or `c8` is read too.
- A **component of ESP-IDF** opened by itself no longer fails to configure: its examples are the projects that can be set up.
- Python projects whose requirements are in a **`requirements/` folder** (many Django ones): `local.txt`, `dev.txt` or `test.txt` can be chosen, and what an included file asks for is no longer forgotten when Candide says what is missing.
- When a package has no ready-made version for the project's Python, the Python it was made for is offered also when only the missing packages were being installed.
- **Run File serves a web application**: Django's `manage.py`, or a file with a Flask or FastAPI application, is served as its framework does for a developer, starts again when a file changes, and is offered in the browser. Before, it ended at once or only printed its help. Debug File stops at breakpoints in it.
- The form that makes a Python environment proposes the Python a `runtime.txt` names (Heroku's file).
- A Python package of many designs for others (litex-boards) is no longer taken for one FPGA design that lacks its top module.
- **Rust for a board**: Run starts a program built for another machine as the project's `.cargo/config.toml` says, with `probe-rs` or another runner. A Rust target, `flip-link`, `probe-rs` or `espflash` that is not there is named with the command that gets it.
- When CMake looks for a library with a module of the project's own, as curl does for libpsl, the command that installs it names a package that exists.
- A JavaScript project for pnpm, yarn or bun needs nothing first: when the one it is for is not on the computer, "Install them" gets it too, for Candide alone.
- More of what a build lacks is named with the command that installs it: the X11 headers that GLFW and raylib ask for, autoconf and automake, what pkg-config looks for
  with a version. When a `configure`, Meson or CMake stops, the line above the output says why in its own words.
- A project whose `configure` was never run no longer says that `configure.ac` changed.
- Tests that lack Playwright's browsers, or the libraries these need, say so, with the command to read and run. A test file that failed before its first test is in the Problems.
- A test file that asks for an extra of the project in words of its own ("install Black with the 'd' extra") gets the packages of that extra offered.
- The Rust language server starts for a crate in a folder below the opened one. Before, it never did.
- The name of a group in the `pip install --group …` of a project's CI is no longer offered as a package of that name.
- **Several Rust crates side by side** (`embassy`, with none at the top): one line above the files, or "Build > Crate…", says which one is built, and cargo then runs in the folder of that crate, so its own `.cargo/config.toml` (`target`, `runner`) and its `rust-toolchain.toml` are used.
- A project whose board talks at an unusual speed opens: the 250000 of Marlin's 3D printers kept the window from appearing. The serial port opens at any
  speed a sketch or `platformio.ini` names, as the 74880 of an ESP8266.
- The boards of a PlatformIO project that keeps them in other files, named by `extra_configs`, are listed: 311 for Marlin.
- When `make` stops with a reason of its own, "arm-none-eabi-gcc not found" say, the Build panel shows it.
- A `requirements.txt` with what one works on the project with (it installs the project itself, or pytest) is offered beside its `pyproject.toml`, as in httpx.
- On a Mac, C, C++, Rust and Fortran programs are debugged with Apple's own debugger, which comes with Xcode and its command line tools: Candide looked for it on
  the PATH only, and took a gdb installed by Homebrew, which stops nowhere on an Apple processor.
- When none of the breakpoints is in the program that is debugged, the Run panel says so: it is mostly built without debug information.
- When a command that `meson.build` runs fails, the Build panel shows what it printed, which Meson keeps in its log, and offers the Python module it lacks.
- A CMake or Meson project with a `package.json`, a crate or a Go module inside, and no build folder yet, asks how to set it up: "Build" ran CMake in the
  project's own folder, and left `.cmake/` and `Testing/` there.
- "Run File" and "Debug File" serve a Streamlit page as `streamlit run` does, on this computer only; one line offers to open it in the browser.
- In a CMake or Meson project, Python scripts named as tests deep in its folders are not taken for the project's tests: googletest's own tests run, and not
  its helper scripts. A build without any test says so.
- C and C++ files find the headers of the project's `include` folders when nothing compiles them: in a library made only of headers, and before the build
  is set up.
- In a project that sets up pyright, the problems are those pyright reports, in the files it has checked: 3 in the largest file of attrs instead of 1,312.
- The line of a failure says what the linker says, or which program a script of the build or of the tests did not find, with the command that installs it;
  it names the key to the first error only when the output has one.
- When pnpm installs the packages of a project and holds back the install scripts of some, as esbuild's or sharp's, one line offers to allow them; before, the
  installation was said to have failed, and stopped there.
- A Python package written in C++ with pybind11 or nanobind is set up by CMake as it is: CMake finds what the project's Python environment has, and is told the
  name and version that scikit-build-core gives. Without an environment, one line offers to make it instead of naming a package of the system.
- When a package is only made for an older Python, as an old TensorFlow, Candide offers the environment with that Python; the Python that conda's
  `environment.yml` asks for is the one proposed.
- When the project is for a Python that is not on this computer, and uv may not get it unasked, as on Fedora, one line offers to download it.
- When a pinned package is compiled because it is not made for a Python as new as yours, as numpy 2.1.2 for 3.14, one line says so while it compiles, and
  offers the newest Python that has it ready. An old package whose `setup.py` uses `pkg_resources`, numpy, Cython or torch without asking for it, as
  pycocotools, is built all the same.
- What a build lacks is named more often with the command that installs it: a C header that Meson looks for, Cython, Vala, the library that a
  project's own `Find….cmake` looks for. A header that one of the project's submodules brings is said to be there, once it is fetched.
- What stops a build is named in more cases: a library that the build sets up itself, and at the right line; the compiler that xv6 needs; `latexmk`; and what is of
  ROS 2 is said to be, not looked for among the packages of the system.
- A folder that nothing builds, but whose folders below have a Makefile and sources, as a firmware beside its library, offers to open the one you choose.
- The tests of a JavaScript project are found also when it has no script called `test`, as what Vue's own tool makes (`test:unit`), or one that starts several
  things at once.
- The tests of a project that tells pytest to leave out its old kind of paths (`-p no:legacypath`), as Astropy does, run: Candide needed them.
- **The tests of Python projects side by side in one repository** (bodhi's `bodhi-client/` and `bodhi-server/`, copr's `python/` and `frontend/`, mock's) run: one Python cannot import two `tests` packages, so pytest runs once in each folder that has one, one after another, as one run in the Tests panel, with the names, the settings, the coverage and the failures of each.
- `make: flex: No such file or directory` is said as what it is: the program to install, with its command. So is the library that a Python package lacks when it is compiled.
- Seventy more libraries are known by their package in Debian, Fedora, Arch and Homebrew: libcap, ncurses, readline, ALSA, systemd, libelf, GMP, OpenCV…
- A script of `package.json` that fails because the packages are not installed yet says so.
- Files such as `test-requirements.txt` and `dev-requirements.txt` are offered for the Python environment, like `requirements-test.txt`.
- What the tests need is read from `test/requirements.txt` and `tests/requirements.txt` too, and a fixture that no test finds (`mocker`, `httpx_mock`, `benchmark`, `qtbot`…) offers the plugin of pytest that gives it.
- A CMake project in a folder below is set up from its own folder, as by hand: ESP-IDF took a folder of the repository named like a module of Python (`brotli`) for it.
- A project that asks for a newer `uv` than the one of the computer (pydantic) offers to get it, for Candide alone.
- Setting up a CMake project whose presets name its own toolchain file (STM32CubeMX's) begins with that preset: its code was compiled for the computer instead of the board. The presets of a project in a folder below are offered too.
- How full a build makes the board is counted in the memories the linker was given: a program in a flash outside of the chip, or with its variables in another RAM than the main one, was said to use 0.0 %.
- A command that needs a program that is not installed offers "Set Up Tools…" beside what it says.
- A project made by Raspberry Pi's extension for Visual Studio Code says that the Pico SDK is missing, where the extension is not installed.
- The Tests panel gives the words with which a `conftest.py` ends the tests ("Please install tmux"), and a Go build names the library it lacks wherever it said so.
- In a folder that is no git repository, as one unpacked from an archive, a build that lacks a library says which one: its line did not show.
- When the build script of a Rust crate stops a build, its own reason is shown, on its line when it is yours; `protoc`, `libclang` and `cmake`, which such
  scripts look for, are named with the command that installs them. Vite's own reason is shown too.
- Each failure of a Go project tested with Ginkgo is in Problems, at its own line and with its own reason; before, the suite was one failure.
- A program of the computer that reads the Pico SDK, as picotool, is given the one you have; without one, the command that gets it is offered.
- The reason a Go test failed with testify is shown ("Not equal: expected: 1 actual: 2") in place of "fail".
- A JavaScript project without a `build` script is built by its `compile` one, as the extensions of Visual Studio Code.
- **Projects of Keil µVision** (a `.uvprojx`, or the older `.uvproj`, which µVision makes on Windows for many boards of STM32 and GD32 chips): one click writes the CMake files that build them with GCC, with the linker script that the memories of the chip make, the startup file of the project in the words of GCC, the words of ARM's compiler that GCC lacks, and FreeRTOS's port for GCC when the project has it. They are built, loaded and debugged as any other project for a board.
- Candide answers several times faster while it reads a project in the background: a form that took 5 seconds to fill on a repository of 5,000 files takes half a second.
- "Set Up" pressed while the form still reads the project waits for it; of several folders, the choice comes up first.
- GCC's "sorry, unimplemented" and "internal compiler error" are errors in Problems.
- The set-up form begins with what a project cannot do without: the cross file of a Meson project that is only made for boards (libopencm3), and the CMake preset of one of
  several projects side by side, whose toolchain file is beside them.
- A build that stops on the empty folder of a git submodule says so, and no longer names a library to install.
- With Go 1.25 and later, the failures of Ginkgo's tests are shown at their line again: that version breaks the colours of what tests print.
- CMake and Meson projects three or four folders down, as the samples of a firmware, are found when none is nearer.
- When `pydub` fails with a recent Python for want of `pyaudioop`, Candide offers to install `audioop-lts`, which brings it.
- **Projects of Poetry 1**, whose needs are in `[tool.poetry]` and nowhere else, are set up as any other: its dependencies, extras and groups
  are installed, the Python it asks for is proposed, the indexes it names are used, and a project that is no package gets its environment too.
  A package that names its index is taken from that one alone. Its file stays Poetry's: `poetry add` writes it.
- A library that can be built for the Pico among others, as libwebsockets, is no longer taken for a Pico project.
- Tests that need `poetry`, `tox`, `nox`, `hatch`, `pre-commit` or `twine` name it, with the command that installs it.
- A project with a `uv.lock` whose groups are in Poetry's table only gets them too: uv alone refuses them.
- The tests of an Ansible collection run from wherever it was cloned; `ansible-core` and the other collections they need are named with the command
  that installs them.
- When Python stops Meson's set-up, the panel says why, and a compiler that `make` does not find is named with its place.
- The tests inside a project template's folders, as `{{cookiecutter.name}}`, are no longer run as the project's own, and a board's flash is no longer
  said to be fuller than it is when the program keeps something right after itself.
- The errors of webpack, esbuild, Vite, Rollup, Next.js, Babel and ESLint go to the Problems, each at its line, as those of a compiler.
- When npm, yarn or pnpm cannot install a project's packages, the line above the output says why.
- `prettier --check .` and the like no longer fail because of the files Candide keeps in the project's `.candide` folder.
- Tests of `node --test` are listed one by one also when the project's script sets NODE_OPTIONS itself; and when one package of several fails, its reason
  stays on the line above the output. The libraries that the browser or the Electron of the tests needs are named with their command.
- When a project's JavaScript packages could not be installed, Candide goes on offering to install them.
- A C project with a little Go or JavaScript in a folder below (crun) is built by its own Makefile, and a C library that Zephyr can use too (wolfSSL) from its top.
- A program that the tests start and that is not installed (`podman`, `git`, `make`…) is named with its command. A `conftest.py` written for a pytest before 9 is said so, and that pytest is offered.
- **Modules that only the system's own Python has** (`rpm`, `gi`, `dnf`, `selinux`, `libvirt`, `systemd`…): when the tests of a project on Fedora, Debian or Arch lack one, one line makes its environment again with `/usr/bin/python3`, which sees the packages of the system, or names the package of the system that brings it, with the command that installs it.
- The plugins that a project's pytest settings require (`required_plugins`) are offered when they are not installed and the project names them among its packages too.
- In a Python program translated with gettext, `_` is not said to be undefined.
- A failed JavaScript test is shown at a line of the project, not at one of the packages it uses.
- The tests of a project with vitest 1 or 2 run: they stopped at an option that only vitest 3 knows.
- Until a C or C++ project is set up, a file whose `config.h` is not there yet shows that one error, not the twenty that come of it.
- C and C++ files no longer keep their errors after a build that made the headers they lacked, as those of GLib.
- "Build" runs `configure` first also in projects that use gnulib, as crun, in those whose Makefile only reads what it writes, as FFmpeg, and in nginx, which has it in a folder. A Python project with a `package.json` for a formatter alone is no longer
  taken for a Node project.
- A folder that holds PlatformIO projects, and is none itself, says so in one line and opens the one you choose in its own window.
- A project that uses ty is not judged by another type checker.
- When the first set-up of a CMake or Meson project fails, "Build" shows the set-up form again. Before, it built the half-made folder and failed.
- **Projects of STM32CubeIDE** (a `.cproject`, with no Makefile nor CMake): one click writes the CMake files that build them, with the project's own sources, flags, definitions and linker script. They are built, loaded and debugged as any other project for a board. ST's own examples for the STM32F4 build this way.
- **An Arduino library's examples** are built and loaded against the library's own files: "Build > Sketch…" picks the one, and its board is kept outside the library.
- When pytest itself stops because of one file (a script that reads its arguments as it is imported), the message names the file and the line.
- What waits for a new Python environment (a cell, the tests) always goes on once it is made; sometimes it was forgotten.
- Large folders on a slow or busy disk: the window no longer waits while Candide looks for a Python project below the opened folder (tried on the Linux kernel).
- In a narrow window, the status bar cuts its longest texts first: the number of errors and the line stay whole.
- An old Python project that needs a module Python no longer has (`imp`, `distutils`, `cgi`…), or packages too old to be built with it, is offered an environment with the last Python that has it.
- The Python part of a library in another language is found: when the opened folder is no Python project and one folder below it is (`python/`, `crates/demo-py`), its
  environment, packages and pytest settings are the project's.
- Running one CMake test builds only the program it runs, not the whole project; also when `mpirun`, `valgrind` or a script starts it.
- A build that runs out of memory says so, and one click builds again with fewer files at once.
- In a container, "As the free memory allows" and the Monitor count the memory and the processors the container has, not the whole machine's.
- CMake with Makefiles no longer compiles every file at the same time: as many as there are processors.
- **A Python package built by Meson or CMake** shows its pytest tests beside those of the build. They run on what was just built, without installing the package; so does the Console, and a test you debug is built first.
- The names a Python package takes from its compiled module (`from ._core import *`) are no longer shown as unknown.
- Tests that all fail at one line for one reason, such as an import that is broken, are one line of Problems.
- The Python environment of a package that Meson or CMake builds has what builds it too, a generator of bindings say, so that the Meson and CMake panels can
  build it. A program that the build does not find is named with the command that installs it.
- A build that fails because a Python package is missing offers to install it, or to use the project's environment when CMake was set up with another Python.
- When a `meson.build` or `CMakeLists.txt` changes after the build was set up (you edited it, or pulled), one line offers to configure again. Until then C and C++ files may show old errors. A build does it too. A file that the build does not compile says so, when it has errors.
- **Meson and CMake panels.** The build folder in use and how it is set up are at the top. Programs come first in the targets, with buttons to
  build, run and debug, their source files, and the way to the line that makes them. Several options change at once, and those that
  differ from the project's defaults stand out. The libraries the build found are listed with their versions. New: clean, install,
  make a package, delete a build folder. A right click on a target lists what it uses and what uses it. Two build folders can be compared,
  one part of a project installed without the rest, CMake's package and workflow presets run, and a terminal opened with Meson's environment.
- **New build folder**: the form lists the project's own options, its cross, native or toolchain files and its presets. When it does not
  work, Candide says that the build could not be set up, no longer that it failed.
- **Trends** lists only the charts that fit the project: a project in Python has none of compile times or program sizes.
- Module map: a click on a link, or on a number of the matrix, lists how and where one module uses the other, each line one double click away. Agents can ask it too (`graph.uses`).
- Git submodules: one line offers to fetch those a clone left empty, and to update those a pull left behind.
- Firmware: what a board's compiler defines by itself (`_POSIX_THREADS` in one built for threads) is known to the editor, which showed errors without it.
- C and C++ headers are read with the command of a file that includes them. They no longer show errors, a missing file or a missing definition say, that no build has.
- Building a CMake project no longer starts the language servers again each time. They start again when the build changed how the files are compiled.
- Python files find the modules that the project's tests find: the folders the build puts on `PYTHONPATH` for them count.
- A module of the project that is used without its own `import` (`package.part`, loaded by another file) is no longer an error, unless the project uses a type checker.
- C and C++ files of a project built with GCC no longer show "Unknown argument" on their first line: options that only the project's own compiler knows are its business.
- Builds use the project's Python environment, as the Terminal panel does: Meson and CMake find the Python that has the project's packages. An older build
  folder keeps the Python it was made with until "Reconfigure"; for CMake, which would keep it even then, one line offers the switch.
- Tests that read what a program prints no longer fail in Candide only: it asked every program for colours, and now asks the tests' runner alone.
- "Run All Tests" leaves out the tests of the libraries kept in the project (`subprojects/`, `third_party/`…); one can still be run by its name.
- The colours of the languages, fetched when Candide starts the first time, come in a few seconds, and go on at the next start when the window was closed meanwhile:
  some languages could stay without any.
- In a Meson or CMake project whose build folder is not made yet, Candide offers to make it, and says that the errors shown until then may not be real.
- **A build that fails in an old library of the project** (one Meson downloads in `subprojects/`) says so, and "Update It and Build" takes the newest one,
  configures and builds again. A library changed in the Wraps tab is no longer forgotten by the next build: one line offers to configure again.
- **A cross compiler that is not there** is named in the Build panel, with a button that opens the machine file or toolchain file that says where it is, or
  the command that installs it when a package has it. In "New Build Folder…", a machine file chosen by mistake is taken out with its cross.
- **An option that the compiler refuses** is one problem, on the line of the build file that writes it, instead of a build that fails without a reason.
- Code for another machine (an ARM or SPARC processor, Windows from Linux) no longer shows its compiler's own headers as missing: clangd asks the compiler of the
  build folder where they are, in a folder you trust.
- A build folder that another version of Meson made is configured again by itself, with its options, then the build goes on.
- When Meson or CMake does not find a library, the Build panel names it and gives the command that installs it, with a button that types it in a terminal (Fedora,
  Debian and Ubuntu, Arch, Homebrew).
- The Trends tab opens on the first chart that has something to show, not on an empty page.
- **Python problems worth reading**: type errors are reported only in a project that sets up a type checker (pyright, mypy, ty…). In the others, code that works
  was full of them; now one sees the names that do not exist, the imports not found, the missing arguments and the forgotten `await`. Settings > "Report the type
  errors of every Python project" gives them all back.
- **The Variables panel** lists what a script's cells or a notebook have in memory, after each cell; a double click opens an array, a data frame or a list as a table with its plot.
- **PDF files** open in a tab: chapters, words to find, links, text to select and copy.
- **"Debug It"** beside a program that failed runs it again and stops where it fails, with its variables.
- **Show Value as Table**: while a program is paused, an array, a data frame, a list or a C++ vector opens in a tab with its plot, or as an image, and follows each step.
- A C++ program that aborts shows your line that led to it, not the inside of the C library, and says which signal it was and what it means.
- In the Debug panel the variables of the frame are open at the first stop, and what you open stays open from one stop to the next.
- Opening a very long array in the variables of a C++ program no longer hangs lldb, the debugger of a Mac: the first 2,000 values are listed.
- A table of many columns can be drawn as an image.
- **reStructuredText pages** (`.rst`) are shown beside their text, as Markdown ones are, with Sphinx's directives, roles and links between the
  pages.
- **Writing Markdown**: lists go on with Enter, links are completed with the files and headings of the project, an address pasted on words makes
  them a link, a pasted picture is saved beside the page (in LaTeX too), and "Format Document" aligns the tables.
- **CMake's language server** (neocmakelsp) works: it ended right after it started.
- **Compare With Clipboard**: what you copied against the selected lines or the whole file.
- **LaTeX papers have an outline** without texlab too.
- **Agents read data files**: what a table or a CDF, HDF5 or FITS file holds, and the answer to a question in SQL about a CSV, Parquet, SQLite or Excel file.
- **Databases and Excel files** (`.sqlite`, `.db`, `.duckdb`, `.xlsx`) open as tables, with a filter, a sort and a plot, as CSV files do.
- **LaTeX papers**: "Run File" makes the PDF and shows it beside the text. "Show in the PDF" goes from a line to its place, Ctrl+click in the PDF
  goes back to the line. Errors are in Problems.
- **Misspelt words**: "View > In the Editor > Misspelt Words" underlines them, "Quick Fix" corrects them, "Go > Misspelt Words of the Project" lists them all.
- **Document the Function** (Ctrl+K Ctrl+D) writes a documentation to fill in, with the parameters, the result and the exceptions, in the style the
  project has already: numpy, Google or Sphinx for Python, Doxygen or JSDoc for the others.
- **Snippets of your own**: select code, "Edit > Insert Snippet…", give it a name; type the name to have it back, with places to fill in.
- **"Run > My Commands…"** keeps commands of your own for a project, each a line for your shell, one click away.
- **Tests** run again each time you save a file, if you tick "Run on save" in the Tests panel: what ran last, one test or all.
- **"Go > Notes Left in the Code"** lists the TODO, FIXME and HACK notes of the project in the Search panel.
- **Test benches** in Verilog can use modules in VHDL.
- **Block diagram.** The logic inside a module as a schematic and its state machines as diagrams, with the names of the code, packages included. The system LiteX
  makes as a diagram: processor, memories and peripherals with their addresses. Without yosys, a button leads to what gets it.
- **Chip.** A box of the block diagram lights its cells on the chip, and a cell leads back to its box. The slowest path follows its real
  wires, a chosen cell shows the wires it drives, and a list says how much of the chip is taken.
  With several clocks, a path of each is offered, the nearest to its limit first, and those between clocks and to the pins.
  Nearly every cell leads to the code: logic whose line the synthesis forgot leads to that of the register it feeds.
  Each build says what it changed since the one before: cells by module, and the speed of the clock.
- **Builds.** "As the free memory allows" for the files compiled at once. The setting holds for a Python package that is compiled as its environment is made, too. A long build ends with the two files that took the most.
- **XML and SVG files** have an outline of their elements, and xmllint formats them.
- A right click on a diagram acts on what is under the pointer, not on what was chosen before.
- **A missing library is named with the command that installs it** when the compiler lacks its header or the linker the library itself, as when Meson or
  CMake looks for it. This goes for the static libraries that Meson asks for too.
- **Arduino, from the first minute.** The first build asks for the board. A missing library or compiler is named, and one click installs it and
  builds again. "Build > Arduino Library…" and "Arduino Examples…" list what there is. Completion stopped after the first change of a file: it does not any more.
- **PlatformIO projects.** A folder with a `platformio.ini` is built and loaded with `pio`: Ctrl+B builds, "Build > Board…" picks the environment, errors
  go to Problems, the board's messages show in the Board panel, and completion knows the framework after the first build. Its tests run on this computer too,
  in the chosen environment when its platform is `native`, else the first native one: "Run > Run All Tests", the Tests panel, or one test at the cursor.
- **FPGA, from the first minute.** A folder of Verilog or VHDL files is a project, without a `fpga.toml`. A mistake shows as the file is saved, once and
  in plain words: a missing `;` gave twelve errors at the first simulation. "Run > New Test Bench" writes a first one, and "Build > Board…" asks for the
  board and writes which pin is which port.
- **Libraries of VHDL.** `library maths; use maths.filters.all;` works without a word: the files of a folder `maths`, or those the code names so, are that library, for
  simulation, proofs, diagrams, bitstreams and the language server; `[libraries]` in `fpga.toml` says the rest. `std_logic_unsigned` and shared variables are
  accepted, a library that is not in the project no longer fills Problems with what follows from it, and up to 2,000 files need no `fpga.toml` (300 before).
  An entity GHDL does not find is one problem, not two, and what Vivado and Quartus write beside a project is left alone.
- **iCE40 boards.** The iCEBreaker, the iCEstick, the iCE40-HX8K board and the UPduino 3: "Build > Board…", a new project, the bitstream, the
  chip's picture. A file of pins the project already has is used as it is.
- **Verilog, SystemVerilog and VHDL as real languages.** Go to definition, uses, renaming across files, completion, errors as you type and what
  drives a wire, with slang-server and vhdl_ls. Files are formatted by verible or GHDL. Nothing to configure.
- **Test benches in Python with cocotb** run with F5 like the others, for Verilog and VHDL, without a Makefile: the failed line is marked, and the waves open at
  its time. The Tests panel shows them, the proofs and pytest's tests together.
- **Proofs.** "Run > Prove Assertions" looks for any way to break the `assert` lines of a Verilog, SystemVerilog or VHDL module, and shows the shortest one as
  waves. Nothing to write but the assertions; the `.sby` files a project has run as they are.
- **Language servers in one click**, for LaTeX and CMake too: Candide downloads them from their maker's releases, and checks them. The line that
  says one is missing has an "Install" button, and goes away once it is done.
- **What a board says, as curves.** When it writes numbers on its serial port, "Curves" in the Board panel draws them as they come. The serial port
  works on Windows too.
- **A console of the project's own Python.** The Console panel finds the project's packages and files, shows tables, plots and errors as a notebook does, and its
  variables are listed. The console that scripts Candide itself is now View > Panels > Candide Console.
- **Only the panels of use.** The console, the debugger and the symbol graph wait for a project in a language they are for; the Output and the Debug Console, until they have something to say.
- **Panels at the bottom** open higher, and making one higher does it for all of them. The Outline says when its language server is still reading.
- **Arduino.** The `.cpp` and `.h` files beside a sketch have completion and errors for its board too.
- **Several carets** are still there after a visit to another tab: only one was kept.
- **Animated PNG pictures** play in Markdown pages and picture tabs, as GIFs do.
- **Notebooks** show where each cell begins and ends: a frame, the number of its run in the margin, the code apart from its results. The chosen cell has a bar
  on its left and small buttons in its corner (run, move, add, delete). A double click edits a text; the "Edit" words beside each are gone.
- **Tooltips** of what comes while Candide runs (the Compare box of the assembly tab, the buttons of a notebook) show: they never did.
- **Quitting** while a page's diagram was being drawn could end in a crash report.
- **Empty lists** say why: no change in the Git pane, no wrap, nothing downloaded by CMake, nothing in the outline; "Nothing matches" when a filter hides every row.
- **Diagrams** can be read while their boxes are not checked, or when no language server answers: they were veiled. Such a box says "unchecked".
- **Building with make, Go or Node saves the files being edited first**, as with the others: the build used what was on the disk.
- **Set Up Tools** no longer shows, for an instant, a list from before its last look.
- **After Homebrew updates Python**, what Candide installed for itself (language servers, debuggers, the spelling checker) starts again: it is offered,
  installed anew in one click, and the next update no longer breaks it. It ended in "No such file or directory: …/candide/tools/bin/python".
- **A design in Python gets its board** by "Build > Board…" too: Candide writes the `board.py` that describes it. It offered a list, then refused any choice.
- **The Files panel** opens on the file being edited: folded in its side bar, it stopped one line below it.
- **Choice boxes** are as wide as their longest choice, so that "As many as the machine can" is read whole in the settings.
- **GitHub.** The panel offers only what works while `gh` is missing or not logged in.
- **Language servers** installed by hand while a file is open start at its next save.
- **A project opens faster**: 2.6 s where it took 3.7, for one of 39,000 files. PRISM watches the files now, without the build folders: what a build writes costs nothing,
  and starting to watch no longer stops the window. The language servers of the files that were open start after the window.
- **Names in notebooks** have the colours of what they are, and the types and argument names of View > In the Editor > Types and Argument Names, as in a file.
- **Unsaved edits survive a crash**, of Candide or of the machine. They are kept every two seconds, on your computer and outside the project, and are back
  in their tabs the next time, still unsaved. When the file changed meanwhile, one line asks first. The open tabs come back too.
- **Emoji** have their own colours; flags, families and skin tones are one picture.
- **Copy GitHub Link**, on a right click in a file: the address of the selected lines, for a message to a colleague.
- **Shorter menus**: what goes together is in a submenu (Refactor, Lines, Selection, Profile, Breakpoint, Panels, In the Editor…), and what is shown in the editor is ticked. A Git menu has the branches, the
  commit of a line and the reviews; "Find in Files" is in Edit, "Go to File" in Go. The keys are the same.
- **Edit > Lines**: Sort Lines, Join Lines, Upper Case, Lower Case. The status bar counts what is selected.
