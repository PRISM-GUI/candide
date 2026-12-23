# The Manager's Window: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `candide --manager` shows the user's projects, one chat with their agents by `@project`, and every question that waits for the user, without a manager agent yet.

**Architecture:** One *link* per listed project, a thread that finds the project's background process, starts it when needed, follows it through its door, and keeps a small picture of it. The window draws the links' pictures and one saved chat; it holds no project itself. Lists, links and chat know no UI, so the manager agent (step 4) can use them.

**Tech Stack:** Python 3.12+ standard library, pydantic for the saved files, PRISM, pytest with the fake ACP agent and real processes.

**Spec:** `docs/superpowers/specs/2026-12-23-manager-window-design.md`, part 3.

## Global Constraints

- "The user chooses the projects in the list": nothing else adds one. Only trusted folders are started.
- "Only the user answers": no default answer, and no click counts for a question shown less than 0.5 s before.
- `@project` at the start goes to that project's agent. With no manager agent, other text goes to the project selected, and with none selected it is kept in the prompt with a line saying to begin with `@project`.
- A project costs a process (about 190 MB): one starts at its first message, or "Open in Candide", not when the manager opens.
- Closing the manager stops nothing the user did not choose to stop.
- `candide/manager/` imports no UI module. The window's thread never waits for a project.
- Style: lists at the side, right-click menus, no rows of big buttons.
- Tests run on Coder, one run at a time; failing test first; full suite before each commit; explicit pathspecs; never push.

## Review Focus

1. A project's process killed while its agent works: the list says so within seconds, the next message starts it again, and no message is lost in silence (Task 3).
2. A question replaced by another under the pointer: the click answers neither (Task 4).
3. Manager closed during a turn, opened after it: the answer is in the chat, once (Task 2).
4. Two listed folders with the same name: each has its own `@name`, and a message never goes to the other (Task 2).
5. A listed project already open in an ordinary window: said in the list, no second process, the message stays in the prompt (Task 3).

## Files

