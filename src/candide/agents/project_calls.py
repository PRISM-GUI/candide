"""What the door of a project answers about its agents. Not the core's commands: those are the agents',
each behind the user's approval."""

from __future__ import annotations

import difflib
from collections import Counter
from collections.abc import Callable, Iterable

from candide.agents.events import ApprovalAsk, Diff, PermissionAsk, ToolCall
from candide.agents.project_agent import ProjectAgent
from candide.agents.sessions import Running, Sessions
from candide.core.core import Core
from candide.plugins.git import Git

_APPROVALS = {"allow": True, "refuse": False}


def project_calls(core: Core, sessions: Sessions, agent: ProjectAgent) -> dict[str, Callable]:
    git = Git(core.workspace.root)

    def state() -> dict:
        asked = Counter(id for id, _question in sessions.open_questions())
        return {
            "folder": str(core.workspace.root),
            "window": core.window is not None,
            "agent": agent.state(),
            "sessions": [_session(running, asked[running.id]) for running in sessions.running()],
        }

    def set_auto(on: bool) -> None:
        sessions.set_auto(agent.at_work(), bool(on))

    def questions() -> list[dict]:
        return [_question(id, asked) for id, asked in sessions.open_questions()]

    def answer(session: int, kind: str, question: int, option: str) -> bool:
        """False when it was answered already."""
        if kind == "permission":
            return sessions.choose(session, question, option)
        if kind != "approval" or option not in _APPROVALS:
            raise ValueError(f"no such answer: {option!r}")
        return sessions.decide(session, question, _APPROVALS[option])

    def changes() -> list[dict]:
        """The project's changes, the user's own included: git's, or those the agent told without git."""
        if git.available():
            tracked = {change.path for change in git.status().files if not change.path.endswith("/")}
            return [{"path": path} for path in sorted({*tracked, *git.untracked()})]
        return [{"path": path} for path in _said()]

    def diff(path: str) -> str:
        if path not in {change["path"] for change in changes()}:  # nothing else of the disk is read here
            raise ValueError(f"{path} has not changed")
        return git.diff(path, staged=True) + git.diff(path) if git.available() else _said()[path]

    def _said() -> dict[str, str]:
        return said_changes(event for running in sessions.running() for event in running.talk.events())

    return {
        "state": state,
        "start": agent.start,
        "send": agent.send,
        "stop_turn": agent.stop_turn,
        "set_auto": set_auto,
        "questions": questions,
        "answer": answer,
        "changes": changes,
        "diff": diff,
    }


def how_it_is(state: dict) -> str:
    sessions = state["sessions"]
    if any(each["questions"] for each in sessions):
        return "asks you"
    return "working" if any(each["busy"] for each in sessions) else "idle"


def _session(running: Running, questions: int) -> dict:
    return {
        "id": running.id,
        "agent": running.spec.title,
        "place": running.place,
        "branch": running.worktree.branch if running.worktree is not None else "",
        "task": running.task,
        "busy": running.busy,
        "questions": questions,  # that wait for the user
        "ended": running.ended,
    }


def _question(session: int, asked: PermissionAsk | ApprovalAsk) -> dict:
    if isinstance(asked, PermissionAsk):
        return {"session": session, "kind": "permission", "id": asked.id, "title": asked.title, "options": asked.options}
    return {"session": session, "kind": "approval", "id": asked.id, "command": asked.command, "arguments": asked.arguments}


def said_changes(events: Iterable[object]) -> dict[str, str]:
    """By file, the diff from its first text an agent told to the last."""
    ends: dict[str, Diff] = {}
    for event in events:
        for each in event.diffs if isinstance(event, ToolCall) else ():
            first = ends.get(each.path, each)
            ends[each.path] = Diff(each.path, first.old, each.new)
    return {path: _unified(change) for path, change in ends.items()}


def _unified(change: Diff) -> str:
    old = (change.old or "").splitlines(keepends=True)
    return "".join(difflib.unified_diff(old, change.new.splitlines(keepends=True), f"a/{change.path}", f"b/{change.path}"))
