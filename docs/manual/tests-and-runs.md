# Tests, runs, profiles and trends

## Tests

A project with pytest files has a Tests panel; so has one of Meson, CMake, Make, Cargo, Go or Node, with the tests of its build. "Run all" runs them with the project's own Python
(its virtualenv, else the one Candide runs on, which needs pytest); results show while they come.
A Meson or CMake project that says how its pytest runs (`[tool.pytest.ini_options]`, `pytest.ini`) shows both kinds, unless the build runs pytest itself.
Its Python tests import the modules the build just made: the project is built before they run, and is not to be installed.
In a Cargo, Go, Node or Make project, pytest runs when the project is a Python one too, or has test files at its top or in `tests/`: not for a helper script's.
Files named `tests.py` or `*_tests.py` hold the project's tests too, as many a Django application writes them: the panel offers them, one click runs them.
The tests of an Ansible collection import it as `ansible_collections.NAMESPACE.NAME`: in a project with a `galaxy.yml`, they do so from
wherever you cloned it, and nothing is written in the project. Other collections are taken from where `ansible-galaxy` installs them; one that is
missing is named, with its command when the project's `galaxy.yml` or `requirements.yml` names it.

A Django project's tests run with pytest-django, which Candide offers to install when it is missing, and with the settings module that its `manage.py` names.
"Find" lists the tests without running them. The arrow on a row runs a file, a class or one test;
a double-click goes to the line that failed; a right-click debugs it. "Run > Run Test at Cursor"
(Ctrl+Alt+T) runs the one you are writing. The failures are in the Problems panel too, and agents
have the same commands (`tests.run`, `tests.run_failed`, `tests.list`, `debug.test`).

Repositories that hold several Python projects side by side, each with a `tests` package of its own (bodhi's `bodhi-client/`
and `bodhi-server/`, copr's `python/` and `frontend/`, mock's), have their tests run once in each of those folders, one after
another, as one run: one line in the Run panel, one answer, one Stop. The names of the tests are those of the opened folder
(`bodhi-client/tests/test_base.py::test_one`), and each folder reads its own pytest settings. A project whose tests one Python
can import runs as before, with the same command.

Of a Makefile, the tests are what `make check` or `make test` runs. Once run, each test that the output names has its row: those of automake, Unity, Check,
CMocka, GoogleTest and TAP.

A test of Meson or CMake is a whole program: each check that failed in it has its line in Problems, as Catch2, doctest, GoogleTest, Qt Test and
others print it. Candide also reads what Catch2 and doctest write to a file (`args : ['-r', 'xml', '-o', 'x.xml']`, or `junit`) instead of the terminal.
Its tests are listed by suite (Meson) or by label (CMake), when that tells them apart; the arrow of a suite runs all of it. A test of several is under the first.
In a folder you trust, builds and their tests use the project's Python environment, as the Terminal panel does.

A build may leave the project's own tests out, by an option of theirs that is off, or because what they need is not installed: after "Run all", one line names the
option and offers to turn it on.

A test that fails now and then: right-click it, "Run Until It Fails". It runs up to 100 times, one after another, and stops at the first failure, whose
output is kept; the status bar says at which run. This works for pytest, Meson and CMake, for one test, a file or a suite. Agents have it as `repeat`.
In a Meson project, a test stopped for being too slow also offers "Run Without Its Time Limit".

A test that failed also says which commit broke it: right-click it, "Find the Commit That Broke It". Candide runs that test on the
commits before, in a copy of the repository made elsewhere, and one line above the files offers to show the commit that broke it, in the
Git panel. A pytest test is the one written now; a test of Meson or CMake is the one that each commit has, built in a folder of its
own with the options you chose for your build folder, so the first commit takes as long as a whole build. A test of Cargo or Go is the
one that each commit has too, run by `cargo test`, with the profile and the features of your build folder, or by `go test`; what they
compiled is kept from one commit to the next. A test of Node's too, run by vitest, jest, mocha or `node --test` in the copy, with the packages
you installed today linked there; a package of the project's own workspace is the one that commit has. An example of Rust's documentation cannot be tried: it is named by its line, which moves. Your files, your branch and your `.git` are not touched. It needs a folder you trust, for older commits run their
code. The Tests console has a line for each commit tried; what you run meanwhile goes on, and Stop ends the search. Agents have it as
`tests.find_breaking_commit`.

Tick "Run on save" and what ran last (all the tests, a file, one test, those that failed) runs again each time you save a file, until
you take the tick away or close Candide. A page of text does not count.

