# Languages

| Language | Language server | Formatter | Builds and runs |
| --- | --- | --- | --- |
| Python | basedpyright, ty, pyright, pylsp | ruff, black | files, pytest, debugpy |
| C, C++ | clangd | clangd, clang-format | Meson, CMake; gdb, lldb-dap |
| Rust | rust-analyzer | rustfmt | Cargo, a file alone; gdb, lldb-dap |
| Fortran | fortls | fprettify | Meson, CMake, a file and the modules beside it with gfortran; gdb |
| JavaScript, TypeScript | typescript-language-server | prettier | the scripts of package.json, vitest, jest, mocha, `node --test`; "Run File" with node (24 runs `.ts` too); js-debug |
| Go | gopls | gopls | go; delve |
| Bash | bash-language-server | shfmt | no |
| LaTeX | texlab | latexindent | [papers](#latex), with latexmk or tectonic |
| YAML, JSON | yaml-language-server, vscode-json-language-server | the server, prettier | |
| TOML | tombi | tombi | |
| Dockerfiles, Containerfiles | docker-langserver | the server | "Run File" makes the image, with podman or docker |
| HTML | vscode-html-language-server | the server, prettier | |
| CSS, SCSS, Less | vscode-css-language-server | the server, prettier | |
| QML | qmlls, from PySide6 or from Qt | the server | "Run File" shows the page in its window |
| CMake's files | neocmakelsp | gersemi | |
| Verilog, SystemVerilog | slang-server | verible | [simulation, boards](fpga.md) |
| VHDL | vhdl_ls | `ghdl fmt` | [simulation, boards](fpga.md) |
| Meson's files | none that is still maintained | `meson format` | |
| XML, SVG | none; the Outline shows the elements | xmllint | |
| Markdown | none; the Outline shows the headings | Candide aligns the tables | |
| reStructuredText | none; the Outline shows the headings | | |

In a Python project, Candide reports type errors when the project sets up a type checker (`[tool.pyright]`, `[tool.mypy]`…); one that sets up pyright gets
pyright's rules, in the files it says to check. For a project that uses ty, choose ty as the language server of Python. In the others Candide reports
what is surely wrong: a name that does not exist, an import that is not found, a missing argument, a forgotten `await`. Settings > "Report the type errors of every
Python project" gives all of them everywhere.

"Choose Language Server…" says what the shown file can use. Candide installs those that come from PyPI, from npm or from
their maker's releases on GitHub, once you agree, in its own data folder; for the others (rust-analyzer, gopls, Arduino's) it gives the command to type or the page to go to. The
settings, build and data files of the last rows are formatted on save only when you chose a formatter for them. rust-analyzer, gopls, texlab, the
TypeScript server, slang-server, prettier and gersemi run what the project brings, fortls, neocmakelsp and vhdl_ls obey settings of the project, and the YAML and TOML
servers fetch the schema a file names, the Dockerfiles' asks Docker Hub for the versions of an image: they start only in a folder you trust. The HTML and CSS servers start everywhere: they only read. The JSON server does too, but in a folder you do not trust it reads no schema. A language is a small file in
[src/candide/languages](../../src/candide/languages).

## LaTeX

Without texlab too, the list after `\ref{` offers the labels of the project's papers, after `\cite{` the keys of the bibliography with their titles, and
after `\input{` or `\includegraphics{` the files. The Outline shows the sections.

"Run File" (Ctrl+Shift+F10) on a `.tex` or `.bib` file makes the PDF of its paper, in a folder you trust, and shows it beside the text. "Run Again" makes
it again; the pages stay where you were. What is wrong is in Problems, on its line.

A chapter in a file of its own makes the paper that has it with `\input` or `\include`. When Candide cannot tell which, write
`% !TeX root = main.tex` at the top of the file.

Right-click a line, "Show in the PDF": the page goes to it. Ctrl+click in the PDF goes to the line that made what is there.

latexmk is used when it is there, with the project's `latexmkrc`; else [tectonic](https://tectonic-typesetting.github.io), one program that downloads
the packages a paper needs. "File > Set Up Tools…" says how to get one. `% !TeX program = lualatex` or `xelatex` chooses the engine for latexmk.

## QML

The QML server comes with PySide6, which Candide installs for itself (about 250 MB). With modules PySide6 has not, choose `qmlls`, that of the Qt on your PATH. "Run File" on a
page takes the viewer of the project's PySide6, else that of an installed Qt, else Candide's. A module the project makes is known once it is built, by the `.qmlls.ini` CMake writes.

## Dockerfiles

"Run File" on a Dockerfile or Containerfile makes its image with podman or docker, in a folder you trust. The files it copies are looked for in its own folder,
then in those above it: `docker/Dockerfile` that copies `src` is built from the project's folder. `images/base/Dockerfile` makes the image `base`, `docker/Dockerfile.dev` of `mango` makes `mango:dev`.
When a step fails, the reason is on its line.
Once the image is made, one line offers to run it. The ports it exposes are open on this computer only (80 at
8080, or the next free one), and the Run panel says where each answers.

## Web pages and web applications

"Run File" on an HTML page serves it on this computer and opens it in the browser, in a folder you trust. The page's modules and its `fetch` work there, as on
a web site: it reads the files of the project around it, and no other site may, nor another user of the computer: the address the Run panel shows has the key. When you save the page or a file it uses, it shows itself again. Stop ends it.

"Run File" on a Python web application serves it as its framework does while one develops: Django's `manage.py` (`runserver`), a file with a Flask or a FastAPI
application that nothing in it starts, or a Streamlit page. It loads again what you change, and one line offers to open it in the browser. "Debug File" serves it too and stops at your
breakpoints. With arguments of your own in "Run Options…", the file runs as any other.

