# The Project Process: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `candide --background FOLDER` keeps a project at work with no window, other processes find it and talk to it, and a folder is never opened by two Candides.

**Architecture:** Each Candide claims its folder with a lock the system frees when the process ends, beside a small entry that says who holds it. A background one adds to its entry the address and key of its *door*: a local socket carrying JSON. `ProjectHost` (step 1) runs its windows; `candide FOLDER` and the start window are the first clients of the door, the manager's window (step 3) the next.

**Tech Stack:** Python 3.12+ standard library (`multiprocessing.connection`, `fcntl`/`msvcrt`), PRISM, pytest with the fake ACP agent.

**Spec:** `docs/superpowers/specs/2026-12-23-manager-window-design.md`, part 2, and "Left for step 2".

## Global Constraints

- `candide FOLDER` behaves as today when nobody else has the folder, and leaves no process.
- The door exists for a background process only. It never carries pickles, and never runs the core's commands.
- Entries and socket are readable by the user only; the key is never logged nor shown.
- Only for folders the user trusts. No right is given that the user did not give: a question is answered by a client the user holds, never by default.
- `core/` and `agents/` import no UI module.
- Tests run on Coder, one run at a time; failing test first; full suite before each commit; explicit pathspecs; never push.

## Review Focus

1. A Candide killed with SIGKILL: the folder opens again at once, and no list shows it (Task 1).
2. Two `candide FOLDER` started in the same instant: one opens, the other says so (Task 1).
3. A client that connects and says nothing, sends garbage, or stops reading: the project and the other clients go on (Task 3).
4. An approval answered through the door and in the window at the same time: the first counts, both see it go (Task 3).
5. "Stop the project" while its window has unsaved edits: the window asks, nothing is lost in silence (Task 4).

## Files

- Create `src/candide/core/registry.py` (who has which folder), `src/candide/agents/project_agent.py` (the agent the manager talks to), `src/candide/agents/door.py` (server and client), `src/candide/background.py` (what `--background` runs).
- Modify `__main__.py`, `ui/project_host.py`, `ui/quit_window.py`, `ui/start_window.py`, `agents/conversation.py`, `agents/sessions.py`, `app.py`; in PRISM: `raise_window`.
- Test: `tests/core/test_registry.py`, `tests/agents/test_project_agent.py`, `tests/agents/test_door.py`, `tests/test_background.py` (real processes), additions to `test_project_host.py`, `tests/ui/test_start_window.py`.

---

### Task 1: One Candide per folder

**Produces**, in `core/registry.py`:
- `@dataclass(frozen=True) Entry(folder: Path, pid: int, address: str = "", key: str = "")`, `background: bool` property (has an address).
- `claim(folder: Path) -> Claim`, raising `Taken` (its `entry: Entry | None`, None when it cannot be read yet). `Claim.announce(address, key)`, `Claim.release()`.
- `entries() -> list[Entry]`: those whose lock is held; what the others left is removed.
- Files in `user_state() / "projects"`: `<sha256 of the folder's path, 16 hex>.lock` and `.json`, folder 0700, files 0600. `user_state()` in `core/trust.py` beside `user_settings()`: `CANDIDE_CONFIG_DIR` + `/state` in tests, `$XDG_STATE_HOME/candide`, the settings folder on macOS, `%LOCALAPPDATA%\candide` on Windows.