Tick "Coverage" to also see which lines the tests ran (the project's Python needs pytest-cov). The
line numbers turn green for the lines run and red, with a stripe, for those no test ran. They show
the last run: run one test and you see what it alone covers. A line you edit loses its colour, and
a file changed since shows none. The Trends tab has the total over time and the files with
the most lines no test ran.

The same box counts the lines of Go, of Rust and of JavaScript. Go needs nothing more. Rust needs cargo-llvm-cov, which "File > Set Up Tools"
offers; it builds in a folder of its own, so the first run is long. For JavaScript, vitest needs `@vitest/coverage-v8` in the project; jest
and `node --test` need nothing, and mocha tells nothing of the lines its tests ran. When something is missing the tests run all the same, and the status bar says what.

For C and C++, set the Meson option `b_coverage` to true (Meson panel, Options, then Apply): "Run > Run All Tests" then
colours the lines the same way. It reads the counters with the compiler's own gcov (llvm-cov for
clang), and forgets those of the runs before.

Once the tests are listed, a saved test file is looked at again by itself, in a folder you trust.

## Memory errors, leaks and data races

"Run > Find Memory Errors…" is for C and C++ programs that Meson or CMake builds, for Go projects, whose own detector of races looks, and
for Rust projects, which run in Miri. For C and C++ it asks what to watch:

- **All tests, for memory errors.** They are built once more with the compiler's checks (AddressSanitizer and UndefinedBehaviorSanitizer), in
  a folder of their own, `build-memory`, with the options and compilers of your build folder. Memory used after it was freed, access outside a
  block, leaks, numbers that overflow: each is a problem on the line of your code, and the arrow beside it opens where the memory was
  freed and where it was asked for.
- **All tests, for data races** between threads (ThreadSanitizer), in `build-threads`.
- **One program under valgrind**, when it is installed ("File > Set Up Tools" says how). Nothing is built again, but the program runs about twenty times slower.
  It also finds values that were never set. One test alone: right-click it in the Tests panel, "Find Memory Errors".

In a Go project it runs all the tests with go's own detector (`go test -race`), which finds data races between goroutines. Each race is a problem
on the line of your code, and the arrow beside it says what the other goroutine did and where each of them was started. It needs a C compiler:
"File > Set Up Tools" says how to get one.

In a Rust project it runs all the tests in Miri, Rust's interpreter, which finds undefined behaviour and data races between threads. Such a test
fails on your line, with where the memory was allocated, freed or used before. Once every test passes it also says which memory was never freed.
Miri stops the whole run at the first thing it finds, so Candide runs the tests again without those that have a result. A test that it
cannot run, as one that calls a function of a C library, is skipped. Only a nightly toolchain has Miri: "File > Set Up Tools…"
installs it. It is slow, and its times do not count in Trends.

The new folder becomes the active one: "Build", "Run" and "Debug" use it too until you go back, which one line offers. A program that you run or
a test that fails there says its errors in Problems in the same way, and so does any build folder of yours made with `b_sanitize` or `-fsanitize`.
What you set yourself in `ASAN_OPTIONS`, `UBSAN_OPTIONS` or `TSAN_OPTIONS` is respected. Windows' compiler has only the first of these checks.

## Likely mistakes

"Build > Check the Code" asks Cargo's clippy, `go vet` or, for a project that Meson or CMake builds, clang-tidy. That one takes seconds for each file, so Candide asks which:
those changed since the last commit, the open one, or the whole project, several at once. What it finds is in Problems and stays there until the
file is checked again. The project's `.clang-tidy` says what to look for. Without one Candide looks for likely mistakes and slow code,
and leaves out matters of taste. A file that uses what only GCC has may not be read whole; the status bar says for how many. "File > Set Up Tools" installs clang-tidy.
Most of what it finds comes with the change clang-tidy itself proposes: Quick Fix at the caret, or a right click on its row in Problems, makes it, and so does
"Fix all 200 of performance-unnecessary-value-param" for the same mistake everywhere in the project. A line you changed since the check is left alone; the status bar says how many.
Build afterwards: clang-tidy is now and then wrong itself, for example when it writes `std::cmp_equal` without the `#include` it needs.

## Errors in templates

An error inside a library's template is shown on the line of your code that uses it, `std::sort(all.begin(), all.end())` for example, and once however many times
the compiler says it. The arrow beside it in Problems opens what the compiler noted: first why, such as "no match for operator<", then the way from
your line to the library's, then the candidates. A click on one goes there.

When a program does not link, each missing function is in Problems once, at the first line that uses it, with the other uses. When a file of the project defines
it, the message names that file: it is not among the sources of the program, or it is C that C++ was not told of. A variable defined twice, a library
that is not there and a firmware too large for its chip are said in the same way.

## Running with arguments

