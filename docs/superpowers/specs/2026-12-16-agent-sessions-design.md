# Agent sessions: Claude Code and opencode inside Candide

Status: design, 2026-12-16. Decided with the user in conversation; points marked *(Claude's call)*
were filled in by Claude and are open to correction.

## Intent

Today the user runs Claude Code and opencode in terminal panes next to Candide (Herdr). The point
of bringing them inside is not a nicer prompt box: **Candide must shape what the agents know and
do.** It tells them about its tooling (build, tests, symbol graph, module map, diagrams, every
command) and gives them context, and it sees and controls what they change.

This is the first concrete step of the architecture spec's "agents are peers"
(docs/superpowers/specs/2026-11-30-candide-architecture-design.md, section Agents): agents call
Candide's commands over MCP, and their edits come back as changes the user reviews.

## Goals

- An **Agents panel** where the user opens sessions with Claude Code or opencode, prompts them,
  and follows what they do: replies, tool calls, edits, permission requests.
- **Several sessions at once**, of either agent, in parallel (user).
- An **auto (yolo) mode** per session: permission requests are granted without asking (user).
- **Prompt injection** (user): each session gets Candide's MCP server and a preamble that tells the
  agent what Candide's tools are for and when to use them, plus the user's current file and
  selection.
- **Isolation for parallel work**: a session works either in the opened folder or in its own git
  worktree on a new branch, chosen when the session opens (user approved the split).

## Non-goals (this version)

- CRDT co-editing of agent edits (the architecture spec's later step).
- Candide running its own model loop; only external agents over ACP.
- A terminal widget, or embedding the agents' own text UIs.
- Agents beyond Claude Code and opencode, though the protocol makes adding Codex, Gemini CLI and
  others a matter of one entry each.

## Anti-goals

- An agent acting without the user seeing it: every tool call, edit and permission decision shows
  in the session's transcript, auto mode included.
- Two parallel agents silently trampling each other's files or builds.
- Setup chores: the user should not have to write MCP configs or instructions files by hand.

## Approaches considered

- **A. One client for the Agent Client Protocol (ACP)**, Zed's protocol, spoken by `opencode acp`
  and by Zed's Claude Code adapter (built on Claude's agent SDK). Structured messages give every
  lever: MCP servers per session, permission requests, tool-call and edit events, optional file
  reads/writes through the client. One panel serves every ACP agent. **Chosen by the user.**
- B. A terminal widget running the agents' own UIs: PRISM has no terminal, injection only through
  files (CLAUDE.md, MCP config), edits seen only on disk.
- C. Each agent's native API (Claude's Python agent SDK, opencode's HTTP server): richer per agent,
  but two integrations to build and keep up.

## How it works

### Agents and how they start

An agent is data: a name, the command that starts its ACP server, and how to check it is
installed. *(Claude's call: a `[[agents]]` table in a TOML file, like the language files, so a new
ACP agent is one entry.)*

- opencode: `opencode acp`.
- Claude Code: Zed's adapter (npm package `@agentclientprotocol/claude-agent-acp` (formerly `@zed-industries/claude-code-acp`), bin `claude-agent-acp`), run with Node.
  basedpyright is a Candide dependency and brings Node through `nodejs-wheel`, so Node is always
  there. *(Claude's call: the adapter is installed on demand into Candide's tools folder, at a
  pinned version, the same way debugpy and language servers are; the package name and pin live in
  the agents file so a rename is a one-line change.)* Claude Code itself must be logged in; a
  missing login shows the adapter's own message in the session.
- A missing agent: one line in the session saying what to install, as for a missing language
  server.

The ACP client is the official Python SDK, `agent-client-protocol` on PyPI. Each session is one
agent process over stdio, driven from a worker thread; events reach the panel through `core.post`.

### What Candide injects

At `session/new`:

- **MCP:** Candide's own MCP server (src/candide/mcp_server.py: streamable HTTP on 127.0.0.1 with
  a bearer token), passed as an HTTP MCP server with its Authorization header. Every
  `core.commands` command is a tool.
