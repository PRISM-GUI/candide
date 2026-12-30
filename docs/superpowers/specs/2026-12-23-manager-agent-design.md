# A manager agent, and agents in several projects

Asked 2026-12-23: "how do we handle workflows where the user has several agents working on several projects
with a manager agent?" Built the same night; the user has not reviewed it yet.

## What it is

The manager is an ordinary folder session (Claude Code, opencode, Vibe) that has a few more tools. With
them it starts other agents, *workers*, gives each a task, waits for them and reads what they did.

    You ──► manager (folder session)
              ├─ agents.start("fix the parser")               ► worker 2, its own worktree here
              ├─ agents.start("bump the API", project="…/lib") ► worker 3, its own worktree over there
              └─ agents.wait([2, 3]) → agents.read(2) → agents.changes(2)

You see every worker in the Agents panel like any session: its chat, its questions, its changes. You
review and merge. The manager cannot merge.

## Rules

- **A worker always has its own worktree**, so workers never step on each other or on your files.
- **Starting one asks you**, and so does each new prompt to one: a prompt steers an agent with rights.
- **A worker starts without auto-approve**, even from a manager that has it. You can tick it.
- **Workers have no agents.* tools**: they cannot start others.
- **A manager only reaches the workers it started through these tools**, never a session you opened.
- **At most 4 at once** (`agents_at_once` in the settings).
- **Another project must be a folder you already trust**, and a git repository. An agent cannot add one.

## Approaches

1. *Tools over Candide's sessions* (picked). Workers have the review, the approvals and Candide's own tools.
2. *Herdr terminals driven by the manager.* Works on other machines and with any agent, but Candide sees text
   on a screen: no structured questions, no review. See the Herdr design for what it is good at.
3. *The agents' own sub-agents.* They exist already, in one project and one context, and you cannot see or
   steer them one by one.

## Not in it

- Reviewing (Keep/Drop) a worker of another project happens in that project's window; here you can read its
  chat and merge or discard it.
- Workers on other machines: the Herdr design.
- Workers survive only as past sessions when Candide closes; the ones of other projects as worktrees there.
