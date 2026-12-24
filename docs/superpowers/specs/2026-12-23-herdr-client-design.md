# Herdr in Candide: terminals that stay, here and on other machines

Asked 2026-12-22 and 23: a Herdr client in Candide, and "could we use it to start agents on remote machines?"
Built 2026-12-23; the user has not reviewed it yet. Written against `hc` 0.1.14.

## Answer

Yes. [herdr-core](https://github.com/herdrdev/herdr-core) (`hc`) keeps terminals alive on this computer and on any
machine reached over ssh. Candide asks it to run Claude Code, opencode or Vibe in a folder over there, and shows
that terminal in a tab. The agent goes on when Candide closes, the laptop sleeps or the link drops.

## What it is

A **Herdr** panel, there when `hc` is installed: machines, and under each its terminals with their status (working,
needs you, done, error). Double-click opens one in the Terminal panel. "+" starts an agent or a shell on a machine,
in a folder, with a task. "⋯" adds a machine: `hc machine add` runs in a terminal tab, since ssh may ask for a
password and `hc` asks before it installs itself there. The status bar says when a terminal needs you or is done.

| | Agents panel (ACP) | Herdr panel |
|---|---|---|
| Where | this computer | any machine |
| Candide closes | the agent stops, its conversation can be continued | the agent goes on |
| Questions, diffs, Keep/Drop | yes | no: it is a terminal |
| Candide's tools (build, tests, symbols) | yes | no |
| Which agents | those that speak ACP | any terminal program |

The work of a remote agent comes back through git: it commits in the clone over there and pushes a branch.

## Rules

- **No agent gets it.** There is no `herdr.*` command: whoever drives `hc` runs commands on all your machines.
- **Candide does not start Herdr by itself.** It connects when a core already runs (its socket is there), or when
  you press "+" or "Connect".
- Candide ends only what you tell it to end, and asks first. Closing its tab leaves the terminal running.

## Approaches

1. *One `hc connect` a call, and one that listens* (picked). The JSON-RPC lines `hc` documents, the same on every
   system, no socket code. A call takes a few milliseconds.
2. *The socket directly.* Faster, but a named pipe on Windows and rules for where the socket is.
3. *The `hc` commands' text.* Meant for people; it may change.

Attaching runs `hc attach` in Candide's own terminal: the framed protocol for screens is Herdr's business.

## Left

- An ACP agent on another machine (`ssh box opencode acp` in a worktree there) would bring questions, diffs and
  review to remote agents. It needs file reading and git over ssh, and dies with the link.
- A manager agent (see its design) using remote workers: only with that.

Done 2026-12-25: a failed test, an issue or the selected lines given to an agent in a terminal, by `terminal.send`, which refuses
while the agent asks something. Only programs that say their status are offered, never a shell: it would run the lines.
