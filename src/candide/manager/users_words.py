"""What the manager agent asks to say as the user: only what they read and accepted, to the letter, and to the project they read.
A project's agent may have written what misled the manager, so the text must show all that it holds."""

from __future__ import annotations

import contextvars
from dataclasses import dataclass

from candide.agents.asked import hidden_in

_LONGEST = 10_000  # characters: more is not read


@dataclass(frozen=True)
class Accepted:
    project: str
    folder: str
    text: str
    urgent: bool


# In the call that asks the user: the question and the command run one after the other in its context, and no other call sees it.
_READ: contextvars.ContextVar[Accepted | None] = contextvars.ContextVar("users_words", default=None)


def ask(about: Accepted) -> dict:
    """What the user reads. ValueError, and no question, when it could hide something."""
    _READ.set(None)
    _check(about.text)
    _READ.set(about)
    return {"project": about.project, "folder": about.folder, "text": about.text, "urgent": about.urgent, "as_user": True}


def take(about: Accepted) -> None:
    """PermissionError unless the user accepted exactly this, once."""
    read = _READ.get()
    _READ.set(None)
    if read != about:
        raise PermissionError("the user did not accept this, and nothing was sent: ask again")


def _check(text: str) -> None:
    if len(text) > _LONGEST:
        raise ValueError(f"at most {_LONGEST} characters in the user's name: they read it all")
    if hidden := hidden_in(text):
        raise ValueError(f"the text has {hidden}: write it without")