- [ ] **Step 1: Failing tests**: `test_a_folder_is_claimed_once` (second claim raises `Taken` with the first's pid), `test_a_released_folder_can_be_claimed`, `test_a_killed_process_leaves_nothing` (a subprocess claims, SIGKILL, then `entries() == []` and claim works), `test_two_at_once_one_wins` (8 processes, exactly one claims), `test_the_files_are_the_users_only` (modes, POSIX), `test_a_symlink_is_the_same_folder`.
- [ ] **Step 2: Run, see them fail. Step 3: Implement. Step 4: Pass.**
- [ ] **Step 5: `__main__`**: claim before `open_workspace`, release after the core closed. Taken by an ordinary window: the start window shows, with `PROJECT is open in another Candide window` as its message, and the same line goes to stderr. Failing test first: `tests/test_background.py::test_a_folder_open_in_a_window_is_said_so` (two real processes, no traceback).
- [ ] **Step 6: Full suite, commit.**

### Task 2: The project agent

**Produces**, in `agents/project_agent.py`: `ProjectAgent(sessions: Sessions)`:
- `start(agent: str, auto: bool = False) -> int`: the running one if there is; else its last *folder* conversation with that agent, else a new one. A past conversation the agent cannot continue is followed by a new one.
- `id: int | None`; `send(text) -> bool`; `stop_turn()`; `state() -> dict` with `agent, busy, waiting, auto, ended`.
- `Conversation.open_questions() -> list[PermissionAsk | ApprovalAsk]`: asked, not answered, not chosen by the agent itself, and of a turn still going.
- `Sessions.open_questions() -> list[tuple[int, PermissionAsk | ApprovalAsk]]`, of every session.

- [ ] **Step 1: Failing tests**: `test_it_starts_once`, `test_it_takes_up_the_last_conversation`, `test_one_that_cannot_continue_begins_anew`, `test_open_questions_are_those_not_answered` (answered, auto-chosen, cancelled turn, ended session).
- [ ] **Steps 2 to 5: fail, implement, pass, suite and commit.**

### Task 3: The door

**Produces**, in `agents/door.py`:
- `Door(calls: Mapping[str, Callable], sessions: Sessions)`: `address`, `key`, `close()`. One thread accepts; the key's challenge and the reading are on a thread per client.
- Messages, JSON as bytes: `{"id": 1, "call": "send", "args": {"text": "…"}}` answered by `{"id": 1, "result": …}` or `{"id": 1, "error": "…"}`; after `follow`, `{"session": 3, "event": "MessageChunk", "text": "…"}`.
- `follow` first tells every session's past, then what comes, none lost or twice. A client that does not read has a queue of 10,000 events, then is dropped.
- `event_data(event) -> dict`; a message over 16 MB ends its client.
- `Client(entry: Entry)`: `call(name, **args)`, raising `DoorError` with the project's words; `follow(on_event)`; `close()`.
- Calls: `state`, `start`, `send`, `stop_turn`, `set_auto`, `questions`, `answer(session, kind, question, option)`, `changes`, `diff(path)`, `show(file=None)`, `quit`.
- `Sessions.follow(on_event, past) -> unsubscribe`: as `connect`, for any number of listeners, on the same lock.

- [ ] **Step 1: Failing tests**: `test_a_call_and_its_answer`, `test_an_error_comes_back_in_words`, `test_a_wrong_key_gets_nothing`, `test_an_unknown_call_and_garbage_harm_nobody`, `test_a_silent_client_does_not_hold_the_door`, `test_a_client_that_does_not_read_is_dropped`, `test_following_tells_the_past_then_the_rest_once`, `test_an_approval_answered_twice_counts_once`, `test_every_event_can_be_told` (each class of `events.py` through `json`), `test_changes_are_gits_or_what_the_agent_said`.
- [ ] **Steps 2 to 5: fail, implement, pass, suite and commit.**

### Task 4: `candide --background`

**Produces:**
- `background.run(folder: Path, agent: str = "") -> int`: trusted folder only (else a line on stderr, 2); claims, opens the core, registers the window commands, opens the door, announces it, runs the host. SIGTERM and Ctrl+C quit cleanly. Of a taken folder: says so, 1.
- `candide FOLDER|FILE` of a folder at work in the background: asks its door to `show`, and exits 0.
- `ProjectHost.quit(ask: bool = False) -> bool`: with `ask` and something to lose, the window shows its question and stays; False then. `show()` raises the window there is (`prism.raise_window()`).
- `QuitSide(window, stop_project=None)`: in the background the closing question always shows, says `The agent goes on working.`, and offers "Close the window" and "Stop the project"; nothing to lose in the first line then. An ordinary window's is unchanged.
- The console's end does not hold a leaving window (`_consoles.close` on a thread of its own).
- PRISM: `prism.raise_window()`, any thread: brings the running app's main window to the front, un-minimised; without a running app, does nothing.

- [ ] **Step 1: PRISM's `raise_window`**, with a test on the offscreen driver that a minimised window is restored; suite; commit.
- [ ] **Step 2: Failing tests** in `tests/test_background.py`, real processes: `test_it_works_without_a_window_and_shows_one` (start, `Client.call("start", agent="fake")`, `send`, `candide FOLDER` exits 0, the window is there, close it, the agent has the same process), `test_an_untrusted_folder_is_refused`, `test_sigterm_ends_it_and_frees_the_folder`, `test_stopping_with_unsaved_edits_asks`, `test_a_console_cell_does_not_hold_the_window`.
- [ ] **Steps 3 to 5: implement, pass, suite and commit.**

### Task 5: The start window lists them

**Produces:** `StartWindow` shows "At work in the background" above the recent folders when there are some: name, folder, and `working`, `asks you` or `idle`. A click opens the window; right-click: Open, Stop. Asked on a worker, at most 2 s each; one that does not answer shows `not answering`, with Stop left out.

- [ ] **Step 1: Failing tests**: `test_projects_at_work_are_listed`, `test_stopping_one_takes_it_off_the_list`, `test_one_that_does_not_answer_does_not_hold_the_window`.
- [ ] **Steps 2 to 4: implement, pass, a picture looked at, suite and commit.**

### Task 6: Say it

- [ ] README: a short paragraph. Backlog, design status and "Left for step 2" updated. Commit.
