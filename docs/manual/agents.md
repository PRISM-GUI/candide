# Agents

An agent is an AI program that reads your project, changes files and runs commands to do what you ask. Candide runs Claude Code, opencode and
Mistral Vibe beside your code, several at once if you like. You see what each one does, and you decide what stays.

![An agent asks before it changes a file: what it found so far, its plan of three steps, and the buttons Allow and Reject](../pictures/agents-asks.png)

*The agent in these pictures is a small program written for them, so that they can be taken again. No model is behind it.*

## The first conversation

1. Install the agent and log in to it: [Claude Code](#claude-code), [opencode](#opencode) or [Mistral Vibe](#mistral-vibe).
2. Open a folder you trust: agents work in no other.
3. Open the Agents panel, on the right, and press "+".
4. Choose the agent, and where it works: "This folder", or "Its own copy".
5. Write what you want under the chat, and press Enter.
6. When it asks whether it may change a file or run a command, press "Allow" or "Reject".

![The same conversation at its end: the file is corrected, the tests ran, and ten passed](../pictures/agents-done.png)

## This folder, or its own copy

In "This folder", the agent changes your files while you look.

With "Its own copy", it works in a git worktree: a second folder of the same project, on a new branch that starts at your last commit. Your
own files do not move. When it is done, the session's ⋯ menu has three ways to go on:

- **Review** shows each change, to keep or drop ([below](#review)).
- **Merge** commits whatever the agent left and merges its branch into yours.
- **Discard** removes the worktree and its branch.

Leftover worktrees stay on disk when you close Candide. One line at the top of the panel, "Leftover:", names them, with Merge, Discard and
Review; with several, choose one there first.

## Reading the chat

- What you wrote is a bubble on the right, on blue, with the time it went in its corner. What Candide sent for you is a bubble on another
  tone, with "Candide" in it.
- The agent's name is above its first words of each turn. Its words have no background.
- What it ran is in italics after a ⚙. A file it changed has a link to its diff.
- A shell command is a block of its own, coloured, under what the agent said it is for. What it printed is below it, on grey; "▸ Output"
  opens it when it is longer than six lines.
- "▸ Thinking" opens what it thought, in italics on grey, and closes it again.

Settings > "Your messages to agents" and the two choices under it set each tone, or none: a message without one is set apart by the bar of a
quote.

### What the agent does now

Each session has a tab, and its dot says how the agent is:

| Dot | The agent |
| --- | --- |
| blue | works |
| orange | waits for your answer |
| red | failed in its turn |
| green | has an answer you have not read |
| grey | has ended |

The line under the chat says what the shown agent does and since when ("Running meson compile… (32 s)", "Thinking…"), then how its turn ended
("Done in 1 min 4 s"). When you are in another program, the desktop tells you that an agent asks or is done.

Drag a tab to put it elsewhere. Ctrl+1 to Ctrl+9 (Cmd on a Mac) go to the tab of that place. Closing a tab closes its session, after a
question when its agent is still working; a worktree it leaves stays in the list.

### Its plan, in its tab

An agent that keeps a plan (Claude Code's to-do list) says in its tab how far it is: "3/6 · Run the tests · 4 min" is the steps done, the one
it is on, and for how long. The steps of the sub-agents it leads come after ("sub-agents 2/5"). The manager's list says the same before each
project and worker, without the minutes.

An agent that keeps no plan is asked to say where it is with `agents.report_progress`: the step, how many there are, what it does, and whether
it works, waits for you, waits for another agent, or is blocked. Its steps show the same way.

## The timeline of a session

See what the agent did, step by step, and how long each step took.

![The Timeline tab: three steps, when each began and how long it took, drawn as a line of commits](../pictures/agents-timeline.png)

Choose ⋯ > Timeline: it opens a tab with the agent shown.

- The steps are drawn as a git log draws commits, the newest on top. Those to come are hollow. The one it is on is marked "now", with a dot
  that pulses. A stopped or blocked one has the tone of a warning or an error.
- The arrow before a step, or Right and Left, unfolds and folds the tool calls it made.
- Each sub-agent it leads is a branch of its own: off the line where it was started, and back into it where it returned.
- What the agent committed on its branch is a node with its hash.

Above the steps is how many are done and since when, then the time left ("about 5–15 min left"). That is an estimate that Candide makes,
never the agent. It comes from how long the steps done took: the middle half of them. A step whose words say it runs the tests or the build
takes at least as long as they last took here. It shows once two steps were timed.

## Files and pictures with a message

What goes with your next message shows above the prompt. Each thing is a chip, with a cross that takes it out; a picture has its thumbnail.
To add one:

- paste a picture (a screenshot), or files copied in your file manager;
- drop a picture on the window, or a file on the prompt;
- drag a file from the Files panel onto the prompt, or right-click it and choose **Attach to Agent Prompt**.

The window of several projects takes them too, pasted or dropped anywhere on it. Once sent, your message names them in the chat.

The chips wrap onto lines, which scroll past three. They go even with nothing written.

A picture goes as a picture, unless the agent takes none or it weighs more than 20 MB. Any other file goes as its path, which the agent reads
itself: a large file, or one that is not text, does not fill the message.

## What an agent can do here

Candide gives each session its own tools, over a protocol called MCP: build, test, finding and renaming names, the symbol graph, the debugger,
diagrams, git, GitHub's issues and failed runs, what a data file or a PDF holds, what you are looking at in the window, and every other Candide
command. A text at the beginning tells the agent what they are for and when to use them.

A command that changes something asks you first, unless auto mode is on. What has a long text shows it whole under the question.

**A commit is one question.** You read its message, its files and what changed in them, then allow it or not. The agent names the files
(`git.commit` with `paths`): what you staged yourself and the agent did not name stays staged, out of the commit, and the question says so. What
is committed is what you read, even when a file changes meanwhile. Staging asks nothing, since it changes no file and a click undoes it, except during
a merge or a rebase, for a file in conflict, or when only a part of a file is staged: what you chose there could be lost.

- **A program that fails** gives the agent the last lines it printed, and the output of its last runs can be read again by their number.
- **It can talk to a program it starts**: you allow the start, and the agent then writes lines to it and reads the answers. To the board, on the serial
  port you opened in the Board panel, each line it writes asks you, also in auto mode.
- **The timeline moves by itself** with each build, test run, program and commit of the agent. One that says nothing of its progress for five minutes is reminded.
- **A call that takes long** tells the agent where its time went: waiting for you, in line behind another build, or at work.

The tools follow the project. When an `fpga.toml`, a `CMakeLists.txt` or a `Cargo.toml` appears, the tools for it come at once, and the next
message you send says so to the agent. It needs no new session. For work the project has no file of yet, the agent asks `project.tools` with
`need="fpga"`, say.

Before it downloads the FPGA tools, an agent calls `fpga.install_tools`: you say yes or no, and there is one copy for all your projects. Its
shell finds that copy, as Candide's Terminal panel does, after the programs you installed yourself.

## Review

Read what an agent changed in its own copy, and take only what you like.

![The review of one change: the old line in red, the new one in blue, "Keep · Drop" above them, and the list of files in the Agents panel](../pictures/agents-review.png)

1. Choose Review in the session's ⋯ menu, or press R on a leftover. The panel lists the changed files.
2. Open one: it is the agent's version, with "Keep · Drop" above each change, and the lines it removed.
3. "Keep" copies the change into your file. "Drop" takes it out of the agent's.

The Git menu does the same on the change at the caret:

| To do this | Keys |
| --- | --- |
| Keep Change | Ctrl+Alt+K |
| Drop Change | Ctrl+Alt+R |
| Next Change, and on to the next file | Alt+F5 |
| Previous Change, and back to the previous file | Shift+Alt+F5 |
| Keep All Changes, but those that conflict with yours | Ctrl+Alt+Shift+K |

You can edit a review tab and save it into the worktree. While the agent is working, Drop and saving are refused; the list refreshes when its
turn ends. In the list, K keeps every change of a file and D drops them.

A notebook shows its cells, not its
JSON: new results of a cell are one change, named, and a change that would leave the notebook
unreadable without the others is refused.

## Model, effort, mode and usage

The menus under the prompt come from the agent itself: its models,
its effort levels, what it may do without asking, and under ⋯ whatever else it offers. The line below
tells what is set, how full the conversation is, what it cost, and how much of your plan's limits is
used, when the agent says so.

The next session of the same agent starts with the model and effort you last picked, never with its mode.

## On another machine

In the "+" popup, "Runs on: Another machine…" takes a host of your ssh configuration and a clone of this
project there, as `box:~/prog/project`. The agent works there, in a git worktree of its own that starts from your last commit, and you see
its chat, its questions and its changes here: Review, Keep, Drop, Merge and Discard are the same. Its files are copied here after each turn.
`ssh box` has to work without a password, and the agent must be installed and logged in there. It does not get Candide's own tools, and Git LFS files are only pointers there. When the
connection is lost, "Continue" in the ⋯ menu takes the conversation up again.

## The prompt

`/` lists the agent's commands, `@` the project's files, `#` its symbols and its GitHub
issues and pull requests (by number, or a word of the title). Up and Down choose, Enter completes. A file
named with `@` goes to the agent along with the prompt.

Pictures the agent names show when they are files of the project. One on the web is not asked for by itself, since its
address can carry out what the agent read: right-click the chat, and choose it by its address.

While the agent works, you can go on writing: Enter puts the message in line, and it goes when the turn ends.
The line above the prompt shows the next one; one button brings it back to the prompt, **Deliver now** gives it without waiting for the
end of the turn. The agent is stopped between two steps (after 30 seconds, also within a long one), reads the message, and goes on with it in mind. When you cancel the turn,
nothing in line is sent.

## Continuing a session

"Continue" in the ⋯ menu takes up a session that just ended. For an older one, press + and choose a past session under Session: the agent shows the
conversation again and goes on from there. A worktree session goes back to its worktree, as long as
you have not discarded it.

## Auto mode

Auto mode is off by default. Turn it on to approve tool calls without asking. Every permission
decision still shows in the transcript.

Sessions need a trusted folder.

## Claude Code

Candide installs the Claude Code ACP adapter on first use. You must be logged in
to Claude Code: run `claude` once in a terminal and log in.

The adapter brings a Claude Code of its own, which says the models to choose from. When your own `claude` is newer,
the adapter runs yours: a model that came with an update of Claude Code is then in the Model menu. To name another
one, set `CLAUDE_CODE_EXECUTABLE` before you start Candide. When Candide asks for a newer adapter, it installs it the
next time a session starts, and keeps the one there if that fails.

## opencode

Install opencode, then run `opencode auth login`.

## Mistral Vibe

Install it with `uv tool install --python 3.13 mistral-vibe`, then run `vibe --setup`
once. Vibe starts in its own Accept Edits mode: it edits files without asking. The Mode menu under the
prompt changes that.

## An agent that leads others

Ask an agent to split a job. It can start other agents (`agents.start`), each in a worktree of its own, wait for them and read what they
changed.

- Starting one asks you first. One on another machine always does, even with auto mode on.
- Each of these workers shows in the panel like any session and asks you its questions. Its branch is yours to review and merge.
- At most four run at once ("Agents started by agents" in File > Settings…).

### Sub-agents

A worker can split its part again: the agents it starts are its sub-agents. Each works in a worktree of its own, and is reviewed and merged as
any worker. They go two levels below the agent you started ("Sub-agents go down" in File > Settings…).

Its tab comes after its leader's and says "for 3"; the leader's says how many it leads. In the manager's list, a sub-agent is under its leader.
Stopping or closing an agent stops its sub-agents; their work stays for you.

### Where its work begins

The agent that starts another chooses where its worktree begins (`base` of `agents.start`):

- **The project's branch**, for a task of its own. This is the default.
- **The leader's own work as it is**, commits and changes not committed yet, to go on with it or split it. The uncommitted changes are copied,
  staged, into the new worktree; the leader's files, index and branch stay as they were.
- **A branch, tag or commit** of the project.

A sub-agent's changes are reviewed against where it began, not against the project's branch. The line under its chat and its row in the
manager's list say where that was: "from main", "from the leader's work (1a2b3c4)".

### Another kind of agent, another project

An agent may start one of another kind, Vibe under Claude for example. The first time it does, you are asked, even with auto mode on, since it
may use another of your accounts. Each kind signs in as it does in a terminal, with what is in your configuration or environment: Candide
keeps no key.

The "+" popup also starts a session of yours in another project you opened lately and trust. For work in several projects, see
[Several projects at once](#several-projects-at-once).

## Agents on other machines

With [Herdr's core](https://github.com/herdrdev/herdr-core) (`hc`) installed, the
Herdr panel lists the terminals it keeps, here and on every machine you added, and says which agent needs you.
"+" starts Claude Code, opencode, Vibe or a shell on one of them, in a folder, with a task; "⋯" adds a machine
over ssh. Double-click opens the terminal in a tab. The agent goes on when you close the tab, Candide or the
laptop; its work comes back through git. These are plain terminals: no Candide tools and no Keep/Drop review.
No agent can use this panel.
A failure, an issue, a pull request or the lines you selected can go to an agent there that already runs. Candide offers only
terminals where an agent it knows runs (its own, and those of your Herdr templates) and says what it does, and gives nothing to one that waits for your answer. Such an
agent does not ask you in Candide before it runs a command.

## A project in the background

`candide --background FOLDER` works on a folder with no window: its agents run, and other programs of yours can
talk to it. The folder must be one you already trust in Candide.

- `candide FOLDER` then shows its window, with the conversation going on.
- Closing that window asks whether to close the window only, or to stop the project too.
- The start window lists the projects at work: working, asks you, or idle. A click opens one, and Stop at the end of its row stops it, after a question.

A folder is open in one Candide at a time: a second one says so.

## Several projects at once

`candide --manager`, or **Several Projects…** in the start window, is one window for the agents of several projects.

![The manager window: two projects on the left; the agent of one asks whether it may edit a file, with Allow and Reject above the prompt](../pictures/agents-manager.png)

1. Press **+** and choose a folder, and the agent that works there. Press **Trust it** if it asks.
2. Write `@rainfall`, then what you want: the agent of the project "rainfall" starts and does it.
3. Answer what it asks above the prompt.

More of it:

- **+** adds a project and says which agent works there. Nothing starts in a folder you do not trust: a question above the prompt,
  or a right click on the project and **Trust this folder**, trusts it from here.
- Or ask the manager for one ("start a new project in ~/code/clock"): it proposes the folder, made when it is not there, and you
  press Allow or Reject above the prompt, also with auto-approve on. Allow adds it to the list and trusts the folder.
  "Start a LiteX project for a Tang Nano 20K in ~/soc" is one question too: the manager makes it from the template of **File >
  New Project…** that fits, and the question says which one, with which answers.
- Write what you want: it goes to the **manager**, an agent of its own that gives the work to the projects' agents,
  waits for them and tells you. The first message asks which agent it is. You see all it writes to them; it reaches only
  the projects of the list, cannot answer their questions, and stops after 20 rounds without a word from you.
- Its model and its effort are chosen under the prompt, before its first message too once that agent has run in any window of Candide. A right click on it, **Its agent, its conversation…**, takes another
  agent, or goes on with one of its past conversations.
- **New conversation**, under the prompt and in a right click on the manager, starts it over with an empty chat; so does writing
  `/clear` or `/new` to it. The old conversation stays in its list of past ones. A right click on *All projects*, then **Clear this
  chat**, empties that one: each agent keeps its own conversation.
- Write `@project` first to speak to that project's agent yourself. It starts in the background with its first message.
- The list is a tree: *All projects*, then the **Manager**, in bold and in the accent colour, and its projects under it. Under a
  project are its other agents, its workers, with what each was given to do. Each row says how its agent is: working,
  asks you, idle, not answering.
- Each chat has a tab of its own. *All projects* shows what you said and what each agent answered in the end. A click on
  a row opens its whole conversation in a new tab, or shows the tab it has. Drag a tab beside another to see both; a
  tab's icon and colour say how its agent is, as its row does, and a dot marks one with words you have not seen.
- What you write goes to the agent of the chat shown, without the `@`: the line under the prompt says which. In *All
  projects*, and in the manager's tab, it is the manager; in a worker's tab, its project's agent.
- A message its agent does not have yet says so: *being sent*, *waiting* for the turn to end (**Take back**, or **Deliver now** to stop
  the agent between two steps and give it), or *not
  sent* and why (**Send again**, **Edit**, **Drop**). In a project's conversation, these are under it, apart: what the
  agent writes meanwhile comes at the end of the conversation.
- The manager can read what an agent said at the end of an earlier turn, and can have a correction delivered at once, as **Deliver now** does.
- What needs your own word, the manager can only propose: you read the whole text and the project it goes to, and press Allow or Reject, also
  with auto-approve on. Accepted, the agent gets exactly that, as said by you. All else the manager writes is marked as the manager's.
- What an agent asks shows above the prompt, whichever project it is in. Only you answer.
- Right-click a project: open it in Candide, see its changes, stop its turn, auto-approve, show its chat again (from the
  start, as the project tells it, should it ever look wrong), stop it.
- Closing the window asks whether the projects go on. Opened again, it finds them and the chat.
