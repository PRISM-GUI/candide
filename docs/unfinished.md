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

- File writes through the client (`fs/write_text_file`) are not supported.
- An agent that offers more than four answers shows only four.
- Option menus have no tooltip: `prism.menu(tooltip=)` is refused at run time (PRISM bug).
- Dropping an image file on the prompt does nothing.
- Pasted pictures: never tried on a Mac.
- A folder trusted after it was opened gets the git and GitHub commands only at the next start.

## Dots and notifications

- Never seen on a real desktop (tests only): Linux's notification and its click, macOS's, the blinking icon.
- macOS shows the notification as "Script Editor" and a click does not come back to Candide. Windows has none: the
  window's icon blinks instead.
- A dot does not say what is new; new commits on GitHub are only said in the status bar.
- The list of an agent's sessions has a dot for a question, not for an answer not read.

## Diagrams

- A label can cover a group's title; three or more parallel links touch each other's wires.
- A group's own direction is not drawn; an arrow of a whole group runs from one of its boxes.
- Sequence diagrams: lost, asynchronous and two-way messages have a plain head.
- Diagram tabs of a Markdown page are keyed by their position: adding one above changes which one shows.
- A picture of a diagram for an agent has Latin letters only.
- A call the language server cannot see is told from the name in the source's text: a comment naming the target counts.
- An SVG names its font (Noto Sans) and does not carry it: another font shows where it is not installed.
- Mermaid: one-line class blocks, `;` line ends, charts; the error shown again lacks its line number.

## Symbols, search, code

- A "/*" inside a string opens a comment for the include reader.
- Python subclasses are "not available" (basedpyright has no type hierarchy).
- A code action that needs a server command, or creates, renames or deletes files, is not applied.
- Two code actions with the same title apply the first.
- Search in files: plain text only, no regex nor whole word.
- Formatting always asks for 4 spaces.
- The Problems panel shows a file's first 200 problems only.
- A file that mixes line ends is saved with its first line's.

## Builds and tests

- CMake: no line coverage, build presets or test presets; multi-config generators use the first configuration; a test
  opens the project's top file, not its own line.
- MSVC's errors are not read from the build's output; a column is off on a line with non-ASCII letters.
- The history of builds and tests is never pruned.
- A second run waits for the first without saying so.

## Project templates

- The form does not see questions that changed, and reads the newest commit while Copier uses the latest tag.
- `copier update` loses the Python application's version floor; the list of recent templates only grows; `git+`
  addresses are not understood.

## Terminal and consoles

- Windows has no terminal (ConPTY not written).
- No pictures; the cursor does not blink; an open terminal keeps the key settings it started with.
- Background colours in logs are dropped; a colour opened before the kept part of a log is lost.

- Monitor: memory shared between processes is counted in each (a pytest with many workers reads too high); on macOS and Windows the
  processor time of compilers that live less than 3 seconds is missed.
- History: a search stops at the newest 200,000 commits, and says so.

## PRISM

- Text: a code block or table in a list item is not indented; list items have no space between them; a table's row is
  one line; pictures show their alt text; `<details>` is always open.
- Text: dropped text goes in at the caret; text being composed (input methods) covers what follows it, and does not show
  in a find box; a long hover card does not scroll; brackets in strings and comments count as brackets.
- Case is ignored for ASCII letters only (find, completion, menu keys).
- Menus: a submenu opens to the right even past the window's edge; shortcuts say "Ctrl" on macOS.
- Popups taller than the window hide their last rows.
- Tables: Space does not toggle a box; enum columns are not editable.
- Tables fed by Python: each key typed in the filter box holds the window 2 to 3 seconds on 100,000 rows (it reads every cell).
- Trees: a parent does not show that some of its children are ticked; a click in a rename does not move the caret.
- Node boards: no height inside a scroll area; Escape during a wire drag loses a wire picked up; two port types with one
  name crash; the port under the pointer ignores which card is in front; every publish lays the whole board out again.
- Plots: one hot pixel spoils a spectrogram's colours; a grid zoomed far out reads every cell.
- An explicit `vb.gap()` turns the theme's spacing off for its whole stack.
- File watcher: a folder moved onto an empty watched one is missed; it wakes 20 times a second when idle.
- Accessibility: containers have no bounds, images and links no role.
- WebGPU: gradients never checked in a browser.
- Syntax: a folder of definitions cannot be unloaded.
- "nanobind: leaked" lines when Candide's whole test suite ends: cause not looked for.

## Never checked on a real machine

- macOS: the menu bar, the terminal, notifications of quitting, pasted pictures.
- Windows: Candide as a whole since 2026-12-22. Candide's CI needs prism-gui 0.1.16 to run.