A Python file that imports from its own package (`from . import main`) runs, is debugged and is profiled as a part of it, as `python -m package.file` does: Python refuses
such imports in a file run by its path.

"Run > Run Options…" says how the shown file, or a target of the build, runs: its arguments (as in a shell; under the form, each one as
the program gets it), its variables (`LOG=debug`), its folder, and whether it runs, is debugged and profiled in the Terminal panel, for a program that asks for
something to be typed. `{file}` stands for the shown file, `{project}` for the project's folder, and what a program ran with before is in a list.
It is kept for each program in `.candide/run_options.json`, follows a file that is renamed, and Run, Debug and
Profile all use it. Agents read it with `run.options`, and change it with `run.set_options` once you agree.

## Your own commands

"Run > My Commands…" keeps what you would type again and again in a terminal: build the manual, start a server, copy to another machine.
Give it a name, the line as in your shell, and a folder if it is not the project's. From then on it is in that list and in the command
palette, with what it runs. Its lines go to the Run panel, or it runs in the Terminal panel when it asks for something. "Run Again" and "Stop" work
as for a program. `{file}` stands for the shown file and `{project}` for the project's folder; a script it starts finds them in `CANDIDE_FILE` and `CANDIDE_PROJECT`. In a line for another shell, write the variable, in single quotes: `sh -c 'cat "$CANDIDE_FILE"'`. The project's Python environment is active.

A right click in the list changes or removes a command. They are kept in `.candide/commands.json`, and run only in a folder you trust. Agents
see them with `run.own_commands` and run one with `run.own`, once you agree.

## Profiles

"Run > Profile > Profile File" runs the shown Python file as "Run File" does, in the project's Python, with nothing to install. Its time is the
clock's: a function that waits (a download, a sleep, another thread) counts too. "Stop" ends the program and shows what it did until then;
"Run Again" measures again. The Python processes it starts (`multiprocessing`, `subprocess`) are measured too, together under one name beside its threads.

"Profile Cell", in the Cells menu, runs the chosen cell in its kernel, with what the others left there, and shows the same for it. "Profile", in the right-click menu of the Tests panel, does it for one pytest test, or a file of them; what pytest itself does is one box. For a
test of Meson, CMake, Cargo or Go it uses `perf`, as below; "Debug", beside it, builds and debugs that test's program with its arguments, folder and environment.

"Run > Profile > Profile a Running Program…" looks for ten seconds into one that runs already, and leaves it running: with `perf`, or from inside for a
program in Python 3.14 or later.

"Run > Profile > Profile Target…" builds a C, C++, Fortran or Rust program, runs it and measures it with Linux's `perf`, which "File > Set Up Tools" lists. Its time is
the processor's: waiting does not count. A build with debug symbols (`buildtype=debugoptimized`, `RelWithDebInfo`) gives the best names.
Some systems do not let programs be measured; Candide then says the command an administrator can run, and never runs it.

"By thread", above the table, lists the threads of a program measured with `perf` instead: how long each ran, how long it waited, and what it waited for most; a lock and a
condition look alike there. "No processor" is the time it was ready to run while every processor was taken.

In the Profile tab each box is a function, as wide as the time it took, above those it called; a click on one goes in and names it under the graph;
"Open its code" there goes to it. The table under it has the same functions, with a filter; a double-click opens the code. For C and C++ the language server says where a function
is, so one of the project's C++ files must have been opened. "Ask an agent…" hands over the hottest functions and lines, and the threads.

"By line", above the table, lists the lines of the project instead, the slowest first. While the Profile tab is there, the files shown have the share of each line left of
its number (in the place of who wrote it); a click on one goes to the list. A line counts with what it calls outside the project: `std::sort`, NumPy, a sleep. This also tells the
functions apart that the compiler put inside others, which the graph shows as one. A compiled program needs its debug symbols (`-g`), and perf 6.4 or later.

For a compiled program one line under the title says what the processor counted: the instructions it did in a cycle (less than 1 often means that it waits for the memory), the
branches it guessed wrong, and the cache misses. Most virtual machines do not count them. The title of a second profile of the same thing says how much less or more it took than
the one before.

"Run > Profile > Profile Compile Time" compiles the shown C or C++ file with clang, by the project's own command, and shows where the compiler's time
goes: each header it reads, each template it makes. GCC cannot say it: a GCC project is timed with clang when that is installed.

"Run > Profile > What Fills a Program…" shows the bytes of a program in the same tab: its sections, and in each one the code by folder, file and function,
the constants and the variables. For a microcontroller this is what fills the flash (`.text`, `.rodata`, `.data`) and the RAM (`.data`, `.bss`, a heap or a
stack that the linker script keeps). A double click on a function goes to its code. It reads ELF programs, which are those of Linux and of
microcontrollers. Trends keeps the sizes from one build to the next.

