# Agent Sessions (Claude Code + opencode over ACP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An Agents panel in Candide that runs Claude Code and opencode sessions in parallel over the Agent Client Protocol, gives them Candide's tools over MCP plus a preamble, and keeps each in this folder or its own git worktree.

**Architecture:** Agents are data (`src/candide/agents/*.toml`). One `AgentSession` per agent process speaks ACP through the official Python SDK on its own asyncio thread and reports plain event dataclasses. Each session has its own MCP server (`mcp_server.start_mcp` with an `approve` callback) on the core it works on: the window's core, or a windowless core opened on its worktree. The panel turns events into a transcript and cards.

**Tech Stack:** Python ≥3.11, prism-gui, `agent-client-protocol` (PyPI, ≥1.1, module `acp`, asyncio), `nodejs-wheel-binaries` (Node + npm for the Claude adapter), MCP server already in `mcp_server.py`, git CLI.

**Spec:** docs/superpowers/specs/2026-12-16-agent-sessions-design.md

## Global Constraints

- Every tool call, edit and permission decision shows in the session transcript, auto mode included (spec anti-goal).
- Auto mode is off by default; it is a per-session switch that can change mid-session.
- No agent session in an untrusted folder (`core.trust.Trust().trusts(root)`); a worktree session checks the opened folder.
- Mutating commands over MCP: refused when no `approve` callback (today's behaviour), otherwise asked through `approve`; read-only commands run at once.
- Claude adapter: npm `@agentclientprotocol/claude-agent-acp`, pinned `0.118.1`, bin `claude-agent-acp`, installed on demand under `core.tools.tools_dir() / "npm"`; opencode: `opencode acp`.
- Worktrees: path `<root>/.candide/worktrees/<agent>-<n>`, branch `agent/<agent>-<n>`, from the current HEAD.
- Transcripts live in memory only; worktrees and branches stay on disk.
- Advertise ACP `fs.readTextFile=True`, `fs.writeTextFile=False`, `terminal=False`.
- Send an HTTP MCP server only if the agent's `initialize` says `agent_capabilities.mcp_capabilities.http`; else no Candide MCP for that session and one line in the transcript saying so.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; commit with explicit paths.
- Tests run on Coder: `cd ~/candide && PYTHONPATH=~/PRSIM/builddir/python .cvenv/bin/python -m pytest <path> -q`, one run at a time, foreground; new deps installed into `.cvenv` with `uv pip install`.

## Review Focus

- An agent process that dies mid-turn (crash, killed, bad login): the session ends with a message, pending permission cards and MCP approvals resolve as denied, nothing hangs. → Task 2 test `test_agent_exit_mid_turn_ends_the_session`.
- Closing the window or stopping a session while a permission card or an MCP approval waits: the waiting thread is released (denied), the agent and its MCP server stop. → Task 6 test `test_close_releases_pending_approvals`.
- A second "this folder" session while one is already editing: the popup defaults to a worktree; picking "this folder" anyway is allowed. → Task 6 test `test_second_session_defaults_to_worktree`.
- Agent not installed or not logged in: one line in the session saying what to do, no traceback in the panel. → Task 1 test `test_missing_agent_names_what_to_install`, Task 2 test `test_agent_error_on_initialize_shows_its_message`.
- Merge while the user has uncommitted changes in a file the agent changed: refused with the file names; no partial merge left. → Task 5 test `test_merge_refused_when_user_changed_the_same_file`.

---

### Task 1: Agents as data, and installing the Claude adapter

**Files:**
- Create: `src/candide/agents/__init__.py`, `src/candide/agents/claude.toml`, `src/candide/agents/opencode.toml`, `src/candide/core/agents.py`
- Modify: `pyproject.toml` (deps `agent-client-protocol>=1.1`, `nodejs-wheel-binaries`; package data includes `agents/*.toml` the way `languages/*.toml` are)
- Test: `tests/core/test_agents.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class AgentSpec: name: str; title: str; command: tuple[str, ...]; npm: str = ""; system_prompt: bool = False`
    (`npm` = "package@version" to install; `command[0] == "{npm-bin}"` means the installed npm bin named by `command[1]`; `system_prompt` = the agent takes ACP `session/new.systemPrompt`)
  - `load_agents() -> list[AgentSpec]` (bundled `src/candide/agents/*.toml`, sorted by name; unknown keys raise `ValueError` naming the file)
  - `class AgentMissing(str)` — a message saying what to install
  - `resolve_command(spec: AgentSpec, which=shutil.which) -> list[str] | AgentMissing`
  - `install_agent(spec: AgentSpec, run: Run = subprocess.run) -> None` (raises `core.tools.InstallError`)

TOML contents (exact):

```toml
# claude.toml
name = "claude"
title = "Claude Code"
command = ["{npm-bin}", "claude-agent-acp"]
npm = "@agentclientprotocol/claude-agent-acp@0.118.1"
system_prompt = true
```
```toml
# opencode.toml
name = "opencode"
title = "opencode"
command = ["opencode", "acp"]
```

- [ ] **Step 1: Write the failing tests** (`tests/core/test_agents.py`)

```python
def test_bundled_agents_are_claude_and_opencode():
    names = [a.name for a in load_agents()]
    assert names == ["claude", "opencode"]
    claude = next(a for a in load_agents() if a.name == "claude")
    assert claude.npm == "@agentclientprotocol/claude-agent-acp@0.118.1" and claude.system_prompt

def test_missing_agent_names_what_to_install():
    opencode = next(a for a in load_agents() if a.name == "opencode")
    missing = resolve_command(opencode, which=lambda _: None)
    assert isinstance(missing, AgentMissing) and "opencode" in missing

def test_npm_agent_resolves_to_node_and_the_installed_bin(tmp_path, monkeypatch):
    # after install_agent with a fake npm run that creates the bin script, resolve_command
    # returns [<node executable>, <tools_dir>/npm/node_modules/.bin/claude-agent-acp or its JS entry]
    ...
def test_npm_agent_not_installed_is_missing():
    claude = next(a for a in load_agents() if a.name == "claude")
    assert isinstance(resolve_command(claude), AgentMissing)   # fresh XDG_DATA_HOME from conftest

def test_unknown_key_in_an_agent_file_is_an_error(tmp_path): ...
```

- [ ] **Step 2: Run them on Coder; expect ImportError (module missing).**
- [ ] **Step 3: Implement `core/agents.py`.** Parse with `tomllib`, like `core/languages.py`'s `_load`. Node and npm come from `nodejs_wheel` (dependency `nodejs-wheel-binaries`; read the installed package for the function that runs npm and the path of the node binary). `install_agent` runs `npm install --prefix <tools_dir()/npm> <spec.npm>` through `run` and raises `InstallError` on failure. Resolve the bin through `node_modules/.bin/<name>` on POSIX and the package's JS entry run with node on Windows.
- [ ] **Step 4: Tests pass.**
- [ ] **Step 5: Commit** `feat(agents): agents as data; install the Claude ACP adapter on demand`.

---

### Task 2: AgentSession — one ACP client per agent process

**Files:**
- Create: `src/candide/agents/session.py`, `src/candide/agents/events.py`
- Test: `tests/agents/fake_agent.py` (an ACP agent built with the `acp` SDK's agent side), `tests/agents/test_session.py`

**Interfaces:**
- Consumes: `AgentSpec`, `resolve_command` (Task 1).
- Produces (`events.py`, frozen dataclasses):
  - `MessageChunk(text: str)`, `ThoughtChunk(text: str)`
  - `ToolCall(id: str, title: str, kind: str, status: str, paths: tuple[str, ...], diffs: tuple[Diff, ...])` — sent for `tool_call` and every `tool_call_update` (merged state, so the panel replaces by id); `Diff(path: str, old: str | None, new: str)`
  - `PermissionAsk(id: int, title: str, options: tuple[tuple[str, str, str], ...], auto: bool)` — options `(option_id, name, kind)`
  - `TurnEnded(stop_reason: str)`, `SessionEnded(message: str)`, `Notice(text: str)`
- Produces (`session.py`):
  - `class AgentSession:`
    - `__init__(self, spec: AgentSpec, cwd: Path, on_event: Callable[[object], None], *, auto: bool = False, mcp: tuple[str, str] | None = None, preamble: str = "", read_file: Callable[[Path], str | None] = lambda p: None)` — `mcp` = (url, token)
    - `start() -> None` (spawns the process and runs initialize + new_session on its thread; failures arrive as `SessionEnded`)
    - `prompt(text: str, files: list[tuple[Path, str]] = []) -> None` (files = (path, selection or "") → resource links; one turn at a time: a prompt during a turn raises `RuntimeError`)
    - `answer(ask_id: int, option_id: str | None) -> None` (None = cancelled)
    - `auto` property, settable at any time
    - `cancel() -> None`, `stop() -> None` (idempotent; denies pending asks)

Behaviour pinned by the spec and research:
- Its own daemon thread runs an asyncio loop (like `lsp/session.py`), `acp.spawn_agent_process`. `on_event` is called on that thread; callers post to the UI.
- `initialize(protocol_version=acp.PROTOCOL_VERSION, client_capabilities=fs read True / write False, terminal False)`.
- `new_session(cwd=str(cwd.resolve()), mcp_servers=[HttpMcpServer(type="http", name="candide", url=url, headers=[HttpHeader(name="Authorization", value=f"Bearer {token}")])] if mcp and agent_capabilities.mcp_capabilities.http else [])`; if `mcp` was given but http is not supported, emit `Notice("this agent cannot reach Candide's tools (no HTTP MCP)")`.
- Preamble: `system_prompt={mode: "append", content: [text]}` when `spec.system_prompt`, else prefixed to the first prompt's text.
- Permission in auto: answer the first `allow_once` option at once and emit `PermissionAsk(..., auto=True)`; otherwise emit `PermissionAsk(auto=False)` and await `answer`.
- `read_text_file` returns `read_file(path)` if not None, else the file on disk (honouring `line`/`limit`).

- [ ] **Step 1: Write `fake_agent.py`**: an ACP agent (stdio) that on `initialize` advertises `mcp_capabilities.http=True` unless env `FAKE_NO_HTTP=1`; records `new_session`'s mcp servers and system prompt and, on each prompt, streams `agent_message_chunk` "echo: <prompt text>" plus "mcp: <url or none>" and "system: <system prompt or none>"; when the prompt contains "edit", emits a `tool_call` (kind edit, diff a.txt old "x" new "y"), then `request_permission` with allow_once/reject_once and reports the chosen option as a chunk; when it contains "die", exits the process; when env `FAKE_FAIL_INIT=1`, errors `initialize` with "please log in".
- [ ] **Step 2: Write the failing tests** (`tests/agents/test_session.py`, `pytest.mark.timeout(30)`, a `wait_for` helper like `tests/dap/test_dap_session.py`)

```python
def test_prompt_streams_the_reply_and_ends_the_turn(rig):
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "echo: hello" in rig.text()

def test_mcp_and_preamble_reach_the_agent(rig_with_mcp):            # system_prompt spec
    ...assert "mcp: http://127.0.0.1:" in text and "system: PREAMBLE" in text

def test_preamble_goes_in_the_first_prompt_without_system_prompt(...): ...
def test_no_http_mcp_gives_a_notice(...): ...                        # FAKE_NO_HTTP=1
def test_permission_waits_for_the_answer(rig):
    rig.session.prompt("edit")
    ask = rig.wait_for(PermissionAsk); assert not ask.auto
    rig.session.answer(ask.id, "reject")
    rig.wait_for(TurnEnded); assert "chose: reject" in rig.text()
def test_auto_answers_allow_once_and_still_reports(rig_auto): ...   # ask.auto is True
def test_tool_call_carries_its_diff(rig): ...                       # Diff("a.txt", "x", "y")
def test_agent_exit_mid_turn_ends_the_session(rig): ...             # "die" → SessionEnded, a later answer() is a no-op
def test_agent_error_on_initialize_shows_its_message(...): ...      # SessionEnded with "please log in"
def test_stop_denies_a_pending_ask_and_ends_the_process(rig): ...
```

- [ ] **Step 3: Run on Coder; expect ImportError.**
- [ ] **Step 4: Implement `events.py` and `session.py`** to the interface above.
- [ ] **Step 5: Tests pass; run the whole suite once.**
- [ ] **Step 6: Commit** `feat(agents): an ACP client session with events, permissions and auto mode`.

---

### Task 3: MCP per session, mutating commands through approval

**Files:**
- Modify: `src/candide/mcp_server.py`
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Produces: `start_mcp(core: Core, port: int = 0, approve: Callable[[CommandInfo, dict], bool] | None = None) -> tuple[str, str]` — unchanged when `approve` is None. With `approve`: a mutating command calls `approve(info, arguments)`; it runs on True and returns `"refused by the user"` on False. A read-only command runs at once. A tool call never blocks the server's event loop: run the command and `approve` in a worker thread (e.g. `anyio.to_thread.run_sync`).

- [ ] **Step 1: Failing tests** in `tests/test_mcp_server.py`, with the existing real-server pattern: `test_mutating_command_runs_when_approved`, `test_mutating_command_refused_when_denied` (result text "refused by the user", command not run), `test_mutating_still_refused_without_approve` (today's text unchanged), `test_a_waiting_approval_does_not_block_other_calls` (a read-only call completes while another call's `approve` waits on an Event).
- [ ] **Step 2: Run; expect failures** (unexpected keyword `approve`).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Tests pass.**
- [ ] **Step 5: Commit** `feat(mcp): mutating commands ask an approve callback`.

---

### Task 4: The preamble

**Files:**
- Create: `src/candide/agents/preamble.py`
- Test: `tests/agents/test_preamble.py`

**Interfaces:**
- Produces: `preamble(commands: list[CommandInfo], place: str) -> str` — `place` is `"folder"` or `"worktree"`. It opens with one line on Candide (an IDE whose tools are available as MCP tools named `candide`...), then one section per command prefix (the part before the first "."), each listing its commands with the first line of `doc`, then the hints of the prefixes present. In a worktree it says the agent works on its own branch, and the user merges it.
- Hints (exact, data in a dict, used only when that prefix has commands):
  - `meson`: "Configure, build and test with the meson.* tools, not by running meson or ninja yourself: their results show in the user's Build panel."
  - `diagram`: "To show a design, draw it with diagram.show (Mermaid flowchart or classDiagram); link boxes to code with click Id \"path#symbol\"."
  - `graph`: "To find callers, callees or a module's dependencies, ask the graph.* tools before searching text."
  - `git`: "Leave commits to the user unless asked."

- [ ] **Step 1: Failing tests:** every command name appears; a prefix's hint appears only when it has commands; the worktree sentence appears only for `"worktree"`; the preamble of the real registry from `open_workspace(tmp_path)` stays under 6000 characters.
- [ ] **Step 2: Run; fail.** **Step 3: Implement.** **Step 4: Pass.**
- [ ] **Step 5: Commit** `feat(agents): a preamble generated from Candide's commands`.

---

### Task 5: Worktrees for agent sessions

**Files:**
- Create: `src/candide/agents/worktree.py`
- Test: `tests/agents/test_worktree.py` (real git; `git init -b main`, set user.name/email locally)

**Interfaces:**
- Consumes: `plugins/git.py`'s `Git(root)` (`_run(argv, timeout) -> (code, out, err)`; use the same `-c` safety flags and environment by calling through it).
- Produces:
  - `@dataclass(frozen=True) class AgentWorktree: name: str; path: Path; branch: str`
  - `create(root: Path, agent: str) -> AgentWorktree` (n = the smallest free number; `git worktree add -b agent/<agent>-<n> <root>/.candide/worktrees/<agent>-<n> HEAD`)
  - `leftovers(root: Path) -> list[AgentWorktree]` (from `git worktree list --porcelain`, those on `agent/*` branches under `.candide/worktrees`)
  - `changed_files(root: Path, wt: AgentWorktree) -> list[str]` (committed on the branch since the merge base plus uncommitted in the worktree)
  - `merge(root: Path, wt: AgentWorktree, session: str) -> tuple[bool, str]`
  - `discard(root: Path, wt: AgentWorktree) -> tuple[bool, str]` (`worktree remove --force`, then `branch -D`)

Merge, in this order (spec): refuse if the user's tree has uncommitted changes in any of `changed_files` (message names them); in the worktree, `add -A` + `commit -m "agent: <session>"` if anything is uncommitted; in root, `merge --no-ff agent/<...>`; on conflict, `merge --abort` and return the conflicting files.

- [ ] **Step 1: Failing tests:** `test_create_makes_a_branch_and_folder` (two creates → `-1` and `-2`), `test_leftovers_lists_agent_worktrees_only`, `test_merge_commits_leftover_work_then_merges` (file appears in root, merge commit exists), `test_merge_refused_when_user_changed_the_same_file` (root unchanged, no MERGE_HEAD), `test_conflict_aborts_and_names_the_files`, `test_discard_removes_folder_and_branch`, `test_not_a_repository_raises` (`create` raises `ValueError`).
- [ ] **Step 2: Run; fail.** **Step 3: Implement.** **Step 4: Pass.**
- [ ] **Step 5: Commit** `feat(agents): git worktrees for agent sessions, merge and discard`.

---

### Task 6: Sessions — wiring a session to its core, MCP server and approvals

**Files:**
- Create: `src/candide/agents/sessions.py`, `src/candide/plugins/agents.py`
- Modify: `pyproject.toml` (entry point `agents = "candide.plugins.agents:activate"`)
- Test: `tests/agents/test_sessions.py`

**Interfaces:**
- Consumes: Tasks 1-5. `core.open_workspace(path) -> Core`, `Core.close()`, `Trust().trusts(root)`.
- Produces:
  - `@dataclass class Running: id: int; spec: AgentSpec; place: str; worktree: AgentWorktree | None; session: AgentSession; core: Core; mcp_url: str`
  - `class Sessions:`
    - `__init__(self, core: Core, on_event: Callable[[int, object], None], ask: Callable[[int, str, dict], bool])` — `on_event(session_id, event)` from any thread; `ask(session_id, command, arguments)` blocks until the user answers a command-approval card (used as the MCP `approve` unless the session is in auto)
    - `default_place() -> str` — `"worktree"` when a running "folder" session exists and the root is a git repo, else `"folder"`
    - `open(agent: str, place: str, auto: bool) -> int` — raises `PermissionError` in an untrusted folder, `ValueError` for "worktree" outside git; resolves the command (an `AgentMissing` becomes a `SessionEnded` event, no process); a worktree session gets `open_workspace(wt.path)`; starts `start_mcp(session_core, approve=...)`, the preamble for its place, and the `AgentSession`
    - `get(id) -> Running`, `running() -> list[Running]`, `set_auto(id, on)`, `stop(id)` (stops agent, MCP server, closes a worktree core), `merge(id)`, `discard(id)`, `leftovers() -> list[AgentWorktree]`, `close()` (stops all)
  - `plugins/agents.py`: `activate(core)` returns None in an untrusted folder; otherwise registers `core.agents = Sessions(...)`-style access for the app, and commands `agents.list() -> str` (read-only: running sessions and leftover worktrees), and returns `Sessions.close` as teardown. *(Starting sessions stays a UI action in this version.)*

- [ ] **Step 1: Failing tests** (fake agent from Task 2 registered as an `AgentSpec` with `command=(sys.executable, fake_agent.py)`; tmp git repo, trusted via `Trust().trust(root)`):
  `test_folder_session_uses_the_window_core_and_its_tools`, `test_worktree_session_builds_in_its_worktree` (its MCP url ≠ the folder session's; a command run through it sees `core.workspace.root == wt.path`), `test_second_session_defaults_to_worktree`, `test_untrusted_folder_refuses`, `test_missing_agent_ends_with_a_message`, `test_mutating_tool_asks_unless_auto` (ask called once when not auto, not at all in auto), `test_close_releases_pending_approvals` (an `ask` blocked on an Event returns False when `close()` runs; all agent processes gone), `test_leftovers_survive_close`.
- [ ] **Step 2: Run; fail.** **Step 3: Implement.** **Step 4: Pass; full suite once.**
- [ ] **Step 5: Commit** `feat(agents): sessions on the folder or a worktree, each with its own tools`.

---

### Task 7: The Agents panel

**Files:**
- Create: `src/candide/ui/agent_transcript.py` (pure: events → transcript text and cards), `src/candide/ui/agents_window.py` (the panel's view-builder code and its state, held by the window like `GitSide`)
- Modify: `src/candide/app.py` (register panel `"agents"`, title "Agents", area "right"; `_LAYOUT_VERSION = 7`; reload open, unmodified files whose disk text changed when the workspace reports changes; close sessions on window close)
- Test: `tests/ui/test_agent_transcript.py`, `tests/test_app_agents.py`

**Interfaces:**
- Consumes: `Sessions` (Task 6) via the plugin; events (Task 2).
- Produces:
  - `class Transcript:` `add(event) -> None`; `markdown() -> str` (the conversation: "**you:** …", agent text joined from chunks, thoughts in a collapsed quote); `cards() -> list[Card]`
  - `@dataclass Card: key: str; line: str; actions: tuple[str, ...]` — tool calls (`"▸ <kind> <title> <status>"`, actions `("diff",)` when it has diffs), permission asks (actions = the option names, or none with "auto" in `line` when auto), command approvals (`"Allow"`, `"Deny"`), notices and session end.
  - The panel: a tab per session (`vb` tabs or a session combo, implementer's choice), header line (place, branch, auto switch, change count, ⋯ menu with Merge / Discard / Stop / Close), the transcript (a `prism.document` with `set_text(markdown=True)` when `prism.has_markdown`, else a `log_view`), cards as rows with buttons, a `prism.text_field` prompt (Enter sends; disabled while a turn runs; a Cancel button during a turn), "+" opening a popup: agent (from `load_agents()`), place (default `Sessions.default_place()`; "worktree" disabled outside git), auto (off).
  - Diff action opens the existing diff tab for that file (git window's diff tabs) or the file for a new file.
  - Each prompt sends the active editor's file and selection (`files=[(path, selection)]`).
  - Leftover worktrees (`Sessions.leftovers()`) are listed above the tabs when the panel opens, each with Merge and Discard.

- [ ] **Step 1: Failing transcript tests:** chunks join into one agent paragraph; a `ToolCall` update replaces its card by id; an auto `PermissionAsk` shows "auto" and no actions; `SessionEnded` adds a final card; user prompts appear in order.
- [ ] **Step 2: Failing app test** (`tests/test_app_agents.py`, headless window like `tests/test_app_git.py`, fake agent spec injected): open a session in this folder, send "hello", the transcript shows "echo: hello"; send "edit", Allow on the card, the transcript shows the choice; the layout file saved with version 7 contains the agents panel.
- [ ] **Step 3: Run; fail.** **Step 4: Implement** `agent_transcript.py`, `agents_window.py`, the app wiring.
- [ ] **Step 5: Pass; full suite once.**
- [ ] **Step 6: Look at it** in a real window on Coder (Xvfb recipe in the project memory: `DISPLAY=:99 SDL_VIDEODRIVER=x11 ... -m candide <repo>`, screenshot with Pillow) with the fake agent; fix what looks broken.
- [ ] **Step 7: Commit** `feat(agents): the Agents panel`.

---

### Task 8: Docs and the real agents

**Files:**
- Modify: `README.md` (an "Agents" section: what the panel does, install opencode / log in to Claude Code, auto mode, worktrees and merge), `docs/backlog.md` (later: session resume via `session/load`, file writes through the client, a lighter worktree core, agent-started sessions)
- Test: none new; manual check.

- [ ] **Step 1:** On Coder, if `opencode` is installable there (`npm i -g opencode-ai` into the user's prefix), run one real opencode session through `Sessions` from a Python snippet with the trust set: prompt "list the files", see a reply and a tool call. Report what worked; skip with a note if no login is possible there.
- [ ] **Step 2:** Write the README section and backlog lines.
- [ ] **Step 3: Commit** `docs: agent sessions`.
