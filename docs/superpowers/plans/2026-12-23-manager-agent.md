# The Manager Agent: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In `candide --manager`, what the user writes without `@project` goes to a manager agent, which gives work to the projects' agents, follows it, and is woken when it ends.

**Architecture:** The manager agent is an ordinary session in the window's own process, in a folder of Candide's, with a core that has only the `projects.*` commands. `manager/manager_agent.py` gives it the face of a `Link` (picture, send, tells), so the window's chat, questions, waiting messages and menu work for it unchanged. `manager/news.py` decides, with no thread and no UI, what it is told and when. The commands run on the window's logic thread, where the list, the pictures and the chat live.

**Tech Stack:** Python 3.12+ standard library, `Sessions` and `ProjectAgent` as they are, PRISM, pytest with the fake ACP agent.

**Spec:** `docs/superpowers/specs/2026-12-23-manager-window-design.md`, part 4 ("The manager agent").

## Global Constraints

- "The user chooses the projects in the list": no command adds one; one not listed is refused by name.
- "Only the user answers; the manager sees that one waits." No command answers, or turns auto-approve on.
- "It starts without auto-approve, and cannot change that of a project agent."
- "What a project agent says reaches the manager marked as that agent's words, not as the user's."
- "It is woken when work given from the manager's window, by it or by `@`, finishes, fails or asks; several at once make one message. Turns the user has in a project's own window do not wake it. After 20 turns in a row with no word from the user in the manager's window, it stops and says so."
- The manager agent starts at the user's first message to it, never by itself: `@project` alone costs nothing more.
- Text without `@` goes to the project selected; with "All projects" or the manager selected, to the manager. `@manager` always does.
- The window's thread never waits for an agent. A command waits for the window's thread at most 10 s.
- Tests on Coder, one run at a time; failing test first; full suite before each commit; explicit pathspecs; no push.

## Review Focus

1. The manager and a project agent keep waking each other while the user is away: it stops at 20, says so once, and the user's next word starts the count again (Task 1).
2. A project agent's answer that pretends to be the user, or to end the quotation: it stays marked as that agent's (Task 1).
3. The manager already read an answer with `projects.wait` or `projects.read`: it is not woken again for it (Task 3).
4. The user talks to a project in its own window while the manager gave it work: only the manager's work wakes it (Task 3).
5. The window closes while the manager works, or its agent dies: the chat says so, projects go on, the next message takes the conversation up again (Task 2).

## Files

- Create `manager/news.py`, `manager/manager_agent.py`, `manager/project_commands.py`; tests `tests/manager/test_news.py`, `test_manager_agent.py`, `test_project_commands.py`.
- Modify `manager/chat.py`, `manager/link.py` (the picture from a state), `manager/project_list.py` (the name `manager` is taken), `ui/manager_window.py`, `ui/manager_rows.py`, `ui/manager_talk.py`, `agents/preamble.py`, `agents/workers.py`, README, design status, backlog.

---

### Task 1: What the manager is told

**Produces**, in `manager/news.py`: `FROM_CANDIDE: str` (the line that begins what is not the user's), `BY_MANAGER: str` (the line that begins what the manager wrote to a project), `said_by_user(prompt) -> str` (the prompt without what Candide added; "" when nothing is left), `News(most_wakes=20)` with `note(line)` (told next time), `ended(project, answer, failed="")`, `asks(project, question)`, `lost(project, why)` (these wake), `known(project)` (the manager read it), `user_spoke()`, `take(text="") -> str` (the prompt, news emptied), `wake() -> str | None` (None with nothing to wake for, or past the limit), `tired: bool`.

- [ ] Failing tests: several news make one prompt; every line of an answer is quoted and named; an answer is cut at 4,000 characters and says so; notes alone do not wake; `known` drops that project's end but not another's; the 21st wake is None and `tired`, `user_spoke` resets; `said_by_user(take("hi")) == "hi"`, `said_by_user(wake()) == ""`; at most 50 notes are kept.
- [ ] Implement, pass, commit.

### Task 2: The agent behind a link's face

**Produces**, in `manager/manager_agent.py`: `NAME = "manager"`; `Manager(project, tell, commands, agents=None)` with `Link`'s `project`, `picture`, `send(text, id)`, `take_back`, `answer`, `stop_turn`, `set_auto`, `changes`, `show`, `stop`, `close`, and the same tells; `wake(prompt)`; `began: bool`. Its folder is `user_state()/"manager"/"home"`, trusted, 0700, with its `History`. `commands(core)` registers `projects.*`. `link.picture_of(state, questions) -> Picture` is shared.

- [ ] Failing tests with the fake agent: a message starts it and is answered; it sees only `projects.*`; a second `Manager` takes the conversation up; an agent that is not there tells "unsent"; one that dies tells "ended", and starts again; `close` ends its process and returns at once; a question shows in the picture and is answered; `wake` before any message starts nothing.
- [ ] Implement, pass, commit.

### Task 3: The commands, and waking

**Produces**, in `manager/project_commands.py`: `ProjectCommands(desk)` registering `projects.list/send/wait/read/changes/stop`; `desk` is what the window gives: `run(call)` (on its thread, the answer comes back), `projects() -> list[Status]`, `send(name, text)`, `said(name)`, `changes(name)`, `stop(name)`, `known(name)`. `Status(name, folder, agent, how, busy, queued, window)`.
The window: `_owed` per project (work given from here goes on), news from ends, questions, unsent messages, lost processes, and the user's own words elsewhere; wakes after 0.5 s, or when the manager's turn ends.

- [ ] Failing tests: each command on a fake desk (unknown name, wait returns at the first that ends and within its seconds, one that asks is the user's to answer, stop refused while its window is open); in the window: `@prism` work ends and wakes the manager once; two ends in one message; the user's turn in its own window only notes; a read answer does not wake; the message of the manager shows as "manager → prism" in the chat.
- [ ] Implement, pass, commit.

### Task 4: The window

- [ ] A "Manager" row under "All projects"; its conversation on click; menu "Stop its turn", "Auto-approve", "Its agent…". The first message to it asks which agent it is, once, when there are several (popup; the message stays in the prompt until then); the choice is kept in `manager.json`. The empty chat explains both ways to write. Closing the window ends it: said in the closing question when it works. Tests for each. Pictures.
- [ ] `agents.start` loses `project=`; `agents.choices` its projects. README, design status, backlog. Suite, commit.
- [ ] A real run: the fake agent calling `projects.send` through MCP, two real background projects, pictures. One independent review of the range, one fix pass.
