"""What Candide tells the manager agent of its projects, and when it wakes it. No thread, no UI."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

FROM_CANDIDE = "From Candide, not the user: what happened in the projects."
BY_MANAGER = "[From the user's manager agent, not the user]\n"
_MARK = f"---\n{FROM_CANDIDE}\n"
_MOST_NOTES = 50
_MOST_ANSWER = 4_000  # characters
_MOST_LINE = 500


@dataclass(frozen=True)
class _News:
    text: str
    project: str = ""
    kind: str = "note"  # or ended, asks, lost: these wake


def said_by_user(prompt: str) -> str:
    """A prompt without what Candide added."""
    return prompt if _MARK not in prompt else prompt.partition(_MARK)[0].rstrip()


class News:
    def __init__(self, most_wakes: int = 20):
        """`most_wakes` in a row, with no word from the user between."""
        self._most_wakes = most_wakes
        self._news: deque[_News] = deque(maxlen=_MOST_NOTES)
        self._wakes = 0

    @property
    def tired(self) -> bool:
        return self._wakes >= self._most_wakes

    def user_spoke(self) -> None:
        self._wakes = 0

    def note(self, line: str) -> None:
        """Told with the next prompt, whenever that is."""
        self._news.append(_News(_line(line)))

    def ended(self, project: str, answer: str, failed: str = "") -> None:
        how = f"ended its turn: {_line(failed)}" if failed else "finished its turn"
        words = quoted(_shortened(answer)) if answer.strip() else "> (it said nothing)"
        self._add("ended", project, f"{project} {how}. Its agent's words, not the user's:\n{words}")

    def asks(self, project: str, question: str) -> None:
        self._add("asks", project, f"{project} waits for the user, who alone answers: {_line(question)}")

    def lost(self, project: str, why: str) -> None:
        self._add("lost", project, f"{project} did not get, or did not finish, its work: {_line(why)}")

    def known(self, project: str) -> None:
        """The manager read how its turn ended."""
        self._drop(project, "ended")

    def answered(self, project: str) -> None:
        self._drop(project, "asks")

    def take(self, text: str = "") -> str:
        """The prompt that says `text` and all the news, which are then told."""
        if not self._news:
            return text
        told = "\n".join(f"- {each.text}" if each.kind == "note" else each.text for each in self._news)
        self._news.clear()
        return f"{text}\n\n{_MARK}{told}" if text else f"{_MARK}{told}"

    def wake(self) -> str | None:
        """What to wake it with. None when nothing wakes it, or it was woken too often."""
        if self.tired or not self.pressing:
            return None
        self._wakes += 1
        return self.take()

    @property
    def pressing(self) -> bool:
        return any(each.kind != "note" for each in self._news)

    def _add(self, kind: str, project: str, text: str) -> None:
        self._news.append(_News(text, project, kind))

    def _drop(self, project: str, kind: str) -> None:
        kept = [each for each in self._news if (each.project, each.kind) != (project, kind)]
        self._news.clear()
        self._news.extend(kept)


def _line(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= _MOST_LINE else line[:_MOST_LINE] + "…"


def _shortened(text: str) -> str:
    return f"{text[:_MOST_ANSWER]}\n… cut here: projects.read has the rest" if len(text) > _MOST_ANSWER else text


def quoted(text: str) -> str:
    """Every line of it, whatever a line ends with for whoever reads it."""
    return "\n".join(f"> {line}" for line in text.splitlines())
