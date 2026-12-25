# Unfinished work and bugs

What was built but not finished, or is known to be wrong, in Candide and in PRISM. These are not "minors" nor "known
limits": each is to be fixed (user, 2026-12-23). New features are in `backlog.md`. A line leaves this file when a test
shows it is fixed. What a review or a feature leaves behind is added here the same day.

Shortcuts in the code carry a `simplify:` comment that names what they cost (`grep -rn "simplify:"`, about 50 here and 150
in PRISM). Those a user can notice are listed below; the others are about speed at sizes not met yet.

## Reviewing a change with an agent

- Never run with a real agent.
- "Review > Conversation Below or Beside" is the user's to choose: a window that gets narrow does not do it by itself (PRISM
  does not tell a window's width to Python).
- One review open in two windows keeps the drafts the last one wrote.
- A file that is not text, or one of new files over 64 MB together, is only said to have changed.

## Projects in the background

- Never run on macOS or Windows; there, a folder written in two cases (`Prog`, `prog`) and an entry file replaced while another
  process reads it are handled, but tested on Linux only.

## Manager window

- The chat, the list and the settings are read before the window opens: a home folder that does not answer holds it.
- The manager's model and effort can only be chosen once it runs: the agent tells what there is.
- Keep/Drop review of a worker of another project; workers on other machines.
- Never run with a real manager agent, on macOS or on Windows.

## Agent sessions

- The agents' preamble is about 11,200 characters in a trusted git repository; the test that keeps it under 7,500 measures a folder without git.
- File writes through the client (`fs/write_text_file`): never tried with a real agent.
- Pasted pictures: never tried on a Mac.

## Dots and notifications

- Never seen on a real desktop (tests only): Linux's notification and its click, macOS's, the blinking icon.
- Windows has no notification: the window's icon blinks instead.
- A dot does not say what is new: PRISM's panels have no tooltip that Python can change.

## Markdown pages

- `align="right"` and `align` of one table cell are ignored.
- A picture in a table's cell does not widen its column: one with short words is drawn small.
- AVIF and animated WebP pictures, animated GIFs, `<picture>` with one for dark themes, videos: the words, or the first picture.
- What is above the lines in sight moves them when a picture arrives late.
- Pictures in agents' answers show their words, and nothing loads them on request. They must never load by themselves: an address
  can carry out what the agent read.
- In issues, pull requests, releases and reviews, only the pictures GitHub hosts load (another host would learn who reads): not a
  badge, nor those pasted in a private repository, which GitHub gives to a signed-in browser only.
- PRISM's own SVG decoder (nanosvg) draws no text: a C++ program has no badge. Candide draws SVG with resvg.

## Notebooks

- One editor, under the page, for the chosen cell: PRISM's Python package has no scroll area, no code editor as tall as its
  text and no list of parts, so a cell cannot be edited in its place. What was typed cannot be undone once another cell is chosen.
- Shift+Enter does not run a cell: a PRISM editor keeps every key without Ctrl or Alt, a menu never gets it. Ctrl+Shift+Enter does.
  With a notebook in front, Ctrl+Enter runs the cell also when the keyboard is in another panel, an agent's prompt for example.
- A traceback and what a program prints lose their colours: a Markdown page of PRISM takes no coloured text.
- Only the project's Python runs, no other kernel (R, Julia): such notebooks can be read and edited.
- Widgets, `input()`, plots in JavaScript, formulas, and outputs that change in place (`update_display`) do not show. A table with
  merged cells shows as plain text.
- No completion, hover or language server in a cell; no find over the code of all cells but the page's own Ctrl+F.
- Find in Files opens a notebook, not at the cell. A git diff of one is its JSON.
- The whole page is written again at each change: a notebook with hundreds of cells was not measured.
- Never run with a real ipykernel: the tests' machine has none, and its test (`test_a_real_kernel`) is skipped there.

## Python environments

- Windows: an environment in use when it is made again cannot be set aside; when the install then fails, nothing is left of it.
- Making the environment again with `uv sync` takes out what was added by hand, as uv does; the form only shows the command.
  (Installing what changed keeps it, since 2026-12-25.)
- Without uv, the environment has Candide's own version of Python unless another is asked for and is on the PATH as `python3.12`,
  a name Windows does not give it.