## Rust

A folder with a `Cargo.toml` is a Cargo project, unless it has a `meson.build` or a `CMakeLists.txt` too: those then build it. The crate that a
`pyproject.toml` gives to maturin (`manifest-path`) counts as well, and so does the only crate or workspace in a folder below (up to two folders
down, those of examples and tests aside) when nothing else builds the project. With several side by side, as in `embassy`, nothing is built until you
say which: one line above the files asks, and "Build > Crate…" changes it, examples and tests included. The folder then opens again. Cargo is then
started in the folder of that crate, so its own `.cargo/config.toml` (the machine it is built for, the `runner` that loads it) and its
`rust-toolchain.toml` are used. A crate inside the folder of another is left out: that one's workspace builds it, or you open it; so is somebody
else's code, in `vendor`, `subprojects` or `third_party`. The Cargo panel chooses the profile (debug, release and those of the
project) and the features; "Build Target…", "Run Target…" and "Debug Target…" know the programs and the examples. "Run File" on `src/main.rs`
or on an example runs that program.

The Tests panel lists the tests as they are written in the sources, before anything is built, and those of the documentation once they ran. A
Python package written in Rust shows its Rust tests and its pytest ones together; when those need the module and it is not built, Candide
offers to build it (`maturin develop`). A file of tests with a harness of its own (`harness = false`) is one test. "Run Target…" lists the
benchmarks too.

The debugger stops where the program panics, a failing test too, and shows the line of the project. "Rust panics" in the Debug panel turns that off; do so
for tests that must panic (`#[should_panic]`).

rust-analyzer needs Rust's own sources: without them it shows errors where `println!` or `file!` are used, and there are none. Candide offers to
install them when they are missing.

"Build > Check the Code" runs clippy: what it says is in Problems, and stays there when you build. rust-analyzer reads the code with the
features chosen in the Cargo panel. A program for a board, or for the web (`target` in `.cargo/config.toml`), is started by the `runner` that this file names, such as
`probe-rs`; it is not debugged from Candide yet.

"Run > Find Memory Errors…" runs the tests in [Miri](https://github.com/rust-lang/miri), Rust's interpreter: see
[Tests and runs](tests-and-runs.md).

Cargo runs programs that a project brings (build scripts, macros). In a folder you do not trust nothing of it runs, not even to list what the
project builds. In a trusted one they run as soon as a file of the project changes, whoever changed it: rust-analyzer needs what they
make, and `cargo` is the one that the project's `rust-toolchain.toml` names.

## Go

A folder with a `go.mod` or a `go.work` builds with go. "Build > Check the Code" runs `go vet`. The Tests panel lists the tests as they are
written in the sources, then each case of `t.Run` once it ran, with its time. "Run Target…" lists the benchmarks of the tests' files too,
each named with its package (`BenchmarkJoin (geo)`), and runs it with `go test -bench`. "Debug Target…" and "Debug" on a test need
[delve](https://github.com/go-delve/delve). The programs go in `.candide/go`, nothing in your folders. Candide never lets go download another
version of itself, even when `go.mod` asks for one. In a folder you do not trust, go does not run.

The modules of folders below count too, down to two folders. One is worked on at a time: "Build > Go Module…" chooses which. Those a `go.work` puts
together are worked on as one.

## JavaScript and TypeScript

A folder with a `package.json`, and none of the build systems above at its root, has a Node panel with its scripts: a double click runs one, "Build" runs
the `build` script. npm, pnpm, yarn or bun runs them, by the lock file there is; npm comes with Candide, and the others are installed with the project's packages when they are not there. pnpm holds back
the install scripts of packages, as esbuild's, until the project allows them: one line offers it. When the packages are not installed,
one line above the files offers to do it.

The packages of folders below are in the same panel, their scripts named after their folder (`web: build`): those that the project's workspace names
(npm's, yarn's, bun's or pnpm's), and any other down to two folders. Each script and test runs in its package's folder. "Build" is the project's own `build`, or
that of each package when it has none.

In a project that Meson, CMake, Cargo or Go builds, a Rust server with its page in `web` say, the scripts are in "Run > Run Target…", after the programs.
Agents list them with `node.scripts`.

Where the `test` script starts vitest, jest, mocha or `node --test`, or `test:unit` does when `test` is missing or starts several things, the Tests panel lists the tests one by one, as they are written in the sources,
and runs those you choose. Any other `test` script shows as one test. Installing, running and testing run the project's code: in a trusted
folder only, and an agent asks you first.

"Debug File", "Debug Target…" (a script of `package.json`) and "Debug" on a test use [js-debug](https://github.com/microsoft/vscode-js-debug),
VS Code's own debugger. Candide offers to download it the first time (1.3 MB, one known version, checked). A program made of several processes
is one session: each process is one of its threads, and "Continue" is for all of them. TypeScript stops in the `.ts` file, run by node as it is or
compiled with source maps. This debugger does not start on Windows yet.

## Fortran

Meson and CMake projects in Fortran build, run, test and debug as those in C++ do, and gfortran's messages are in Problems. In a folder without
a build system, "Run File" and "Debug File" compile the shown file with gfortran, with the files of its folder that have the modules it uses, and leave nothing in the folder.

## Language servers

A missing language server is installed on request, into Candide's own tools environment
(`~/.local/share/candide/tools` on Linux, `~/Library/Application Support/candide/tools` on macOS,
`%LOCALAPPDATA%\candide\tools` on Windows). Nothing goes into your system or your project.
Those of GitHub are in `programs` beside it, each checked against the SHA-256 GitHub announces.
"Update Language Servers" upgrades them. A server found on the PATH is used when the tools
environment does not have it.
