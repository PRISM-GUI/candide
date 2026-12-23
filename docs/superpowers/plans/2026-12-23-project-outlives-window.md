# A Project Outlives Its Window: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Candide window can close and another open on the same running project, with its agents, builds and tests going on between the two.

**Architecture:** `Core` becomes the owner of what lasts (agents' conversations, waiting messages, builds, tests); a window borrows the core and gives it back. A small `ProjectHost` runs windows one after the other in one process. Nothing changes for `candide FOLDER`: its window still closes the core.

**Tech Stack:** Python 3.12+, PRISM (`prism.run`, `prism.headless`), pytest with the fake ACP agent (`tests/agents/fake_agent.py`).

**Spec:** `docs/superpowers/specs/2026-12-23-manager-window-design.md`, part 1. Part 2 (background process, registry, door) is the next plan.

## Global Constraints

- `candide FOLDER` behaves as today: closing its window ends everything it does now, and leaves no process.
- Rule on leaving, by kind, whoever started it: runs, terminals and the debug session stop; builds, tests and agents go on.
- Without a window, `window.*`, `review.*` and `graph.show*` answer exactly `no window is open`.
- Only the user answers a question; one raised with no window waits, it is never refused.
- Core and `agents/` import no UI module.
- Tests run on Coder, one run at a time (`go.sh`); failing test first; full suite before each commit. Commit with explicit pathspecs. Never push.

## Review Focus

1. The user types in window 1, closes it, opens window 2: their own words are in the chat (Task 3, `test_what_the_user_typed_is_in_the_next_window`).
2. A question answered in window 1, with the turn still going: window 2 does not ask it again (Task 3, `test_an_answered_question_is_not_asked_again`).
3. An agent streams while a window opens: no event lost, none twice, order kept (Task 3, `test_events_during_a_connect_come_once_and_in_order`).
4. An agent calls `window.show_file` just as the window closes: it gets an answer, and does not hang (Task 1, `test_a_window_command_answers_while_the_window_closes`).
5. A build finishes with no window: its problems and result show in the next window (Task 2, `test_a_build_that_ends_between_two_windows_shows_in_the_second`).

## Files

- Create `src/candide/ui/window_commands.py`: the window's commands, registered once for a core.
- Create `src/candide/agents/conversation.py`: one session's record, its waiting messages.
- Create `src/candide/ui/project_host.py`: windows one after the other.
- Modify `core/core.py`, `core/panels.py`, `app.py`, `ui/window_tools.py`, `ui/symbol_graph_panel.py`, `agents/sessions.py`, `agents/events.py`, `agents/workers.py`, `ui/agents_window.py`.
- Test: `tests/test_window_leaves.py` (new, whole windows), `tests/agents/test_conversation.py` (new), `tests/test_project_host.py` (new).

---

### Task 1: A window borrows the core

**Interfaces, produces:**
- `Core.window: object | None`; `class NoWindow(RuntimeError)` in `core/core.py`, message `no window is open`.
- `register_window_commands(core: Core) -> None` in `ui/window_commands.py`: does nothing the second time. `build_window` calls it; the host of part 2 will too, before any agent starts.
- `Panels.remove(name: str) -> None`.
- `_Window.close(*, leave: bool = False) -> None`: with `leave`, gives the core back open.

- [x] **Step 1: Failing tests** in `tests/test_window_leaves.py`

```python
def test_a_second_window_opens_on_a_core_the_first_left(core):
    first = build_window(core); first.close(leave=True)
    assert core.window is None and core.panels.entries() == []
    second = build_window(core)
    with prism.headless(second) as app:
        second._post(lambda: second._open("a.txt"))
        app.wait_until(lambda: "a.txt" in second.open_files.to_list())
    second.close()

def test_window_commands_are_offered_without_a_window_and_say_so(core):
    register_window_commands(core)
    names = {info.name for info in core.commands.list()}
    assert {"window.context", "window.show_file", "review.keep", "graph.show"} <= names
    assert core.commands.run("window.context") == "no window is open"

def test_work_posted_after_a_window_left_still_runs(core):   # core.post, core.on_ui_thread, core.current_line
def test_a_window_command_answers_while_the_window_closes(core)   # from a thread, within 5 s
def test_closing_without_leave_closes_the_core(core)
```

- [x] **Step 2: Run them; they fail** (`close() got an unexpected keyword argument 'leave'`)
- [x] **Step 3: `ui/window_commands.py`.** Move the table of `_Window._register_commands`, the four of `WindowTools`, `register_commands` of `symbol_graph_panel.py` and `project.new` there. Each function keeps its name, signature, doc and `mutating`; its body takes `core.window` first and returns `str(NoWindow())` when it is None. `graph.*` only when `core.symbol_graph` is not None, as now.
- [x] **Step 4: `close(leave=True)`.** Skips `core.close()`; takes the window's panels out; sets `core.window = None`, `core.set_poster(None)` (accept None), `core.on_ui_thread = lambda: True`, `core.current_line = lambda: None`. A posted call still queued when the window goes runs in `close`, so that a waiting command gets its answer.
- [ ] **Step 5: Run the new tests, then the full suite; commit** `feat(core): a window can leave its core open for the next one`

### Task 2: Builds and tests go on

**Interfaces, consumes:** `close(leave=True)`. **Produces:** `Core.builder: concurrent.futures.ThreadPoolExecutor` (one worker, thread name `candide-build`), shut down by `Core.close`, which first runs `<build system>.cancel` and `tests.stop` when they exist.

- [x] **Step 1: Failing tests** in `tests/test_window_leaves.py`, with the slow fake build of `tests/test_app_cmake.py` or a `python -c "import time; time.sleep(3)"` test

```python
def test_a_build_goes_on_when_the_window_leaves(core)          # ends "ok" with no window
def test_a_build_that_ends_between_two_windows_shows_in_the_second(core)   # problems and coloured result
def test_a_test_run_goes_on_when_the_window_leaves(core)
def test_a_run_and_a_debug_session_stop_when_the_window_leaves(core)
def test_closing_the_core_cancels_the_build(core)              # within 5 s
```

- [x] **Step 2: Run them; the first three fail**
- [x] **Step 3: Move `_Window._builder` to `Core.builder`.** Runs and debug starts keep using it. `close` cancels builds and waits for the executor only without `leave`. `_stop_run` calls `window.stop`, which ends the tests too: with `leave` run only `run.stop` and `debug.stop`.
- [x] **Step 4: A new window shows what is there**: on opening, the Output, Problems and Tests panels read `core.output`, `core.facts` and `core.tests` as they are, not only what comes next.
- [x] **Step 5: Run, full suite, commit** `feat(core): builds and tests outlive the window`

### Task 3: Sessions remember their conversations

**Interfaces, produces:**
- `agents/events.py`: `@dataclass(frozen=True) class Answered: key: str; text: str` (a question's card key, and what was chosen: `chose Allow once`, `allowed`, `denied`).
- `agents/conversation.py`: `class Conversation` with `add(event) -> None`, `events() -> list[object]`. Neighbouring `MessageChunk`s, and `ThoughtChunk`s, are joined; a `Notice` with a key, `OptionsChanged`, `Commands`, `Usage`, `Quota` keep their last only. No other limit (`simplify:` comment: a very long session is kept whole).
- `Sessions.prompt(id, text, files=[], images=[]) -> None`: for typed prompts too; emits `Prompted(text)`.
- `Sessions.answer(id, ask_id, option_id, text)`: answers a `PermissionAsk` and emits `Answered`. The approvals' `answer(bool)` emits `Answered` too.
- `Sessions.connect(...)` first gives the new listener every session's `events()`, then each approval still waiting, then the live events. `Sessions.disconnect() -> None`: approvals raised from then on wait.
- Before any `connect`, an approval waits too. `plugins/agents.py` refuses today: drop its default `ask`.

- [x] **Step 1: Failing tests** in `tests/agents/test_conversation.py` and `tests/agents/test_sessions.py`

```python
def test_chunks_join_and_only_the_last_state_is_kept()
def test_events_during_a_connect_come_once_and_in_order(sessions)   # a thread emits 2000 numbered notices while two listeners connect in turn
def test_an_approval_raised_with_no_listener_waits_for_the_next(sessions)
def test_an_approval_answered_twice_counts_once(sessions)
def test_a_session_that_ended_with_no_window_still_replays(sessions)
```

and in `tests/test_window_leaves.py`

```python
def test_what_the_user_typed_is_in_the_next_window(core)     # the fake agent echoes: look for the *user's* card
def test_an_answered_question_is_not_asked_again(core)       # answered in window 1, the turn held open, window 2
def test_a_question_waits_from_one_window_to_the_next(core)
def test_the_chat_looks_the_same_in_both_windows(core)       # equal transcript markdown
```

- [x] **Step 2: Run them; they fail**
- [x] **Step 3: Implement.** One lock covers "add to the record and tell the listener"; `connect` holds it while it replays, so order and once-only follow. Listeners only post, so nothing blocks under it. `AgentsSide` keeps no fact that is not in an event: `_prompt` goes through `Sessions.prompt`, `add_user` goes away, `Answered` resolves the card, `stopped` becomes `TurnEnded.stop_reason == "cancelled"` told by `Sessions` (which knows it asked to stop).
- [x] **Step 4: Run, full suite, commit** `feat(agents): a conversation belongs to its session: any window shows it whole`

### Task 4: Waiting messages belong to the session

**Interfaces, consumes:** `Sessions.prompt`. **Produces:** `Waiting` moves to `agents/conversation.py`; `Sessions.submit(id, waiting: Waiting) -> bool` (sends now, True, or queues), `Sessions.take_back(id) -> Waiting | None`, `Sessions.waiting(id) -> tuple[Waiting, ...]`; event `WaitingChanged()`, not recorded. `agents.send` (`workers.py`) uses `submit`, so a worker that is busy gets the message after its turn.

- [x] **Step 1: Failing tests**: move the queue tests of `tests/test_app_agents.py` to `tests/agents/test_sessions.py` for the logic, keep the window's; add

```python
def test_a_message_waiting_when_the_window_leaves_is_sent_when_the_turn_ends(core)
def test_a_message_waiting_after_a_cancelled_turn_is_not_sent(sessions)
def test_the_next_window_shows_the_message_that_waits(core)
```

- [x] **Step 2: Run them; they fail**
- [x] **Step 3: Implement**, `AgentsSide._turn_over` keeping only the give-back to the prompt.
- [x] **Step 4: Run, full suite, commit** `feat(agents): waiting messages are the session's, not the window's`

### Task 5: A closed window is freed

- [x] **Step 1: Failing test** `test_a_window_that_left_is_freed(core)`: open, run headless and leave three windows; after `gc.collect()`, no `weakref` to the first two is alive.
- [x] **Step 2: Run it; it fails** (the throwaway test counted 12 of 12 alive)
- [x] **Step 3: Find what holds them** with `gc.get_referrers`, removing one `*Side` at a time from a copy of the window. Known: plain PRISM models with `observe` and `on_choice` are freed. If PRISM holds it, fix it there with a test in `python/tests`, as a commit of its own.
- [x] **Step 4: Run, full suite, commit** `fix(ui): a closed window is freed`

### Task 6: Windows one after the other

**Interfaces, produces:** in `ui/project_host.py`

```python
class ProjectHost:
    """A project that lives without a window. `run` holds the main thread, where windows must be."""
    def __init__(self, core: Core): ...
    def run(self) -> None: ...            # until quit(); then closes the core
    def show(self, file: pathlib.Path | None = None) -> None: ...  # any thread; with a window open, brings the file up there
    def quit(self) -> None: ...           # any thread; ends an open window first
```

`__main__.py` does not use it yet: part 2 does, with the closing question's "Stop the project".

- [x] **Step 1: Failing test** `tests/test_project_host.py`, in a subprocess (`SDL_VIDEODRIVER=offscreen`, real `prism.run`), on every system of the CI:
`test_an_agent_works_through_three_windows`: starts the fake agent; show, close, ask with no window, show, answer, close, show, quit; the agent's process id never changes, the last window's chat holds everything, the process exits 0 within 60 s.
`test_show_twice_opens_one_window`, `test_quit_with_no_window`.
- [x] **Step 2: Run it; it fails**
- [x] **Step 3: Implement** with a `queue.SimpleQueue` of requests read by `run`; `prism.on_close_request` set per window, as in `__main__.main`.
- [x] **Step 4: Run, full suite, commit** `feat(ui): ProjectHost runs a project's windows one after the other`
- [ ] **Step 5:** Tick step 1 in the design, note what macOS CI said once pushed.
