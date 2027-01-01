"""What the manager agent asks to say as the user: only what they read and accepted, to the letter, and to the project they read.
A project's agent may have written what misled the manager, so the text must show all that it holds."""

from __future__ import annotations

import contextvars
import re
import unicodedata
from dataclasses import dataclass

_LONGEST = 10_000  # characters: more is not read
_UNSEEN = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}  # controls, marks that turn the order of the letters round or show nothing
_FAR = re.compile(r"\n[ \t]*\n[ \t]*\n[ \t]*\n|[ \t]{60}")  # what follows could stay out of sight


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
    hidden = next((each for each in text if each not in "\n\t" and (unicodedata.category(each) in _UNSEEN or 0xE0100 <= ord(each) <= 0xE01EF)), None)
    if hidden is not None:
        raise ValueError(f"the text has a character that does not show (U+{ord(hidden):04X}): write it without")
    if _FAR.search(text):
        raise ValueError("the text has a large gap, and what follows could be missed: write it without")
