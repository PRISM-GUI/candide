# A manager above the projects

Status: approved by the user 2026-12-23, both proposals of "Decided by the user" included. Step 1 is built (2026-12-23), not yet run on macOS or Windows; the rest is not.
Plan of step 1: `docs/superpowers/plans/2026-12-23-project-outlives-window.md`.

Left for step 2 by the review of step 1:

- A Python console cell that runs a build holds the closing window until the build ends.
- Registering the window commands before the first window, so that agents started without one know them.
- `ProjectHost.quit()` drops unsaved edits without asking; `show()` does not raise a window already open.
- A command that arrives while a window is still being set up; build output that arrives just before it is shown.
- A real run on macOS and Windows: the main thread waits without handling system events when there is no window.

## What and why

The user works on several projects at once (PRISM, Candide, SciQLop), with agents in each. They want one
place to talk to all of them: a chat with a **manager** agent, which talks to **one agent per project**.
When something deserves a closer look, they open Candide on that project and work *with* its agent, in the
conversation already going on.

Said by the user (2026-12-23):

- a top manager that can start a Candide per project;
- a multi-agent chat: user to manager, manager to the project agents;
- open Candide in one project whenever they want, to investigate or work together with its agent;
- the ordinary way, one project in one window, stays for whoever does not want a manager;
- the approach below was left to us, and they agreed to it.

Everything else here is a proposal.

    Projects            |  You      Bump the plot API, then fix Candide and SciQLop
    * PRISM    working  |  Manager  PRISM first, the other two wait for it.
    ? Candide  asks you |  Manager -> @prism    Add `unit=` to the axis…
    o SciQLop  idle     |  PRISM    Done, tests pass, 4 files changed.  [Changes]
                        |  Candide  wants to run `uv sync`    [Allow] [Refuse]
    [Open in Candide]   |  > @candide also update the docs

## Goals

- Follow and steer several projects without opening their windows.
- Joining a project interrupts nobody: same conversation, live, with its build, tests, approvals, review.
- Leaving it (closing the window) interrupts nobody either.
- Every question that needs the user is in one place.

## Not goals

- Projects on other machines (Herdr, later). Several users. Project agents talking to each other directly.

## It has failed if

- `candide folder` got slower, or leaves something running once its window is closed;
- an agent got a right the user did not give, or answered a question meant for the user;
- the user must open each window to learn which one is stuck;
- agents keep waking each other, and spending, while nobody looks.

## Approaches

1. **One background Candide per project, which shows its window on demand** (picked). One owner for a
   project: nothing to copy or keep in step. Cost: a window must take up a conversation it did not see
   begin, and closing it must not end everything.
2. *Hand the conversation over*: the manager stops the agent, Candide resumes it. Less work, but only
   between turns, only for agents that can resume, and the manager loses the agent meanwhile.
3. *Herdr terminals*. They survive everything and reach other machines, but Candide sees text on a screen:
   no approvals, no review. Later, for remote projects.

## What a throwaway test showed (2026-12-23)

A real window, opened and closed 12 times in one process around one live fake agent, on Linux with SDL's
offscreen driver:

- it works: the agent runs with no window, a new window shows all that was said before, a question raised
  with no window is answered in the next one, and the agent's process stays the same;
- a project with no window costs about 190 MB (agent not counted) and 0.1 % of a CPU once its first scan is
  over (1.5 to 4 s);
- a second window is refused today: commands and panels are registered in the core once, by the window;
- after a window closes, the core still posts work to it (`set_poster`, `on_ui_thread`, `current_line`);
- the same folder cannot be opened twice, in any version: the second Candide fails at start with a traceback,
  since DuckDB locks `.candide/facts.duckdb` for one process;
- closed windows stay in memory. The process did not grow in 12 rounds of a tiny project, and simple PRISM
  models do not do it. To find and fix in step 1.

Not tried: macOS (reopening a window, the Dock icon), Windows, a real agent.

## Parts

### 1. A project outlives its window

- Closing a window can *leave* the core running instead of closing it. `candide folder` still closes it.
- What a window adds to the core (commands, panels, hooks) goes with the window.
- An agent learns its tools when it starts. So `window.*` and `graph.show*` are always offered, and answer
  "no window is open" without one.
- `Sessions` keeps each conversation's events. A window that connects gets them, then the live ones, with
  none lost or doubled between; the questions still waiting are asked again.
- Messages waiting for a turn to end move from the window's view to `Sessions`, for both sides to use.
- Closing a window that leaves its core stops runs, terminals and the debug session, after the usual question;
  builds and tests go on, and move from the window to the core for that. The rule is by kind: Candide does not
  record who started what.
