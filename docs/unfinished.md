# Unfinished work and bugs

What was built but not finished, or is known to be wrong, in Candide and in PRISM. These are not "minors" nor "known
limits": each is to be fixed (user, 2026-12-23). New features are in `backlog.md`. A line leaves this file when a test
shows it is fixed. What a review or a feature leaves behind is added here the same day.

Shortcuts in the code carry a `simplify:` comment that names what they cost (`grep -rn "simplify:"`, about 50 here and 150
in PRISM). Those a user can notice are listed below; the others are about speed at sizes not met yet.

## Reviewing a change with an agent

- Never run with a real agent.
- A narrow window should put the conversation under the diff.
- Two windows that save drafts at the same instant can lose one's.
- The files of every review opened stay in memory until the project closes.
- A picture or another file that is not text shows no change when it changes again; up to 2000 new files of 5 MB each are
  read whole into memory.
- What is kept of a branch's review stays in the user's settings after the branch is gone.

## Projects in the background

- Stop from the start window gives up after 2 s while a busy project may take 5: it says "Cannot stop", then the
  project stops. "Busy" and "asks you in its window" are told apart nowhere.
- `candide FOLDER` while the folder's background project is still starting says it is open in another window.
- The door takes a full CPU if the system refuses it new connections (no file descriptors left).
- macOS: a folder written in two cases (`Prog`, `prog`) is probably two folders for the lock.
- Windows: replacing a project's entry file while a start window reads it may fail; a short retry would do.
- Never run on macOS or Windows.

## Manager window

- The `@` completion takes half of the chat's height.
- The add popup reads the project's `agents.json` on the logic thread, and the chat is written there: a dead network
  disk would hold the window.
- The manager's model and effort cannot be chosen, nor one of its past conversations.
- A folder cloned under the manager's home is trusted without asking.
- Keep/Drop review of a worker of another project; workers on other machines.
- Never run with a real manager agent, on macOS or on Windows.

## Agent sessions

- File writes through the client (`fs/write_text_file`): never tried with a real agent.
- Pasted pictures: never tried on a Mac.

## Dots and notifications

- Never seen on a real desktop (tests only): Linux's notification and its click, macOS's, the blinking icon.
- macOS shows the notification as "Script Editor" and a click does not come back to Candide. Windows has none: the
  window's icon blinks instead.
- A dot does not say what is new; new commits on GitHub are only said in the status bar.
- The list of an agent's sessions has a dot for a question, not for an answer not read.

## Markdown pages

- `align="right"` and `align` of one table cell are ignored.
- A picture in a table's cell does not widen its column: one with short words is drawn small.
- WebP and AVIF pictures, animated GIFs, `<picture>` with one for dark themes, videos: the words, or the first picture.
- A picture that could not be loaded is said in the status bar only, the last one of them.
- What is above the lines in sight moves them when a picture arrives late.
- Pictures in issues, pull requests and agents' answers show their words. Those of agents must never load by themselves: an address
  can carry out what the agent read.
- PRISM's own SVG decoder (nanosvg) draws no text: a C++ program has no badge. Candide draws SVG with resvg.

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

## Set Up Tools

- Never run on macOS or Windows; the package names of apt, pacman, Homebrew and winget were not tried.
- On Windows the C++ compiler is looked for with Visual Studio's own `vswhere`, and installed with winget: read from their
  documentation, never run.
- Whether an agent is logged in: Claude Code is asked when `claude` is on the PATH; else, and for opencode and Vibe, only a kept
  login is seen (it may have expired), and without one Candide says it cannot tell.

## Terminal


## Diagrams

- A label can cover a group's title; three or more parallel links touch each other's wires.
- Two arrows cross as they leave a box when one of them goes round a group: their order at the box ignores the detour.
- An arrow of a whole group runs from one of its boxes.
- Sequence diagrams: lost, asynchronous and two-way messages have a plain head.
- Diagram tabs of a Markdown page are keyed by their position: adding one above changes which one shows.
- A picture of a diagram for an agent has Latin letters only.
- A call the language server cannot see is told from the name in the source's text: a comment naming the target counts.
- An SVG names its font (Noto Sans) and does not carry it: another font shows where it is not installed.
- Mermaid: one-line class blocks, `;` line ends, charts; the error shown again lacks its line number.

## Symbols, search, code

- Python subclasses are "not available" (basedpyright has no type hierarchy).
- A code action that creates, renames or deletes files is not offered, and one the editor itself must run is not either.
- Renaming a file from the Files panel: its tab forgets what could be undone; an open diff keeps the old name; an `#include` that two
  headers could answer is left as it was, and nothing says so; a source made of parts in a build file (`'src' / 'a.cpp'`, a list in a
  loop) is not found. Without basedpyright or pyright, Python's imports follow a new name but the code
  below them keeps the old one (`import n as a`). Files renamed outside Candide, by an agent too, are not followed.
- A Python file moved to another folder: a module named in a string (`mock.patch("pkg.a.f")`, `pyproject.toml`'s entry points) is not
  changed, nor said.

## Builds and tests

- CMake: a failed test's fact points at the project's top file, not its own line; line coverage needs a compile_commands.json
  (the Makefile and Ninja generators); Visual Studio's configurations were never tried.
- A compiler's column is off after a tab or a non-ASCII letter in a CI run's errors, a note's place and what is compiled in
  the terminal; a build's errors are right. MSVC's errors were read from written examples, never from a real build.

## Project templates

- The form does not see questions that changed, and reads the newest commit while Copier uses the latest tag.
- `copier update` loses the Python application's version floor; the list of recent templates only grows; `git+`
  addresses are not understood.

## Notifications

- Mac: a click on an older notification opens the panel of the newest one; the picture on them is a script's, not Candide's.
- Windows has none.

## Terminal and consoles

- Windows has no terminal (ConPTY not written).
- No pictures; the cursor does not blink; an open terminal keeps the key settings it started with.
- Background colours in logs are dropped; a colour opened before the kept part of a log is lost.

## History and monitor

- Monitor: memory shared between processes is counted in each (a pytest with many workers reads too high); on macOS and Windows the
  processor time of compilers that live less than 3 seconds is missed.
- History: a search stops at the newest 200,000 commits, and says so.

## PRISM

- Text: pictures show their alt text.
- Code folding: what is closed is forgotten when the file closes. It goes by the indent: a class whose `public:` is as far left as its name, or a namespace whose content is not
  further in, has nothing to fold. The "…" of a closed line is not read by a screen reader.
- What changed since a command last worked is known only for the runs of this window: closed and opened again, Candide has forgotten them.
  A failed test asked about from its row does not say it.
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
- Windows: Candide as a whole since 2026-12-22. Candide's CI needs prism-gui 0.1.16 to run.
