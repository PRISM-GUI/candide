# The release after Candide 0.0.14

Not released yet.

## Build files

- **Each build system of a project has its language server**, not only the one Candide builds with: in a folder you trust,
  neocmakelsp starts with a project that has both `meson.build` and `CMakeLists.txt`, tombi with one that has `Cargo.toml`. A server
  that is not installed is offered once per project, above the files, after other offers; Meson has none.
  ([#2](https://github.com/PRISM-GUI/candide/issues/2))
## In the Agents panel

- **Who said what is plain in the chat**: your prompt is a bubble on the right, as wide as its text, with the time it went in its
  corner, as in a messenger, the agent's name above
  its answer, what it ran in italics after a ⚙, and what it thought in italics on grey under "▸ Thinking". The tones are chosen in
  Settings. ([#5](https://github.com/PRISM-GUI/candide/issues/5))
- **An agent's shell commands stand out**: each is a coloured block under what it is for, and what it printed is below it on grey, folded
  under "▸ Output" when it is long.
- **How far an agent is, in its tab**: "3/6 · Run the tests · 4 min" from the plan the agent keeps, with the steps of
  its sub-agents; the manager's list says it of each project and worker. An agent without a plan says where it is with
  `agents.report_progress`.
- **An agent's timeline**: ⋯ > Timeline shows its plan as a git log graph, with when each step began, how long it took,
  and the tool calls folded under each; the step going on pulses, a stopped or blocked one is on its tone. Its sub-agents
  are branches, its commits nodes. Above it, Candide's estimate of the time
  left, as a range.

## With several projects

- **Each chat in a tab of its own**, in `candide --manager`: the manager's, each project's, each of their workers', side by
  side when dragged so. A click on the list opens a chat, or shows the one open; what you write goes to the agent of the
  chat shown.
- **The list is a tree**: the manager, marked ◆, with its projects under it, and their workers under them. Each row and
  each tab says how its agent is.

## In the Agents panel

- **Files and pictures go with a message**, shown above the prompt as chips, a picture with its thumbnail: paste a screenshot or files copied in your file
  manager, drop a file on the prompt, drag one from the file tree onto it, or choose Attach to Agent Prompt in the file tree's right-click menu. Pictures go as pictures, other files as
  their paths. A pasted picture no longer puts "[Image #1]" in the text. Many chips wrap onto lines, and scroll past three.

- **A tab per agent session**, instead of a list to open: the sessions side by side, a click away, with a dot on the one that asks or has
  an answer you have not read. A tab is dragged elsewhere, and closed with its session. ([#3](https://github.com/PRISM-GUI/candide/issues/3))
- **What an agent does is in sight**: its tab says whether it works, asks, failed or ended, and the line under the chat what it runs
  and since when, then how long its turn took. ([#4](https://github.com/PRISM-GUI/candide/issues/4))

- **A worker starts its own sub-agents**, of its kind or of another one: Claude can hand a part to Vibe or opencode. A sub-agent's tab
  comes after its leader's and says whom it answers to, the leader's how many it leads; in `candide --manager` it is under its leader.
  Stopping an agent stops its sub-agents. Another kind asks you the first time. File > Settings… says how many run and how deep they go.
  The leader chooses where a sub-agent begins: the project's branch, its own unfinished work (its uncommitted changes copied, its own
  files left alone), or a branch, tag or commit; the sub-agent's changes are reviewed against that.

## Bugs

- **Short lists take only their rows**: the projects at work on the start window leave the room to Recent folders, and the
  matches under an agent's prompt and the Debug panel's exception filters no longer take half of their column. The
  module map's list of uses and the symbol graph's list are as tall as their rows, up to 12.
- **A button says what it acts on**: Stop on the start window names its project, and Merge, Discard and Review in the
  Agents panel name the leftover branch.
- **A subproject of Meson whose patch files were not copied is named, and one click copies them.** When Meson says that a subproject "has no
  meson.build file" and its wrap has a `patch_directory` that was not copied into its folder, the Build panel names it. The Wraps tab of the Meson
  panel has Copy Patch Files (`meson subprojects packagefiles --apply`) for the selected wrap. ([#1](https://github.com/PRISM-GUI/candide/issues/1))
- **Claude's newest models are in the Model menu.** The adapter of Claude Code ran the copy of Claude Code it brings, older than yours, so a
  model of your update was not offered. Your own `claude` runs when it is newer. An adapter of another version than Candide asks for is
  installed again, and the old one runs when that fails.
- **What an agent writes comes at the end of its conversation** in `candide --manager`, also while a message of yours waits
  for its turn to end. That message was drawn under the conversation, so the agent's new words came above it, in the middle,
  for as long as the turn lasted. It is now under the conversation, apart. A right-click on a project, **Show Its Chat
  Again**, draws its conversation anew from the start.
- **A selection in an agent's chat stays while the agent writes.** The chat was drawn again for each of its words, which took
  the selection away. New words now show while you select, in the Agents panel and in `candide --manager`.
- **The worktrees left by agents that ended take one line** at the top of the Agents panel, with Merge, Discard and Review buttons,
  in place of a list that took close to half of the panel for one row and named each action twice.
- **An agent that stops says why again.** In a fresh installation of 0.0.14, the window told "Agent exited (code 1)" and nothing of what the
  agent had said, that it is not logged in for example, or that it is not installed on the other machine.
- **A project with a Makefile and a `justfile`** was taken for one of just in an installation of 0.0.14, so its programs and tests were not
  known. It is Make's again.
- **A file asked for while the window closes is shown.** `candide a.txt` for a project whose window was just closing could open it in that
  window, which then went: nothing was left to see. The next window opens with it.
- **"Use the project's environment" works in a shell that has `Python3_ROOT_DIR`,** as those of GitHub's machines: CMake prefers that Python,
  so nothing changed.
- **The depth of the stack is said without "at least" on Ubuntu** when all that is called is known: the guard that its compiler adds to most
  functions counted as a call of something unknown.
- **On macOS and Windows, a Makefile that changed is named once,** not as "Makefile, makefile".
- **The start window says at its top that a project is open in another Candide window,** and stays. It closed and came back, with the reason below
  its lists.
- **A CMake folder set up as release is built as release with Visual Studio's generator too.** It was built for debugging.
- **A CMake folder built again from nothing keeps its generator** (Ninja, Visual Studio…). It took CMake's usual one.
- **On Windows**: the programs of a Makefile built outside Candide are listed; clang's assembly is shown; the lines the tests run are counted with
  GCC; a C++ header is read with the command of a file that includes it; and an environment can be made, without uv, with any Python the `py` launcher
  knows; and gdb's stop at a crash says what it was.
- **On Windows, a project with Makefiles that call one another builds.** Its assembly is at the right lines, the files named by tests that run in several
  folders open, and what stopped a command of Meson is shown.
- **Candide closes at once after it opened a folder of many files that git does not have.** It first put up to 2,000 of them in the local history,
  each written alone: minutes on a slow disk.
- **On Windows, a project whose folder has a space in its name opens from the start window.**
- **On Windows, a file is renamed though git or a virus scanner reads it at that instant.** Candide answered "Could not rename". And it waits for a slow
  language server 8 seconds at most before it renames, not twice that.
- **On Windows:** cargo's warnings and the results of its tests are read again, where its progress bar hid them. The Assembly tab says `g++`,
  not `g++.EXE`, and follows what is typed. Edits that were saved are no longer offered again when another program had their copy open. The
  short programs that a profiled one starts are noted. A debugger that Windows cannot start, as rustup's `rust-gdb`, is no longer offered.
  A formatter, or a version control whose file command prints, no longer puts Windows' line endings into the editor or into a version's diff.
  A compiler's error names the file as the editor does (`src/a.cpp`), and a header outside the project, `/usr/include/x.h`, stays whole
  instead of becoming `C:/usr/include/x.h`. What a hook of pre-commit finds is at its place when it names the file as Windows does,
  `C:\src\a.cpp:3: 5: words`. Deleting a build folder waits a moment for a program that writes in it, and conda's `environment.yml` is
  read whatever its line endings. A language's file may name a program by its whole path.
  Stop ends a request of an `.http` file at once, and text suggested as you type no longer waits for the question before.
  opencode is no longer taken for logged in after it was logged out, and a chart of years before 1970 is drawn.
- **A project that asks for yarn 2 or later has its packages installed.** A `package.json` that says `"packageManager": "yarn@4.6.0"` is
  installed by that yarn, which Candide brings for itself from npm's `@yarnpkg/cli-dist`, one place of its own for each version, instead of
  yarn 1, which refused such a project. Its scripts run with that yarn too, and before it is installed they say it is not installed rather
  than start another yarn. A project that names a `yarnPath` keeps the yarn that hands over to it, as before, also in a folder below.
- **On Windows, no black console window opens any more.** Candide installed by its installer opened one for an instant each time it started
  git, a compiler or a language server, above its own window and taking its keys.
- **On a Mac**, Expand and Shrink Selection are Cmd+Option+Shift+Right and Left: Option+Shift+Left selects by word there. Profiling a program
  that ends its own processes no longer waits for ever, and Candide.app asks for the Mac's own processor rather than Rosetta.
