# Agents

The Agents panel runs Claude Code, opencode and Mistral Vibe side by side. Each session is a separate agent
process.

In the chat, what you wrote is a bubble on the right, on blue, as wide as its text, with the time it went in its
corner. What Candide sent for you is a bubble on another tone, with "Candide" in it. With PRISM 0.1.19, a line
separates each prompt from the answer before it, and a prompt is a box with "You" above it and its time at the end of
its last line. The agent's name is above its first
words of each turn, which have no background. What it ran is in italics after a ⚙, with a link to the diff of a file
it changed. A shell command is a block of its own, coloured, under what the agent said it is for; what it printed is
below it, apart, on grey, and "▸ Output" opens it when it is longer than six lines. "▸ Thinking" opens what it thought, in italics on grey, and closes it again. Settings > "Your messages
to agents" and the two choices under it set each tone, or none: a message without one is set apart by the bar of a quote. With PRISM 0.1.19 and before there is
no background, and your messages are only on the right.
Each session has a tab, whose dot says what its agent does: blue while it works, orange when it waits for your answer,
red when its turn failed, grey once it ended, green on another tab for an answer you have not read. (With PRISM
0.1.19 or older, words after the title say it: "⋯", "● asks", "· failed", "· ended", "●".) The line under the chat says what
the shown agent does and since when ("Running meson compile… (32 s)", "Thinking…"), then how its turn ended ("Done in
1 min 4 s"). When you are in another program, the desktop tells you that an agent asks or is done. Drag a tab to put it elsewhere. An agent that keeps a plan (Claude Code's to-do list) says how far it is in its tab: "3/6 · Run the tests · 4 min", the steps done, the one it is on and for how long, then the steps of the sub-agents it leads ("sub-agents 2/5"). The manager's list says the same before each project and worker, without the minutes. An agent that keeps no plan is asked to say where it is with `agents.report_progress` (step, total, what it does, and whether it works, waits for you, for another agent, or is blocked): its steps show the same way. ⋯ > Timeline opens a tab with the agent shown: its steps drawn as a git log draws commits, the newest on top, those to come hollow, the one it is on marked "now" with a dot that pulses, a stopped or blocked one on the tone of a warning or an error, when each began and how long it took; the arrow before a step, or Right and Left, unfold and fold the tool calls it made. Each sub-agent it leads is a branch of its own, off its line where it was started and back into it where it returned; what it committed on its branch is a node with its hash. Above it, how many steps are done and since when, then the time left: an estimate that Candide makes, never the agent, as a range ("about 5–15 min left") from how long its steps done took, the middle half of them; a step whose words say it runs the tests or the build takes at least as long as they last took here. It shows once two steps were timed. Closing a tab closes its session, after a question when its agent is
still working; a worktree it leaves stays in the list.

What goes with your next message shows above the prompt, each a chip with a cross that takes it out, and a picture
with its thumbnail: a picture you paste (a screenshot), files copied in your file manager and pasted, a picture file
dropped on the window, a file dropped on the prompt, a file dragged from the file tree onto the prompt, or one whose
right-click menu says **Attach to Agent Prompt**. They wrap onto lines, which scroll past three. A picture goes as a picture, unless the agent takes none or it weighs
more than 20 MB; any other file goes as its path, which the agent reads itself, so a large file or one that is not
text does not fill the message. They go even with nothing written.

Candide gives each session its own tools over MCP: build, test, finding and renaming names, the symbol
graph, the debugger, diagrams, git, GitHub's issues and failed runs, what a data file or a PDF holds, what you are looking at in the window,
and every other Candide command. A preamble tells the agent what they are for and when to use
them. A command that changes something asks you first, unless auto mode is on.

A session works in the open folder ("This folder") or on "Its own copy": a git worktree on a new branch, from your last commit. Merge
commits whatever the agent left and merges its branch into yours. Discard removes the worktree and
its branch. Leftover worktrees stay on disk when you close Candide; one line at the top of the panel, "Leftover:", names
them, with Merge, Discard and Review; with several, choose one there first.

## Review

Instead of merging a worktree session at once, choose Review in its ⋯ menu (or R on a
leftover). The panel lists the changed files. Each opens in a review tab: the agent's version,
with "Keep · Drop" above each change and the removed lines struck through. Keep copies the change
into your file; Drop takes it out of the agent's. The Git menu does the same from the keyboard
on the change at the caret: Keep Change (Ctrl+Alt+K), Drop Change (Ctrl+Alt+R), Next Change
(Alt+F5) and Previous Change (Shift+Alt+F5), which go on to the next or previous file, and Keep
All Changes (Ctrl+Alt+Shift+K), which leaves the changes that conflict with yours. You can edit a
review tab and save it into the worktree. While the agent is working, Drop and saving are refused;
the list refreshes when its turn ends.
In the list, K keeps every change of a file and D drops them. A notebook shows its cells, not its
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
The line above the prompt shows the next one; its button brings it back to the prompt. When you cancel the turn,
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

## A manager and its workers

Ask an agent to split a job: it can
start other agents (`agents.start`), each in a worktree of its own, wait for them and read what they changed.
Starting one asks you first, and one on another machine always does, even with auto mode on. Each worker shows in the panel like any session, asks you its questions, and
its branch is yours to review and merge; at most four run at once ("Agents started by agents" in File > Settings…).

A worker can split its part again: the agents it starts are its sub-agents. Each works in a worktree of its own, and is reviewed
and merged as any worker. The agent that starts one chooses where its worktree begins (`base` of `agents.start`): the project's
branch, for a task of its own, which is the default; its own work as it is, commits and changes not committed yet, to go on with it or
split it; or a branch, tag or commit of the project. The leader's uncommitted changes are copied, staged, into the new worktree, and
the leader's own files, index and branch stay as they were. A sub-agent's changes are reviewed against where it began, not against
the project's branch. Its tab comes after its leader's and says "for 3"; the leader's says how many it leads. The line under its
chat and its row in the manager's list say where it began: "from main", "from the leader's work (1a2b3c4)". In the manager's list, a
sub-agent is under its leader. Stopping or closing an
agent stops its sub-agents; their work stays for you. They go two levels below the agent you started ("Sub-agents go down" in
File > Settings…). An agent may start one of another kind, Vibe under Claude for example: the first time it does, you are asked, even
with auto mode on, since it may use another of your accounts. Each kind signs in as it does in a terminal, with what is in your
configuration or environment: Candide keeps no key. The "+" popup also starts a
session of yours in another project you opened lately and trust. For work in several projects, see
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

- **+** adds a project and says which agent works there. It must be a folder you already trust.
- Write what you want: it goes to the **manager**, an agent of its own that gives the work to the projects' agents,
  waits for them and tells you. The first message asks which agent it is. You see all it writes to them; it reaches only
  the projects of the list, cannot answer their questions, and stops after 20 rounds without a word from you.
- Its model and its effort are chosen under the prompt, before its first message too once that agent has run in any window of Candide. A right click on it, **Its agent, its conversation…**, takes another
  agent, or goes on with one of its past conversations.
- Write `@project` first to speak to that project's agent yourself. It starts in the background with its first message.
- The list is a tree: *All projects*, then the **Manager**, in bold and in the accent colour (with PRISM 0.1.19 or
  older, its tab has ◆ before its name), and its projects under it. Under a
  project are its other agents, its workers, with what each was given to do. Each row says how its agent is: working,
  asks you, idle, not answering.
- Each chat has a tab of its own. *All projects* shows what you said and what each agent answered in the end. A click on
  a row opens its whole conversation in a new tab, or shows the tab it has. Drag a tab beside another to see both; a
  tab's icon and colour say how its agent is, as its row does (with PRISM 0.1.19 or older, "⋯" while it works and
  "● asks"), and a dot marks one with words you have not seen.
- What you write goes to the agent of the chat shown, without the `@`: the line under the prompt says which. In *All
  projects*, and in the manager's tab, it is the manager; in a worker's tab, its project's agent.
- A message its agent does not have yet says so: *being sent*, *waiting* for the turn to end (**Take back**), or *not
  sent* and why (**Send again**, **Edit**, **Drop**). In a project's conversation, these are under it, apart: what the
  agent writes meanwhile comes at the end of the conversation.
- What an agent asks shows above the prompt, whichever project it is in. Only you answer.
- Right-click a project: open it in Candide, see its changes, stop its turn, auto-approve, show its chat again (from the
  start, as the project tells it, should it ever look wrong), stop it.
- Closing the window asks whether the projects go on. Opened again, it finds them and the chat.
