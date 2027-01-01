# Debugging

## The debugger

Stop a program where you want, and look at what is in it.

![A Python program paused on a line of its loop: the values are written beside the code; below are the calls that led there and the variables](../pictures/debugging-stop.png)

1. Click left of a line's number, or press Ctrl+F8: a dot shows the breakpoint.
2. Press Shift+F9 (Debug > Debug File) for the shown file. For a program of the build, choose Debug > Debug Target….
3. The program stops before it runs that line. The values are written beside the code; the Debug panel has who called the function, on the left, and
   its variables. Choose a caller to look there.
4. Go on with F8 (one line), F7 (into the call), Shift+F8 (out of the function) or F9 (to the next breakpoint).

Debug > Breakpoint > Edit Breakpoint… gives it a condition: the program in the picture stops only when the month is December.

In the Debug Console, the tab beside it, you can type expressions of the program.

### Which debugger

Python is debugged through debugpy, C, C++, Rust and Fortran through gdb or lldb-dap (on a Mac, the one of Xcode or its command line tools),
Go through delve, JavaScript and TypeScript through js-debug.

### The console

What you type in the console is a value of the program first. When it is none, it is a command of gdb or lldb (`info locals`); a backquote
before it makes it a command.

### A program that hangs

"Debug a Running Program…" (or a right click on its row in the Monitor) joins a program that hangs, say: it shows where it is, and goes on
when you leave it. For a C or C++ program that hangs, press Pause: each thread says beside its name what it waits for ("waits for journal,
which app #3 has"). Threads that wait for each other for ever are named in the status bar ("Deadlock: …"). Linux keeps which thread has a
lock; elsewhere only the wait is said.

### The bar over the code

While a program is debugged, a bar over the code continues or pauses it, steps over, into and out of a function, restarts and stops it. Its
buttons name their keys. Drag it by its dots; a double click there puts it back in the middle at the top.

### Exceptions

To stop where an exception begins, tick it under "Break on exceptions" in the Debug panel. The status bar then says which one it is, with
its message ("std::runtime_error: a mistake"), and the editor goes to the line of your project that led to it.

### Show Value as Table

See a list, an array or a data frame as a table and a plot, while the program is paused.

![The list "readings" of a paused program as a table, with a plot of its rain over the year](../pictures/debugging-table.png)

Use **Show Value as Table**, in the Debug menu and on a right click: on a name in
the code (or a selected expression), on a variable, on a watch. It opens a list, an array, a data frame or a C++ vector in a tab: its rows,
and a plot of them. An array of many columns is drawn as an image.

The tab is read again at each stop, so beside the code it shows what each step does. A value that is no table says why. Python, C, C++,
Rust and Fortran give up to two million rows; Go and JavaScript the first two thousand.

### How values are shown

A struct or a container says what is in it, with gdb and with lldb (`sides = {1, 2, 4.5}` instead of `std::vector of length 3, capacity 3`);
a map has its keys as the names of its rows; "Add watch" works on every row, the values of a map too and those of Fortran (`grid(:,2)`,
`p%x`); with lldb, as on a Mac, a Rust `String`, `Vec` or enum shows as Rust has it; and in Go, long slices and maps are listed whole.

### Change a value

To give a variable or a watch another value while the program is paused, use **Change Value…** on a right click: it asks for another value,
written as the language of the program writes it (`5`, `"text"`, `{1, 2}`); Enter sets it. The panel, the code and the tables read the
values again at once, and a change that the debugger refuses says why in the status bar.

### Three more for C, C++, Rust and Fortran

For C, C++, Rust and Fortran, three more, in the same menus:

- **Stop When It Changes**: the program stops each time that value changes, and says from what to what ("total: 2 → 5"). A dot marks it
  among the watches. The processor watches a few values at once, of 8 bytes each; they are forgotten when the program ends.
- **Show Memory**: the bytes of a value, or of what a pointer leads to, in a tab, in hexadecimal and as text. What changed since the last
  stop is marked. An address (`0x20000000`) typed as a watch works too.
- **Open a Crash…** (Debug menu, in a C or C++ project): the project's programs that crashed, from their core files and from what Linux
  keeps of crashes (`coredumpctl`). It shows the line, the calls and the variables, as they were. Nothing runs.

### Step by instruction

**Step by instruction**: Debug > By Instruction goes on one machine instruction at a time, over it or into the call it makes. "Show the
Instructions Here" opens a tab with the instructions round where the program stopped: an arrow where the program is, and the line of the
code that each comes from. The tab is read again at each step.

### Manual Page

**Manual Page** (Go menu, or a right click in a C or C++ file) opens what `man` says of the function at the caret. The page shows in a tab.

## Memory errors, leaks and data races

Find where a program reads or writes memory that is not its own, even when it seems to work.

![A C++ function that reads one element too far: the line has a red dot, and the Problems panel says "access outside a block of memory"](../pictures/debugging-memory-errors.png)

1. Choose "Run > Find Memory Errors…".
2. Choose what to watch: all the tests, or one program.
3. Each error is in the Problems panel. Double-click it to go to the line; the arrow beside it opens where that memory came from.
4. When you are done, click "Back to build" above the files.

It is for C and C++ programs that Meson or CMake builds, for
Go projects, whose own detector of races looks, and for Rust projects, which run in Miri.

### C and C++

For C and C++ it asks what to watch:

- **All tests, for memory errors.** They are built once more with the compiler's checks (AddressSanitizer and UndefinedBehaviorSanitizer),
  in a folder of their own, `build-memory`, with the options and compilers of your build folder. Memory used after it was freed, access
  outside a block, leaks, numbers that overflow: each is a problem on the line of your code, and the arrow beside it opens where the memory
  was freed and where it was asked for.
- **All tests, for data races** between threads (ThreadSanitizer), in `build-threads`.
- **One program under valgrind**, when it is installed ("File > Set Up Tools" says how). Nothing is built again, but the program runs about
  twenty times slower. It also finds values that were never set. One test alone: right-click it in the Tests panel, "Find Memory Errors".

### Go

In a Go project it runs all the tests with go's own detector (`go test -race`), which finds data races between goroutines. Each race is a
problem on the line of your code, and the arrow beside it says what the other goroutine did and where each of them was started. It needs a
C compiler: "File > Set Up Tools" says how to get one.

### Rust

In a Rust project it runs all the tests in Miri, Rust's interpreter, which finds undefined behaviour and data races between threads. Such a
test fails on your line, with where the memory was allocated, freed or used before. Once every test passes it also says which memory was
never freed.

Miri stops the whole run at the first thing it finds, so Candide runs the tests again without those that have a result. A test that it
cannot run, as one that calls a function of a C library, is skipped. Only a nightly toolchain has Miri: "File > Set Up Tools…" installs it.
It is slow, and its times do not count in Trends.

### The new build folder

The new folder becomes the active one: "Build", "Run" and "Debug" use it too until you go back, which one line offers. A program that you
run or a test that fails there says its errors in Problems in the same way, and so does any build folder of yours made with `b_sanitize` or
`-fsanitize`. What you set yourself in `ASAN_OPTIONS`, `UBSAN_OPTIONS` or `TSAN_OPTIONS` is respected. Windows' compiler has only the first
of these checks.

## Likely mistakes

To find likely mistakes, use "Build > Check the Code". It asks Cargo's clippy, `go vet` or, for a project that Meson or CMake builds,
clang-tidy.

### What it checks

clang-tidy takes seconds for each file, so Candide asks which: those changed since the last commit, the open one, or the whole project,
several at once. What it finds is in Problems and stays there until the file is checked again.

The project's `.clang-tidy` says what to look for. Without one Candide looks for likely mistakes and slow code, and leaves out matters of
taste. "File > Set Up Tools" installs clang-tidy. A file that uses what only GCC has may not be read whole; the status bar says for how many.

### Applying its fixes

Most of what it finds comes with the change clang-tidy itself proposes: Quick Fix at the caret, or a right click on its row in Problems,
makes it, and so does "Fix all 200 of performance-unnecessary-value-param" for the same mistake everywhere in the project. A line you
changed since the check is left alone; the status bar says how many. Build afterwards: clang-tidy is now and then wrong itself, for example
when it writes `std::cmp_equal` without the `#include` it needs.
