# Tests, profiles and trends

## Tests

Run the project's tests, and go to the line that failed.

![The Tests panel beside a test file: nine tests passed, and "test_december_is_in_winter" failed](../pictures/tests-failed.png)

1. Open the Tests panel, on the right.
2. Press "Run all", or Ctrl+T. Results show while they come.
3. Double-click a test that failed: the editor goes to the line.
4. Correct it, then press "Run failed".

Python tests run with the project's own Python (its virtualenv, else the one Candide runs on, which needs pytest).

### Which projects have the panel

A project with pytest files has a Tests panel. So has a project of Meson, CMake, Make, Cargo, Go or Node, with the tests of its build.

### Running one test

"Find" lists the tests without running them. The arrow on a row runs a file, a class or one test; a double-click goes to the line that
failed; a right-click debugs it. "Run > Run Test at Cursor" (Ctrl+Alt+T) runs the one you are writing. The failures are in the Problems
panel too.

### Python tests in a built project

A Meson or CMake project that says how its pytest runs (`[tool.pytest.ini_options]`, `pytest.ini`) shows both kinds, unless the build runs
pytest itself. Its Python tests import the modules the build just made: the project is built before they run, and is not to be installed.

### pytest in a Cargo, Go, Node or Make project

In a Cargo, Go, Node or Make project, pytest runs when the project is a Python one too. It also runs when the project has test files at its
top or in `tests/`: not for a helper script's.

### Django and files named `tests.py`

Files named `tests.py` or `*_tests.py` hold the project's tests too, as many a Django application writes them: the panel offers them, one
click runs them. A Django project's tests run with pytest-django, which Candide offers to install when it is missing, and with the settings
module that its `manage.py` names.

### Ansible collections

The tests of an Ansible collection import it as `ansible_collections.NAMESPACE.NAME`: in a project with a `galaxy.yml`, they import it from
wherever you cloned it, and nothing is written in the project. Other collections are taken from where `ansible-galaxy` installs them; one
that is missing is named, with its command when the project's `galaxy.yml` or `requirements.yml` names it.

### Several Python projects in one repository

A repository that holds several Python projects side by side, each with a `tests` package of its own (bodhi's `bodhi-client/` and
`bodhi-server/`, copr's `python/` and `frontend/`, mock's), runs the tests once in each of those folders. They run one after another, as one
run: one line in the Run panel, one answer, one Stop.

The names of the tests are those of the opened folder (`bodhi-client/tests/test_base.py::test_one`), and each folder reads its own pytest
settings. A project whose tests one Python can import runs as before, with the same command.

### Makefile tests

Of a Makefile, the tests are what `make check` or `make test` runs. Once run, each test that the output names has its row: those of
automake, Unity, Check, CMocka, GoogleTest and TAP.

### Meson and CMake tests

A test of Meson or CMake is a whole program: each check that failed in it has its line in Problems, as Catch2, doctest, GoogleTest, Qt Test
and others print it. Candide also reads what Catch2 and doctest write to a file (`args : ['-r', 'xml', '-o', 'x.xml']`, or `junit`) instead
of the terminal.

Its tests are listed by suite (Meson) or by label (CMake), when that tells them apart; the arrow of a suite runs all of it. A test of
several is under the first.

### Trusted folders

In a folder you trust, builds and their tests use the project's Python environment, as the Terminal panel does. Once the tests are listed,
a saved test file is looked at again by itself, in a folder you trust.

### Tests a build leaves out

A build may leave the project's own tests out, by an option of theirs that is off, or because what they need is not installed: after "Run
all", one line names the option and offers to turn it on. "Run > Run All Tests" leaves out the tests of the libraries kept in the project
(`subprojects/`, `third_party/`…); one can still be run by its name.

### A test that fails now and then

A test that fails now and then: right-click it, "Run Until It Fails". It runs up to 100 times, one after another, and stops at the first
failure, whose output is kept; the status bar says at which run. This works for pytest, Meson and CMake, for one test, a file or a suite.
In a Meson project, a test stopped for being too slow also offers "Run Without Its Time Limit".