- Agents opened with "+" in that window go on too.

### 2. The project process

- `candide --background FOLDER`: the core with no window. The main thread waits, and runs a window when
  asked: SDL and macOS want windows there.
- **One Candide per folder**, which every Candide, windowed or not, writes in the registry below:
  - `candide folder` where a background one runs: that one shows its window. Closing it leaves the agent at
    work, and the closing question says so, with "Stop the project" beside.
  - `candide folder` where an ordinary window has it: says so, instead of today's crash.
  - The manager, where an ordinary window has it: the project is marked "open in its own window", and starts
    once that window is closed.
- **It ends** when the user says so: from the manager, from the closing question, or in the start window, which
  lists the projects at work in the background. No time limit.
- **The door**, of a background process only (an ordinary window has an entry but no door): the standard library's `multiprocessing.connection` (a Unix socket, a named pipe on Windows)
  with its key, carrying JSON as bytes, never pickles. An entry in the user's state folder, readable by the
  user only, says folder, process, address and key; one whose process is gone is removed.
- Through it: the project agent's conversation, send, stop the turn, auto-approve, changed files and diff, show
  the window, quit; and the questions of *every* agent there, its workers included. Not the core's commands.
- Only for folders the user trusts.
- One *project agent*, the one the manager talks to, in the project's folder like Candide's first session. It
  can start workers with a worktree each (`agents.*`, at most 4), as today. The manager agent does not see the
  others.
- It takes up its last conversation when the agent can, and begins a new one otherwise, also after a crash or a
  reboot.
- **Its changes** are the project's `git diff`, the user's own edits included, and are called that. No Keep/Drop:
  the review is for worktrees. No git: only the files the agent said it changed.

### 3. The manager's window

- `candide --manager`, and an entry in the start window. A window of its own, with the project list, the
  chat, the questions.
- **The user chooses the projects in the list**, from the recent folders or the folder picker. Being in the
  list is the consent for the manager to start and talk to that project's agent. An agent cannot add one. Adding
  one asks which agent runs it (the last one used there first); so does the manager itself, once.
- **What you write goes to the manager; `@project` at the start goes to that project's agent.** The manager is
  told of it, and that the user works in a project's own window, the next time it is woken.
- **The chat shows** what is said to an agent, its final answer, questions, and changes. Not each step: a click on
  a project shows its whole conversation, as the Agents panel draws it.
- **Questions** show here and in the project's window if open. The first answer counts, the other goes away.
  Only the user answers; the manager sees that one waits.
- **Auto-approve** of a project shows in the list, where the user can turn it off. Model and effort are in the
  project's window.
- **Closing it** asks: leave the projects at work, or stop them. Opened again, it finds them and its chat.

### 4. The manager agent

- An ordinary agent (Claude Code, opencode, Vibe) in a folder of Candide's own. The tools Candide gives it:
  `projects.list`, `projects.send`, `projects.wait`, `projects.read`, `projects.changes`, `projects.stop`.
  They are last night's `agents.*` tools, one level up.
- **It keeps the agent's own shell and file tools**: Candide cannot take them away. It asks for them as any
  agent does, by the user's own settings for that agent, and is told to leave the work to the project agents.
- It starts without auto-approve, and cannot change that of a project agent.
- **It is woken** when work given from the manager's window, by it or by `@`, finishes, fails or asks; several at
  once make one message. Turns the user has in a project's own window do not wake it. After 20 turns in a row with
  no word from the user in the manager's window, it stops and says so.
- What a project agent says reaches the manager marked as that agent's words, not as the user's.

Then `agents.start` loses its `project=` choice, made last night: other projects are the manager's.

## Order

Each step is of use alone, and tested alone.

1. A project outlives its window, with its tests on macOS too (CI).
2. The project process and its door.
3. The manager's window without a manager agent: `@project`, questions, Open in Candide.
4. The manager agent.

Later: sharing an ordinary window with the manager; remote projects through Herdr.

## Decided by the user (the proposals)

1. **The manager talks to the listed projects without asking each time** (proposed: you see every message, and the
   project agents still ask for what is risky). Otherwise each message needs a click, as between agents now.
2. **The project agent works in your own files** (proposed: you want to work side by side; its workers have
   their own copies). The price: its changes mix with yours, and there is no Keep/Drop for them. Otherwise it gets
   its own copy, and you Keep or Drop its changes.

## Left to the builder

The messages of the door, the look of the manager's window within Candide's style, how much of a
conversation is kept in memory, where the registry and the chat are saved.
