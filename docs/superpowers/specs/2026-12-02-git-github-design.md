# Git and GitHub in Candide

## Intent

The user wants the everyday git loop inside Candide: pull, see what upstream changed, see their own
changes, commit, push. Then GitHub: see the open pull requests, check one out, open a PR from local
changes. "A bit of all, but the basics first." Today Candide shows no git state at all.

It also serves the agent design: an agent's edits land in a worktree, and seeing changed files and
lines at a glance is how the user will follow what an agent touched.

## Goals

Part 1, git:

1. State at a glance: branch, upstream, ahead/behind in the status bar; changed and untracked files
   marked in the file tree; changed lines marked in the editor's margin (against HEAD, including
   unsaved edits).
2. A **Changes** panel: local changes (staged and not), incoming commits (on the upstream, not
   here), each opening its diff in a read-only tab.
3. Actions: fetch, pull, push, stage / unstage a file or all, commit with a message.

Part 2, GitHub:

4. The open pull requests of the repository (number, title, author, branch, draft, CI state).
5. Check out a PR.
6. Create a PR from the current branch: title, body, base; the dialog shows exactly where it goes
   (`fork-owner:branch → upstream/repo:base`) before creating it.

Delivered in that order (1+2+3, then 4-6); part 1 is usable alone.

## Non-goals (for now)

- Conflict resolution UI (conflicted files are listed; the user edits them and stages).
- Blame, history graph, interactive rebase, stash, submodules, worktree management.
- Discarding changes from the UI (destructive; later, behind a confirmation).
- Reviewing a PR inline (comments next to the code), GitLab, Gitea.
- The browser (Pyodide) build: no subprocess there, like LSP and Meson.

## Anti-goals

- The window freezing while git or the network works.
- A command hanging on a credential prompt nobody can see.
- Force-push, reset or anything that loses work, offered by a click.
- A PR opened against the wrong repository (a fork's branch pushed to upstream).

## Approaches

- **A. The `git` and `gh` command lines, machine-readable output (chosen).** Uses the user's own
  config, SSH keys, credential helpers, `pull.rebase` setting and `gh auth`. Candide already runs
  commands through `core.runner.Runner` (Meson). No new dependency, no token stored.
- B. A git library (pygit2 needs libgit2; dulwich is pure Python but weak on pull, merge and
  credentials). Rejected: re-implements what the user's git already does, worse.
- C. GitHub REST/GraphQL from Python. Rejected: Candide would hold a token; `gh` already has one.

## Design

### Model: `plugins/git_model.py` (pure parsing) and `plugins/git.py` (plugin)

- `git status --porcelain=v2 --branch -z` → `GitStatus(branch, upstream, ahead, behind,
  files: list[FileChange(path, staged: str, unstaged: str, kind)])`, kind ∈ modified, added,
  deleted, renamed (with the old path), untracked, conflicted. Pure parser, tested on captured output.
- Incoming: `git log -z --format=%H%x00%an%x00%at%x00%s HEAD..@{u}` → `Commit(sha, author, time,
  subject)`; outgoing likewise with `@{u}..HEAD`.
- Diffs: `git diff [--cached] -- path`, `git show --format= <sha>`; untracked files show as all added.
- Line changes for the margin: `git show HEAD:path` (cached per path until HEAD moves) diffed
  against the buffer's text with `difflib` → `LineChange(first, count, kind)`, kind ∈ added,
  modified, deleted (a deletion marks the line after it).
- Refresh: status after any workspace change (the existing watcher's notifications, debounced
  ~300 ms) and after every git command Candide runs. A background `git fetch` on opening and every
  5 minutes keeps "incoming" honest; its failure is one status line, not a dialog. `git` missing or
  the folder not a repository: the plugin stays off (no panel, no marks).
- Every command runs with `GIT_TERMINAL_PROMPT=0` (and `GCM_INTERACTIVE=never`): a credential
  prompt fails fast with git's message in the status line and the output panel.

### Actions as commands

`git.fetch`, `git.pull` (plain `git pull`: the user's own merge/rebase setting), `git.push` (no
upstream yet: `git push -u <remote> HEAD`, the remote picked in a small popup, `origin` first),
`git.stage(path)`, `git.unstage(path)`, `git.stage_all`, `git.commit(message)`. Registered in the
command registry, so the palette, the console and agents get them. Output goes to the output hub
(a "Git" channel next to Build). Pull leaving conflicts: the conflicted files are listed first in
Changes, and the status line says so.

### Window

- Status bar: `main ↑2 ↓3`; clicking it runs fetch.
- File tree: a status letter after the name (M, A, D, R, U, ?) in the tree's secondary text, and a
  colour if the PRISM tree supports a row colour (else the letter alone).
- Editor margin: a thin bar per changed line (green added, blue modified, a red notch where lines
  were deleted).
- Changes panel (a right-area tab, like the Meson panel): sections Staged, Changes, Incoming; a
  commit message field and Commit button at the top; Pull, Push, Fetch buttons. Clicking a file or
  commit opens its diff as a read-only tab (`diff: path`), coloured as a diff.

### GitHub (part 2)

- `gh pr list --json number,title,author,headRefName,isDraft,statusCheckRollup` → a Pull Requests
  section in the Changes panel; `gh pr checkout N` on a row's button.
- Create: `gh repo view --json nameWithOwner,isFork,parent` tells fork from upstream. The dialog
  (title, body, base, draft) shows the target; the branch is pushed to the user's own remote
  (`-u`) and the PR opened with `gh pr create --repo <upstream> --head <owner>:<branch>`.
- `gh` missing or not logged in: the section says so, with the command to run.

## PRISM needs (to check before planning)

- Editor margin markers per line (kind → colour). If `set_marks` cannot draw in the gutter, a
  small `doc.set_line_markers([(block, kind)])` binding.
- A tree row's secondary text or colour, for the status letter.
- A "diff" highlighting language (added/removed/hunk lines), or colouring the diff tab with marks.

## Left to the builder

Exact panel layout and wording, debounce and fetch intervals, how many incoming commits to list
(cap ~200), the diff tab's reuse (one tab per file, replaced), keyboard shortcuts.