### Which commit broke it

A test that failed also says which commit broke it: right-click it, "Find the Commit That Broke It". Candide runs that test on the commits
before, in a copy of the repository made elsewhere, and one line above the files offers to show the commit that broke it, in the Git panel.

- **pytest**: the test is the one written now.
- **Meson or CMake**: the test is the one that each commit has, built in a folder of its own with the options you chose for your build
  folder, so the first commit takes as long as a whole build.
- **Cargo or Go**: the test is the one that each commit has too, run by `cargo test`, with the profile and the features of your build
  folder, or by `go test`; what they compiled is kept from one commit to the next.
- **Node**: the test is the one that each commit has, run by vitest, jest, mocha or `node --test` in the copy, with the packages you
  installed today linked there; a package of the project's own workspace is the one that commit has.
- **Rust's documentation examples**: an example cannot be tried: it is named by its line, which moves.

The Tests console has a line for each commit tried; what you run meanwhile goes on, and Stop ends the search. Your files, your branch and
your `.git` are not touched. It needs a folder you trust, for older commits run their code.

### Run on save

Tick "Run on save" and what ran last (all the tests, a file, one test, those that failed) runs again each time you save a file, until you
take the tick away or close Candide. A page of text does not count.

### Coverage

See which lines no test ran.

![The same project with Coverage ticked: the line numbers are green where a test ran the line, and red with a stripe where none did](../pictures/tests-coverage.png)