"Run > Profile > Stack of a Program…" says how deep the stack goes, to choose the size of a task's stack: the project's files are compiled again, aside and with
the project's own commands, for the compiler to say what each function takes and what it calls. A box is as wide as the stack from there down, and the
table has every function, with its own bytes ("Own") and those with its deepest calls ("Total"). A "+" means at least that much: it calls
through a pointer, a library that is not compiled here, or itself. An interrupt adds its own on top. With clang, or GCC before 10, each function is counted alone,
for they do not say what calls what. Agents use `run.sizes`, `meson.stack`, `cmake.stack` and `make.stack`, once you agree, and read `run.hottest`.

Recordings in Chrome's trace format (a `.json`) open as profiles too: what PRISM's `prism-trace`, clang's `-ftime-trace` and viztracer
write; "When each step ran" shows them along time, a row for each level. A `.folded` or `.collapsed` file opens as a profile from the Files panel: what `py-spy record --format raw` and the stackcollapse scripts
write. The last ten profiles are kept in `.candide/profiles`. Agents measure with `run.profile_file` and `run.profile_target`, once you agree,
and read `run.hottest`.

## Is it faster?

"Run > Profile > Time It…" runs the shown file again and again, or a program of the build that you pick, and says in the Time tab how long it takes: the middle one of
all runs. The table has the time before beside it, and what changed: "1.8× faster", "3% slower", or "about the same" when chance could make it, or it is less than 5%:
a computer is that much faster or slower from one minute to the next. So: time it,
change the code, "Time Again". Each time is kept in `.candide` with its commit, and "Compared with" chooses another one, such as that of the commit you started from.

A program made with a benchmark library has a line for each of its benchmarks: Google Benchmark, nanobench, Criterion, Rust's own and Go's. An interpreter or a
program that starts slowly hides a small difference: time what does the work many times, in a benchmark. Close what keeps the machine busy first.

An agent has it as `run.time` and `run.timings`, once you agree.

## The window of a PRISM program

"Run > Show Its Window…" shows, beside the code, the window of a program made with [PRISM](https://prism-gui.readthedocs.io): the Python file that is shown when it
imports `prism`, else a program of the build, which you pick. Candide builds it and runs it without opening anything; PRISM draws the window aside, writes its
picture once nothing moves in it, and ends. The arguments, variables and folder of "Run > Run Options…" count.

Tick "Widgets", beside the title, and a tree of the widgets stands at the left of the picture: each has a row, under the widget that holds it, with the last
part of its name and its size. The widget of the selected row is outlined in the picture. A double click on a row goes to its code, as a click in the picture does: a widget hidden under others has a row too.

It is drawn again each time you save a file of the project, as long as the tab is open and "After each save" is ticked. When the program no longer builds or starts, the
tab says why over the last picture there was. Two lists beside the title draw it at another size, as a narrow window, and with PRISM's light or dark theme (prism-gui
0.1.18 or later); the program itself is not changed. The item is in the menu when the project or the shown file uses PRISM.

Rest the pointer on a widget of the picture: it is outlined, with its name in the code (`Lab::rate`, `Lab.rate`). Click it: the line that makes it. In a C++ program
the names come from reflection (GCC 16 with `-freflection`, which PRISM's build turns on by itself).

An agent can look at the interface it writes: `run.window_picture` gives it the picture and the place of each widget in it, once you agree. What an agent writes is not run by itself: the
window is drawn again when *you* save.

## Trends

Candide keeps the result of each build and of each test run in `.candide/facts.duckdb`. The command
`facts.snapshot` keeps the current problems too. "View > Trends" opens on the first chart that has something; double-click a row
to follow one test or one file over time.

The list has the charts that fit the project: those of compile times and program sizes come with a build system that compiles.

"Compile time per file" is a bar for each file, the slowest first; "Steps of the last build" shows what ninja ran and when, a row
for each job at once: what the others waited for stands alone at the end. A click opens the file.

Warnings are counted on full builds only: a build of the changed files does not repeat the others'.

In a git repository you trust, "Hot spots" lists the files that changed often in the last year and have problems now: where a
clean-up pays most. "TODO, FIXME and HACK notes" lists the notes (as "Go > Notes Left in the Code" does in the Search panel), a double-click opens the line, and "Notes over time"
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
`diagnostic_history`, `file_churn`, `hot_spots`, `notes`, `function_sizes` and `usage_history` are easier views on them. From the Candide Console (View > Panels) or an agent:
`run("trends.plot", sql="...")`.
