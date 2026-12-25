# An agent on another machine

Asked 2026-12-25 (backlog: "a real ACP agent over ssh, which would bring questions, diffs and the Keep/Drop review to
other machines"). The decisions below were left to the one who built it; the user has not reviewed them yet.

## What it is

    "+" > Runs on: Another machine > box:~/prog/project

The agent works on `box`, in a git worktree of the clone that is there, and shows in the Agents panel like any other: its chat,
its questions, its diffs, Review with Keep and Drop, Merge, Discard. When Candide closes or the connection is lost, the
conversation can be continued.

## How

1. *The conversation* is ACP over the stdin and stdout of `ssh box …`, as for an agent here.
2. *The files.* Candide pushes this project's commit to the clone on `box` (`git push`, a branch `agent/claude-box-1-3f9a2c`)
   and makes a worktree of it there. Here, it makes the usual worktree, `.candide/worktrees/claude-box-1`: the **mirror**.
3. *After each turn*, and before a review, a merge or a pull request, the agent's files are brought into the mirror: a commit of all
   that is there, made with an index of its own (the agent's index and branch are not touched), then `git fetch`.
4. *A Drop*, or an edit saved in a review tab, is written in the mirror and sent as a patch that `git apply` puts on the agent's files.
   When the agent changed those lines meanwhile, it is refused and the mirror shows the agent's file again.

So review, merge, leftovers and pull requests are the code that was there: they read a worktree on this disk.

Which copy a mirror belongs to is kept in this repository's `.git/config`, in the section of its branch: never in a file a
project can ship, and it goes when the branch goes.

## Decisions

- **The folder is a clone of the project open here.** Refused when the two share none of the last 5000 commits: a push would
  publish one project in another. A folder that is not a repository is refused, nothing is cloned.
- **Like a local worktree, it starts from the last commit**: changes not committed here are not there.
- **Candide's tools are left out**, and the agent is told so. They would answer for this machine (its compilers, its processes)
  on files that are elsewhere, and a reverse tunnel opens a door from that machine into this one, which outlives the session when the
  user's ssh shares one connection. Left in the backlog.
- **The agent never reads or writes a file here**: Candide says it has no file access to offer, and refuses if asked anyway.
- **No password prompt**: `BatchMode`. An unknown host or a password needed is said, with the command to run once in a terminal.
- **Neither the user's keys nor their display go along** (`-a -x`), whatever their ssh configuration says.
- **What is checked before ssh sees it**: a host is letters, digits, `.`, `_`, `-`, with an optional `user@`, and does not begin
  with `-`; a folder begins with `/` or `~/` and has no control character nor backslash. Ports, keys and jumps are the
  business of `~/.ssh/config`. Every remote command is one fixed script; what varies is passed as quoted arguments.
- **The agent's program** is looked for on that machine: in the PATH of a login shell and where npm, uv and opencode put programs;
  else `npx` runs the version of Claude Code's adapter that Candide uses here. It must be logged in there. It is looked for from `/`,
  without the relative folders of the PATH nor those inside the project, and `npx` runs in `/`: a `node_modules/.bin` or a `.npmrc` of the
  project decides nothing.
- **Git in the mirror runs no hook, no filter, no merge driver** (`plugins/git_guard.py`): `core.hooksPath = .githooks` or a filter's
  `./tools/clean` of the user's configuration would be files the other machine sent. This holds for the review, the commit before a merge,
  the merge into the user's folder, the push of a pull request, and `gh`. Candide's git commands on the other machine are the same
  (`_script` in `agents/remote.py`): the agent may have written those files, and nobody was asked. Git LFS is a filter: its files are
  pointers in both copies, and the chat and Merge say which.
- **A lost connection** is noticed within a minute (`ServerAliveInterval`), and said. "Continue" in the ⋯ menu takes the conversation up again
  (`session/load`) in the same worktree; so does "+" after a restart. It works for a local session that ended too.
- **A worker elsewhere**: `agents.start(task, machine="box", folder="~/prog/project")`. It always asks the user, with the machine and the
  folder first in the question, also in a session on auto-approve.
- **Discard** removes the copy there as well. When the machine cannot be reached it is removed here, and what stays there is named.

## Not in it

- Windows on the other side: the scripts are for `sh`.
- Large files the agent makes and git does not ignore are copied after each turn.
- Submodules: only what git itself fetches. Git LFS files: their pointers, since LFS is a filter.