Tick "Coverage" in the Tests panel, then run the tests (the project's Python needs pytest-cov). The line numbers turn green for the lines run
and red, with a stripe, for those no test ran.

They show the last run: run one test and you see what it alone covers. A line you edit loses its colour, and a file changed since shows
none. The Trends tab has the total over time and the files with the most lines no test ran.

### Coverage of Go, Rust and JavaScript

The same box counts the lines of Go, of Rust and of JavaScript.

- **Go**: needs nothing more.
- **Rust**: needs cargo-llvm-cov, which "File > Set Up Tools" offers; it builds in a folder of its own, so the first run is long.
- **JavaScript**: vitest needs `@vitest/coverage-v8` in the project; jest and `node --test` need nothing, and mocha tells nothing of the
  lines its tests ran.

When something is missing the tests run all the same, and the status bar says what.

### Coverage of C and C++

For C and C++, set the Meson option `b_coverage` to true (Meson panel, Options, then Apply): "Run > Run All Tests" then colours the lines
the same way. It reads the counters with the compiler's own gcov (llvm-cov for clang), and forgets those of the runs before.

Agents: `tests.run`, `tests.run_failed`, `tests.list`, `debug.test` (the panel's commands), `repeat`, `tests.find_breaking_commit`.

## Is it faster?

You time your code with "Run > Profile > Time It…". It runs the shown file again and again, or a program of the build that you pick, and
says in the Time tab how long it takes: the middle one of all runs.

### What the table says

The table has the time before beside it, and what changed: "1.8× faster", "3% slower", or "about the same" when chance could make it, or it
is less than 5%: a computer is that much faster or slower from one minute to the next.

So: time it, change the code, "Time Again". Each time is kept in `.candide` with its commit, and "Compared with" chooses another one, such
as that of the commit you started from.

### Benchmark libraries

A program made with a benchmark library has a line for each of its benchmarks. They are Google Benchmark, nanobench, Criterion, Rust's own
and Go's.

### What hides a difference

An interpreter or a program that starts slowly hides a small difference: time what does the work many times, in a benchmark. Close what
keeps the machine busy first.

Agents: `run.time` and `run.timings`, once you agree.

## Profiles

See which functions take the time.

![The Profile tab: each function is a bar as wide as the time it took, and the table below says that "_mean" took 82 % of it](../pictures/profile-flame.png)

1. For the shown Python file, choose "Run > Profile > Profile File". For a compiled program, "Run > Profile > Profile Target…".
2. Wait for the program to end, or press "Stop".
3. Look for the widest bars. A bar lies under the function that called it.
4. Double-click a row of the table to open its code.

### A Python file

"Run > Profile > Profile File" runs the shown Python file as "Run File" does, in the project's Python, with nothing to install. Its time is
the clock's: a function that waits (a download, a sleep, another thread) counts too.

"Stop" ends the program and shows what it did until then; "Run Again" measures again. The Python processes it starts (`multiprocessing`,
`subprocess`) are measured too, together under one name beside its threads.

### A cell or a test

"Profile Cell", in the Cells menu, runs the chosen cell in its kernel, with what the others left there. It shows the same for it.

"Profile", in the right-click menu of the Tests panel, does it for one pytest test, or a file of them; what pytest itself does is one box.
For a test of Meson, CMake, Cargo or Go it uses `perf`, as below; "Debug", beside it, builds and debugs that test's program with its
arguments, folder and environment.

### A program that runs already

"Run > Profile > Profile a Running Program…" looks for ten seconds into one that runs already, and leaves it running. It uses `perf`, or
works from inside for a program in Python 3.14 or later.

### A compiled program

"Run > Profile > Profile Target…" builds a C, C++, Fortran or Rust program, runs it and measures it with Linux's `perf`, which "File > Set
Up Tools" lists. Its time is the processor's: waiting does not count. A build with debug symbols (`buildtype=debugoptimized`,
`RelWithDebInfo`) gives the best names. Some systems do not let programs be measured; Candide then says the command an administrator can
run, and never runs it.

### Threads

"By thread", above the table, lists the threads of a program measured with `perf` instead: how long each ran, how long it waited, and what
it waited for most; a lock and a condition look alike there. "No processor" is the time it was ready to run while every processor was
taken.

### The graph and the table

In the Profile tab each box is a function, as wide as the time it took, above those it called; a click on one goes in and names it under
the graph; "Open its code" there goes to it. The table under it has the same functions, with a filter; a double-click opens the code.

For C and C++ the language server says where a function is, so one of the project's C++ files must have been opened. "Ask an agent…"
hands over the hottest functions and lines, and the threads.

### Lines

"By line", above the table, lists the lines of the project instead, the slowest first. While the Profile tab is there, the files shown
have the share of each line left of its number (in the place of who wrote it); a click on one goes to the list.

A line counts with what it calls outside the project: `std::sort`, NumPy, a sleep. This also tells the functions apart that the compiler
put inside others, which the graph shows as one. A compiled program needs its debug symbols (`-g`), and perf 6.4 or later.

### What the processor counted

For a compiled program one line under the title says what the processor counted: the instructions it did in a cycle (less than 1 often
means that it waits for the memory), the branches it guessed wrong, and the cache misses. Most virtual machines do not count them. The
title of a second profile of the same thing says how much less or more it took than the one before.

### Compile time

"Run > Profile > Profile Compile Time" compiles the shown C or C++ file with clang, by the project's own command, and shows where the
compiler's time goes: each header it reads, each template it makes. GCC cannot say it: a GCC project is timed with clang when that is
installed.

### What fills a program

"Run > Profile > What Fills a Program…" shows the bytes of a program in the same tab. Its sections hold the code by folder, file and
function, the constants and the variables.

For a microcontroller this is what fills the flash (`.text`, `.rodata`, `.data`) and the RAM (`.data`, `.bss`, a heap or a stack that the
linker script keeps). A double click on a function goes to its code.

It reads ELF programs, which are those of Linux and of microcontrollers. Trends keeps the sizes from one build to the next.

### How deep the stack goes

"Run > Profile > Stack of a Program…" says how deep the stack goes, to choose the size of a task's stack. The project's files are compiled
again, aside and with the project's own commands, for the compiler to say what each function takes and what it calls.

A box is as wide as the stack from there down, and the table has every function, with its own bytes ("Own") and those with its deepest
calls ("Total"). A "+" means at least that much: it calls through a pointer, a library that is not compiled here, or itself. An interrupt
adds its own on top. With clang, or GCC before 10, each function is counted alone, for they do not say what calls what.

### Recordings and kept profiles

Recordings in Chrome's trace format (a `.json`) open as profiles too: what PRISM's `prism-trace`, clang's `-ftime-trace` and viztracer
write. "When each step ran" shows them along time, a row for each level.

A `.folded` or `.collapsed` file opens as a profile from the Files panel: what `py-spy record --format raw` and the stackcollapse scripts
write. The last ten profiles are kept in `.candide/profiles`.

Agents: `run.sizes`, `meson.stack`, `cmake.stack`, `make.stack`, `run.profile_file` and `run.profile_target`, once you agree; they read `run.hottest`.

## Monitor

The Monitor panel shows what each program started here uses, with its children: builds, tests, runs, agents, language servers. Curves of
the last hour, peaks, disk use, and Stop; the peaks of the days before are in the Trends tab. Memory that several processes share is split
between them on Linux; elsewhere it counts in each.

### Alerts

You get a notification when one takes half of the machine's memory, or keeps a core busy for 30 minutes. They are `memory_alert_percent`
and `cpu_alert_minutes` in the settings file.

Agents: they can read all of it.

## Trends

See how long builds and tests take, and how that changes.

![The Trends tab: the steps of the last build along the time, in rows for what ran at once; the links of the four programs took the longest](../pictures/trends.png)

1. Build the project or run its tests a few times: Candide keeps each result.
2. Choose "View > Trends", then a chart in the list.

It opens on the first chart that has something, and a double-click on a row follows
one test or one file over time. Candide keeps the result of each build and of each test run in `.candide/facts.duckdb`; the command
`facts.snapshot` keeps the current problems too.

### Which charts the list has

The list has the charts that fit the project. Those of compile times and program sizes come with a build system that compiles.

### Compile times

"Compile time per file" is a bar for each file, the slowest first; "Steps of the last build" shows what ninja ran and when, a row for each
job at once: what the others waited for stands alone at the end. A click opens the file. Warnings are counted on full builds only: a build
of the changed files does not repeat the others'.

### Hot spots and notes

In a git repository you trust, "Hot spots" lists the files that changed often in the last year. They have problems now: this is where a
clean-up pays most.

"TODO, FIXME and HACK notes" lists the notes (as "Go > Notes Left in the Code" does in the Search panel). A double-click opens the line,
and "Notes over time" counts them.

Folders of somebody else's code (`subprojects`, `third_party`, `vendor`, `node_modules`…) and files git ignores are left out.

### Memory and CPU peaks

The peaks of memory and CPU of each program are kept every half hour, and when Candide closes. See them in "Memory peak per program": a
double-click follows one program over the days (also a right-click in the Monitor panel).

### Longest functions

"Longest functions" asks the language servers for the length of every function, the largest files first, and shows what it has meanwhile.
A file is read again only once it changed.

### Sizes in the programs

"Largest functions in the programs" and "Code size of the programs" read what the active build folder made with `nm`. `change` says what
each gained or lost since the time before; a double-click follows one over time.

### Your own charts

Your own charts go in `charts.toml`, next to `settings.toml`:

```toml
[[chart]]
name = "Slow files"
kind = "bars"          # or "line"; "timeline", which needs `start = "its column"` too; "rows" for a list without a plot
y = ["seconds"]
sql = "select path, max(seconds) as seconds from compile_times group by path order by seconds desc"
```

The tables are `runs`, `fact_history` and `facts` (the latest); `test_results`, `compile_times` and `diagnostic_history`, `file_churn`,
`hot_spots`, `notes`, `function_sizes` and `usage_history` are easier views on them. From the Candide Console (View > Panels) or an
agent: `run("trends.plot", sql="...")`.

Agents: `facts.hot_spots` and `facts.notes` (the same charts), `facts.longest_functions`, `facts.binary_sizes`, `run("trends.plot", sql="...")`.