- A script with its own dependencies (`# /// script`) runs with uv; debugging it and the language server use the project's environment.
- Of an environment made elsewhere (conda's, a shared one), the packages the project itself asks for are looked for by name and
  version: not those of its extras, nor of a `setup.py`, nor in one that also sees the packages of its base Python.
- Without uv, a package added to
  a `pyproject.toml` is installed and the file does not name it (it is said). A project's `setup.py` is never changed.
- Never run on macOS or Windows.

## Neovim keys

- Never run on macOS or Windows, nor with a large configuration of a user (LazyVim and the like).
- Not shown: what a search matched (`hlsearch`), Neovim's own popup of completions (Ctrl+N works, unseen), signs, virtual text,
  folds, `:help`, splits, the quickfix list, and what `:s` would change while it is typed.
- `:e` of a file that does not exist makes none: Candide says that it is gone.
- `:w other-name` is refused; `:1,3w file` is written by Neovim itself.
- When an agent and the user change the same line at the same instant, the agent's change stays and the letter typed is lost.
- Several carets (Alt+click) are one again at the next key.
- Two `:q` in the same instant end Neovim; the status bar says how to start it again.
- Undo in the Edit menu takes back Candide's steps, `u` Neovim's: each sees the other's as a new change.

## Set Up Tools

- Never run on macOS or Windows; the package names of apt, pacman, Homebrew and winget were not tried.
- On Windows the C++ compiler is looked for with Visual Studio's own `vswhere`, and installed with winget: read from their
  documentation, never run.
- Whether an agent is logged in: Claude Code is asked when `claude` is on the PATH; else, and for opencode and Vibe, only a kept
  login is seen (it may have expired), and without one Candide says it cannot tell.

## Diagrams

- A label can cover a group's title; three or more parallel links touch each other's wires.
- Two arrows cross as they leave a box when one of them goes round a group: their order at the box ignores the detour.
- An arrow of a whole group runs from one of its boxes.
- Sequence diagrams: lost, asynchronous and two-way messages have a plain head (PRISM's Diagram has no other).
- A picture of a diagram for an agent has Latin letters only.
- A call the language server cannot see is told from the name in the source's code: one in what a macro leaves out counts.
- An SVG names its font (Noto Sans) and does not carry it: another font shows where it is not installed.
- Mermaid: charts are not read.

## Symbols, search, code

- Python subclasses are "not available" (basedpyright has no type hierarchy).
- A code action that deletes a folder is refused. Of what a server asks its editor to do after an edit, only a rename is done. Never seen with a
  real server: clangd, basedpyright and pylsp give no action that creates, renames or deletes a file.
- Renaming a file: an `#include` that two headers could answer, and a source whose path a build file puts together from a variable or in a
  loop, are said ("still named in ...") and not changed: neither the build's include folders nor its variables are read. The tab goes to the end of the row.
- Files renamed outside Candide: only Python's, C's and C++'s are followed, and not one written again under its new name (a new file, for the disk).
- A Python module named in a string is changed in Python's files, `pyproject.toml` and `setup.cfg`, not elsewhere (CI files, pages, `setup.py`'s
  "name = pkg.a:f" strings); one word alone (`import_module("a")`) and strings put together of parts are neither changed nor said.

## Builds and tests

- CMake: line coverage needs a compile_commands.json
  (the Makefile and Ninja generators); Visual Studio's configurations were never tried.
- A failed test of Meson or CMake opens at its line when it says it as doctest, Catch2, GoogleTest, Boost.Test or assert() do (read from written examples).
- A compiler's column after a tab or a non-ASCII letter: in the terminal, a message whose source line wraps on two rows is read as clang's (bytes). MSVC's
  errors were read from written examples, never from a real build.

## Project templates

- An update of a PRISM app where the user changed the lines next to PRISM's version leaves the old version in that
  file: PRISM's template should name the release itself.

## Notifications

- Mac: a click on an older notification opens the panel of the newest one (a script is not told which one was clicked);
  the picture on them is a script's, not Candide's.
- Windows has none.

## Terminal and consoles

- Windows has no terminal (ConPTY not written).
- No pictures; the cursor does not blink; an open terminal keeps the key settings it started with, also after Restart (PRISM
  takes them when a terminal is made; a new one has the new keys).
- Background colours in logs are dropped (PRISM's `AnsiDecoder` has no style for them).

## History and monitor

- Monitor: memory shared between processes is counted in each (a pytest with many workers reads too high); on macOS and Windows the
  processor time of compilers that live less than 3 seconds is missed.
- Monitor: disk use is not known on macOS, nor for Candide itself; what the disk's cache answers is not counted. Peaks kept are lost for the
  last half hour when Candide is killed.
- History: a search stops at the newest 200,000 commits, and says so. The bar over time is a plot: no keyboard, and its axis counts days or
  weeks back rather than naming dates (PRISM's named axes); a second read of the whole history draws it, about as long as the list's.
- Trends: the churn reads the last year's newest 5,000 commits; its git commands were never timed on a repository as large as LLVM.
- Trends: "Longest functions" opens every file in its language server, one at a time: slow for a large C++ project (it goes on while the
  chart is shown, and keeps what it has).

## PRISM

- Text: pictures show their alt text.
- Code folding: what is closed is kept when Candide closes, not when it is killed. It goes by the indent: a class whose `public:` is as far left as its name, or a namespace whose content is not
  further in, has nothing to fold. The "…" of a closed line is not read by a screen reader.
- Zoom: only an SDL window has it, not a framebuffer target (`FrameOptions::ui_scale`, fixed at the start); never seen on a Mac or with WebGPU.
  A text that wraps gives way in its own row only, not through a column inside a row.
- Menu keys (Alt and a letter) are ASCII letters only: the keyboard's own character is not known to PRISM.
- Tables fed by Python: the first key typed in the filter box reads every cell (about half a second for 100,000 rows of 5 columns).
- Node boards: no height inside a scroll area; every publish lays the whole board out again.
- Plots: one hot pixel spoils a spectrogram's colours; a grid zoomed far out reads every cell.
- Accessibility: containers have no bounds, images and links no role.
- WebGPU: gradients never checked in a browser.
- Syntax: a folder of definitions cannot be unloaded.
- "nanobind: leaked" lines when Candide's whole test suite ends: cause not looked for.

## Never checked on a real machine

- macOS: the menu bar, the terminal, notifications of quitting, pasted pictures.
- Windows: Candide as a whole since 2026-12-22; that a program of the project's own folder is never taken for git or another tool
  (`complete_path`; a build that counts on the opposite would need `.\tool`). Candide's CI needs prism-gui 0.1.16 to run.
