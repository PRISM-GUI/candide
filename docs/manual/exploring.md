# Exploring code

Find your way in code you did not write: who calls what, which file uses which, and what a function becomes once compiled.

## Exploring code

### What the file is made of

![The Outline panel lists the functions of the C++ file beside it](../pictures/exploring-outline.png)

The Outline panel, on the left, lists it: its classes and functions, a page's headings or a paper's sections.
It follows the caret.

### Who calls what

![The symbol graph: main calls spend_day, which calls dry_out, is_thirsty, litres_needed, and min, which is outside the project](../pictures/exploring-symbol-graph.png)

1. Right-click the name of a function, a method or a class.
2. Choose "Show in symbol graph". Who calls it is on the left, what it calls on the right.
3. Double-click a box to put that one in the middle.

It waits for a project in a language it is for, like the console and the debugger.

### Which files use which

![The module map of a small Python package: its report and its tests use the other files, and an arrow goes to each file used](../pictures/exploring-module-map.png)

View > Module Map shows which folders and files use which, at the
scale of the whole project, what all the others use last.
A click on a link, or on a number of the matrix, lists where: the lines of the first that import the second, or name something of it.

- **Red links** close a circle, and faint ones repeat what others say.
- **A click on a box** shows its own links; click a folder to go inside it.

When all the code is in one folder, `src` say, the map opens there.
As a matrix, it stays readable when thirty folders all know each other.

### What breaks since a release

Before you publish a library, see whether it breaks the code of those who use it.

![The interface since v1.0: one function changed its arguments, which breaks the code of others; two things were added](../pictures/git-interface.png)

"Git > Interface Since a Release…" lists the tags, then shows what the library offers today against what it offered there, in a repository you
trust. What breaks the code of others comes first, each with its reason: a function that is gone, an argument that must be given too, a new pure
virtual method, a class that no longer derives from another, a method that lost its `const`. The rest follows: what was added, and what changed
without harm, as an argument with a default. A link opens the line.

It reads C++ headers and Python modules as text, without building either version: the headers of the `include` folders when there are some,
else all of them but those of tests, examples and other people's code; the modules of Python packages, without the names that begin with an
underscore. Private members and namespaces named `detail` are left out, and macros that write declarations are not expanded. What a function does
is not compared. In Python, the names and number of the arguments are, not their types.

Agents have the same with `code.interface_changes`.

## Diagrams

### A diagram in its page

Draw with words, in a page, and go from a box to the code it names.

![A Mermaid diagram in a tab: the box "dry_out" says that it is a function, and in which file and line](../pictures/exploring-diagram.png)

A Mermaid block is drawn in its page, in Markdown files, notebooks, the chats with agents, and
GitHub's issues, pull requests, reviews and releases. A click opens it in a tab, with zoom. A `.mmd` file opens as a drawing too.

### Links and saving

A box linked to code opens it with a double click, and one whose link leads nowhere turns red.
A right click saves the whole of a diagram, or of the symbol graph and the module map, as SVG or PNG.

### The kinds that are read

Flowcharts, class, sequence, state, entity, requirement and block diagrams are read, and
architectures. C4 models, mindmaps, timelines, git graphs, gantts, journeys, quadrants, boards (`kanban`) and packets are read too.
So are flows (`sankey`), radars, treemaps, and charts (`xychart`, and `pie` drawn as bars).

### When a diagram stays as text

One that cannot be read stays as text. One with more than 300 boxes and arrows stays as text too.

Agents: they draw the diagrams too.

## Assembly

### The assembly of a function

![A C++ function on the left, and on the right the seven instructions the compiler makes of it; those of the caret's line are lit](../pictures/exploring-assembly.png)

Right-click in a C or C++ file > Show Assembly: what the compiler makes of
the function, or of the selected lines, beside the code and kept up to date while you type.
A line chosen on one side lights up the other.

### Compilers, flags and Compare

Choose the optimisation level, another compiler or more flags there.
Compare puts a second result beside the first and marks what differs. Nothing is written in the build folder.

### The layout of a struct or a class

Right-click in a struct or a class > Show Structure Layout: the end
of each line says where the field starts, its size, and the bytes lost after it. The first line has the whole size, and the size
it would have with the most aligned fields first. "Cache line 2" marks the field that starts the second 64 bytes.

It follows your edits, for the machine the project is built for, a microcontroller too. The same item takes it away.

### How long the inner loops take

With `llvm-mca` installed (it comes with LLVM), the inner loops say how long they take.
"~16 cycles a turn: waits for the turn before (else 3)" means that each turn needs a result of the previous one, as a sum of
floats does, and that its instructions alone would take 3.
"The processor is full" means that it cannot start more of them at once.

The cycles after an instruction are those until its result is ready.
It is an estimate, for the processor compiled for (yours, if the flags name none), when the memory never makes it wait.

### The other choices of the Assembly tab

The first choice of the Assembly tab shows it:

- **Macros replaced**: the code as the compiler reads it, once the macros and the `#if`s are gone.
- **Optimizer**: below each line, what GCC or clang did (✓: a loop vectorized or unrolled, a call inlined) and which loops it
  could not vectorize, and why (✗). When the project does not optimize, it is shown as if it did, with `-O2`.