- **Preamble:** generated from the command registry, grouped by plugin: what the tools are and when
  to prefer them ("build and test with meson.build / meson.test, not by hand"; "draw a design
  with diagram.show"; "find callers with the symbol graph"). *(Claude's call: sent as the first
  part of the first prompt, since ACP has no portable system-prompt field; agent-specific hooks
  such as Claude's appended system prompt are used where the adapter offers them.)*
- **Context per prompt:** the file and selection of the active editor in the panel's window at
  send time, as ACP resource links, plus anything the user drags in.

### Where a session works

Chosen in the "New session" popup: agent, place, auto mode.

- **This folder:** the agent works in the opened workspace; its edits land directly. Candide's MCP
  server is the window's own.
- **Own worktree** (default as soon as another session is already editing the folder):
  `git worktree add` on a new branch `agent/<agent>-<n>` from the current HEAD, under
  `.candide/worktrees/<name>` *(Claude's call; ignored by .candide/.gitignore)*. Candide opens a
  headless core on that worktree with its own MCP server, so the agent's tools (build, tests,
  facts) act on the worktree, never on the user's copy; its build folders live in the worktree.
  The session tab shows the worktree's diff against the user's branch, with **Merge into my
  branch** and **Discard** (remove the worktree and its branch, after a confirmation).
  *(Claude's calls:)*
  - Merge first commits whatever the agent left uncommitted in the worktree ("agent: <session>"),
    then runs `git merge --no-ff` of the agent branch into the user's current branch. It is
    refused with a message when the user's tree has uncommitted changes in the same files.
  - A merge conflict aborts the merge (`git merge --abort`) and lists the conflicting files in the
    session; the user resolves by asking the agent to rebase, or merges by hand.
  - **Worktrees outlive the window.** Transcripts are memory-only, but worktrees and branches stay on
    disk. Reopening the folder lists leftover `agent/*` worktrees in the Agents panel, each with
    Merge and Discard. Closing the window stops every agent process and its MCP server.
  - The worktree's core is the same `open_workspace` without a window: plugins, facts and the
    watcher load as usual, language servers start only when a tool needs them.
    `simplify:` one full core per worktree; a lighter agent core if memory shows it matters.

A folder that is not a git repository offers only "this folder". The workspace trust gate applies:
no agent session in an untrusted folder.

### Candide's tools over MCP

Today the MCP server is started only by tests, and it refuses every mutating command ("needs the
user's approval"). This work changes both. *(Claude's call, from the builder check:)*

- Each session gets **its own MCP endpoint and token** (one server per core, one token per
  session), so a tool call is known to come from that session.
- A **read-only** command runs at once.
- A **mutating** command (build, test, setup, git writes...) asks through the same permission card
  as the agent's own requests; in auto mode it runs at once and the card shows "auto". This
  replaces the blanket refusal.
- Commands already run on a worker thread when called from the palette; MCP calls run the same
  way, so no new threading rule.

### Permissions and auto mode

ACP `session/request_permission` becomes a card in the transcript: the tool, its arguments, and
the agent's options (allow once, allow always, reject). In auto mode Candide answers "allow" at
once and the card still shows, marked "auto". Auto mode is a switch on the session tab, so it can
be turned on or off mid-session. *(Claude's call: auto is off by default; trusting the folder is the only gate, with no extra
confirmation when auto is switched on. A worktree session checks the trust of the opened folder.)*

### The panel

```
┌ Agents ────────────────── [Claude 1] [opencode 1] [+] ┐
│ worktree agent/claude-1 · auto ● · 3 files changed  ⋯ │
│ you: add a test for the tidy cycle guard              │
│ Claude: reading tidy.cpp …                            │
│  ▸ tool  meson.test  ✓ 256 passed                     │
│  ▸ edit  tests/test_node_tidy.cpp  +24  [diff]        │
│  ⚠ wants to run: git commit …   [Allow] [Deny]        │
│ ┌──────────────────────────────────────────────────┐  │
│ │ prompt…                                 ⏎ Send   │  │
│ └──────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────┘
```

- One tab per session; the header line shows where it works, the auto switch, and the change
  count; ⋯ holds Merge, Discard, Stop and Close.
- Replies render as Markdown (PRISM's markdown view, as the preview uses).
- Tool calls and edits are one-line cards that expand; an edit's [diff] opens a diff tab (the git
  window's diff tabs), and a file link opens the file.
- A running turn can be cancelled (ACP `session/cancel`); Stop ends the agent process.
- *(Claude's call: the panel docks on the right, like Changes; layout version bumps.)*

### Edits

Edits are seen on disk: the workspace watcher (or the worktree's) reports changed files, and
ACP tool-call events name the files an edit touched. *(Claude's call: Candide advertises ACP file
reads, so agents read unsaved buffers, but not file writes in this version: whether Claude's
adapter would use them is unconfirmed, and disk writes must be handled anyway.)* An open file an
agent changes is reloaded the way an outside change is today.

## Constraints

- Python, on prism-gui; plugin entry point like the others (`candide.plugins`).
- The ACP SDK and the Claude adapter are new dependencies; the adapter is installed on demand,
  not at pip install time.
- Everything an agent can do goes through the session's permission flow or Candide's own commands;
  no new back door.
- Session transcripts are kept in memory only *(Claude's call; resuming sessions is later, ACP has
  `session/load` for agents that support it)*.

## Left to the builder

- The exact preamble wording, kept short and generated from the registry.
- How the panel lays out cards with PRISM's widgets (list rows vs a text view).
- Process lifetime details: the agent's stderr goes to the Output hub; a crashed agent ends its
  session with a message.