- Create `manager/__init__.py`, `manager/project_list.py` (the list, the names), `manager/chat.py` (entries, what a conversation adds, the saved file), `manager/link.py` (one project's process), `ui/manager_window.py`, `ui/manager_rows.py`.
- Modify `agents/door.py`, `agents/project_agent.py`, `ui/start_window.py`, `__main__.py`, README, the design's status, backlog.
- Test `tests/manager/test_project_list.py`, `test_chat.py`, `test_link.py` (real processes), `tests/ui/test_manager_window.py` (fake links), additions to `test_door.py`, `test_project_agent.py`, `test_start_window.py`, `test_background.py`.

---

### Task 1: What the door lacks

**Produces:** `door.event_of(kind: str, data: dict) -> object | None`, the inverse of `event_data` for every class of `events.py`, None for an unknown kind. `Door(calls, sessions, slow=frozenset({"start"}))`: a slow call runs on its own thread, so the client's other calls go on. `ProjectAgent.state()` gains `"id"`. `ProjectAgent.start` raises `RuntimeError` with the session's own words when it ended at once, and forgets that session.

- [ ] **Step 1: Failing tests**: `test_every_event_comes_back` (`event_of(name, json round trip of event_data(e)) == e` for each class), `test_an_unknown_event_is_nothing`, `test_a_slow_start_holds_no_other_call` (a `start` that waits on an event; `add` answers meanwhile; then `start` answers), `test_a_missing_agent_says_so_at_start`.
- [ ] **Steps 2 to 4: fail, implement, pass. Step 5: suite, commit.**

### Task 2: The list and the chat

**Produces**, in `manager/project_list.py`:
- `@dataclass(frozen=True) Project(folder: Path, agent: str, name: str)`; `ProjectList(file: Path | None = None)` in `user_state()/"manager"/"projects.json"`: `projects()`, `add(folder, agent)` (resolved; again: changes the agent), `remove(folder)`.
- Names: the folder's name, whitespace as `-`; when two are equal without case, `parent-name` for each, then a number. 
- `addressed(text: str, names: Iterable[str]) -> tuple[str, str]`: `("candide", "also…")` for `@Candide, also…`; `("", text)` without `@` at the start; an unknown `@name` raises `ValueError` naming it.

in `manager/chat.py`:
- `@dataclass(frozen=True) Said(project: str, kind: str, text: str)`, `project` its folder as text, `kind` one of `"you" | "agent" | "failed"`.
- `Turns()`: `.add(event) -> list[Said-like (kind, text)]`: `Prompted`/`UserMessage` give `you`; at `TurnEnded` the text after the last tool call or thought gives `agent`; `error` and `SessionEnded` give `failed` with the reason.
- `unseen(saved: Sequence, past: Sequence) -> list`: what `past` has after the place where `saved` ends: the largest `end` for which `saved` and `past[:end]` have the same last `min(end, len(saved))` items; nothing when `saved` is empty.
- `Chat(file)`: `entries()`, `add(Said)`, `of(project)`; the last 500, written whole and atomically in `user_state()/"manager"/"chat.json"`.

- [ ] **Step 1: Failing tests**: names (`test_two_folders_of_one_name_have_two_names`, `test_a_name_has_no_space`), `test_who_a_message_is_for` (table), `test_only_the_final_answer_is_told`, `test_a_failed_turn_says_why`, `test_what_was_said_meanwhile_is_added_once` (seen before, partly seen, repeated "continue", never seen → nothing), `test_the_files_come_back`, `test_a_broken_file_is_an_empty_list`.
- [ ] **Steps 2 to 4. Step 5: suite, commit.**

### Task 3: A project's link

**Produces**, in `manager/link.py`:
- `@dataclass(frozen=True) Picture(how: str, auto: bool, questions: tuple[dict, ...], window: bool)`, `how` one of `"not started" | "starting" | "idle" | "working" | "asks you" | "not answering" | "in its own window" | "not trusted"`.
- `Link(project, tell, command=background_command)`: `tell(link, what, *more)` on the link's threads, `what` in `"picture"` (Picture), `"event"` (session id, event, past), `"trouble"` (words). `picture` property.
- `send(text) -> None`, `answer(question, option)`, `stop_turn()`, `set_auto(on)`, `show()`, `stop()`, `changes() -> Future[str]` (every file's diff, at most 200 files and 1 MB, the cut said), `close()`. All return at once: they run in order on the link's worker; a failure is told as trouble, `send`'s with the text (`"unsent"`, text, words).
- Finding: `registry.entries()` every 2 s, at once after a call. Starting: `background_command(folder) -> list[str]`, detached, its stderr kept to say why it ended; 30 s for its door.
- After any `PermissionAsk, ApprovalAsk, Answered, Prompted, TurnEnded, SessionEnded` the link asks `state` and `questions` again, once for several.

- [ ] **Step 1: Failing tests** with real processes and the fake agent: `test_a_message_starts_the_project_and_is_answered`, `test_one_at_work_already_is_joined`, `test_a_killed_project_is_said_and_started_again`, `test_in_its_own_window_nothing_starts` (the text comes back in `unsent`), `test_an_untrusted_folder_is_not_started`, `test_a_question_is_told_and_answered`, `test_closing_the_link_leaves_the_project_at_work`, `test_stop_ends_it`.
- [ ] **Steps 2 to 4. Step 5: suite, commit.**

### Task 4: The window

**Produces**, in `ui/manager_window.py`: `manager_window(projects: ProjectList, chat: Chat, link=Link) -> ManagerWindow`; `close()`, `may_close() -> bool`.
- Left, 240 px: the tree. First row "All projects", then each project with its dot, name, and how it is; `auto` said there. Right-click: Open in Candide, Stop the turn, Auto-approve (a check), Changes, Stop the project, Remove from the list. A "+" above opens the add popup: recent folders not listed, "Other folder…", the agent (the last one used first).
- Right: "All projects" shows the chat, each entry headed by who says it; a project shows its conversation (`Transcript`), told by its link. The prompt under it, `@` completes the names.
- Between them, only when there is one: the oldest question, its project, its answers as buttons, `+N` for the others.
- After a project agent's turn, its entry says how many files changed, as a link that opens the diff in a popup.
- `may_close()`: with projects at work, a question: "Leave them at work", "Stop them", "Cancel".

- [ ] **Step 1: Failing tests** with fake links: `test_the_list_says_how_each_is`, `test_a_message_goes_to_the_one_named`, `test_without_a_name_it_goes_to_the_one_selected`, `test_with_nobody_to_get_it_the_text_stays`, `test_an_unsent_message_comes_back`, `test_an_answer_goes_to_the_question_shown`, `test_a_click_just_after_the_question_changed_counts_for_none`, `test_the_whole_conversation_of_the_one_selected`, `test_what_was_said_meanwhile_shows_once`, `test_adding_and_removing_a_project`, `test_closing_asks_when_projects_are_at_work`.
- [ ] **Steps 2 to 4. Step 5: look at pictures (one project working, one asking, narrow window), suite, commit.**

### Task 5: The way in

**Produces:** `candide --manager` (one at a time: a second says "The manager is open already" and exits 1); in the start window, "Several projects…", which replaces the process as a folder does. README section, design status, backlog.

- [ ] **Step 1: Failing tests**: `test_the_manager_opens_once` (real processes), `test_the_start_window_leads_to_the_manager`.
- [ ] **Steps 2 to 4. Step 5: whole run by hand on Coder with two real background projects, pictures; suite, commit.**

## Left for step 4

The manager agent, and telling it what the user said by `@` or did in a project's window.
