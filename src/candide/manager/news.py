"""What Candide tells the manager agent of its projects, and when it wakes it. No thread, no UI."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Collection
from dataclasses import dataclass

FROM_CANDIDE = "From Candide, not the user: what happened in the projects."
BY_MANAGER = "[From the user's manager agent, not the user]\n"
WAKE = "wake"  # as a message's id
_MARK = f"---\n{FROM_CANDIDE}\n"
_MOST_NOTES = 50
_MOST_ANSWER = 4_000  # characters
_MOST_LINE = 500
MOST_SENDS = 50


@dataclass(frozen=True)
class _News:
    text: str
    project: str = ""
    kind: str = "note"  # or ended, asks, lost: these wake
    key: object = None  # which question


def said_by_user(prompt: str) -> str:
    """A prompt to the manager agent without what Candide added, always the last such part."""
    return prompt if _MARK not in prompt else prompt.rpartition(_MARK)[0].rstrip()


class News:
    def __init__(self, most_wakes: int = 20):
        """`most_wakes` in a row, with no word from the user between."""
        self._most_wakes = most_wakes
        self._news: deque[_News] = deque(maxlen=_MOST_NOTES)
        self._wakes = self._sends = 0
        self._taken: dict[str, list[_News]] = {}  # with a prompt that may still not arrive
        self.held = False  # the user stopped it: nothing wakes it until they write

    @property
    def tired(self) -> bool:
        return self._wakes >= self._most_wakes

    def user_spoke(self) -> None:
        self._wakes = self._sends = 0
        self.held = False

    def hold(self) -> None:
        self.held = True

    def sends(self) -> bool:
        """The manager gives work once more. False when it did too often, with no word from the user between."""
        self._sends += 1
        return self._sends <= MOST_SENDS

    def note(self, line: str) -> None:
        """Told with the next prompt, whenever that is."""
        self._news.append(_News(_line(line)))

    def ended(self, project: str, answer: str, failed: str = "", turn: int = 0) -> None:
        """`turn`: its number, to read it again."""
        how = "ended its turn without finishing it" if failed else "finished its turn"
        words = quoted("\n".join(each for each in (_shortened(answer, turn), _line(failed)) if each.strip()) or "(it said nothing)")
        self._add("ended", project, f"{project} {how}. Its agent's words, not the user's:\n{words}")

    def asks(self, project: str, question: str, key: object = None) -> None:
        self._add("asks", project, f"{project} waits for the user, who alone answers. It asks:\n> {_line(question)}", key)

    def lost(self, project: str, why: str) -> None:
        self._add("lost", project, f"{project} did not get, or did not finish, its work:\n> {_line(why)}")

    def known(self, project: str) -> list[str]:
        """The manager reads how its turns ended: what it was not told of them."""
        return [each.text for each in self._drop(lambda each: (each.project, each.kind) == (project, "ended"))]

    def answered(self, project: str, but: Collection[object] = ()) -> None:
        """`but`: the questions still open."""
        self._drop(lambda each: (each.project, each.kind) == (project, "asks") and each.key not in but)

    def take(self, text: str = "", id: str = "") -> str:
        """The prompt that says `text` and all the news. They are told once `id` has `arrived`."""
        if not self._news:
            return f"{text}\n\n{_MARK}- nothing new" if _MARK in text else text
        if id:
            self._taken[id] = [*self._taken.get(id, ()), *self._news]
        told = "\n".join(f"- {each.text}" if each.kind == "note" else each.text for each in self._news)
        self._news.clear()
        return f"{text}\n\n{_MARK}{told}" if text else f"{_MARK}{told}"

    def arrived(self, id: str) -> None:
        self._taken.pop(id, None)

    def back(self, id: str) -> None:
        """That prompt did not go: its news are still to tell."""
        news = [*self._taken.pop(id, ()), *self._news]
        self._news.clear()
        self._news.extend(news)

    def wake(self) -> str | None:
        """What to wake it with, a prompt called WAKE. None when nothing wakes it, or it was woken too often."""
        if self.tired or not self.pressing:
            return None
        self._wakes += 1
        return self.take(id=WAKE)

    @property
    def pressing(self) -> bool:
        return not self.held and any(each.kind != "note" for each in self._news)

    def _add(self, kind: str, project: str, text: str, key: object = None) -> None:
        self._news.append(_News(text, project, kind, key))

    def _drop(self, which: Callable[[_News], bool]) -> list[_News]:
        dropped = [each for each in self._news if which(each)]
        kept = [each for each in self._news if not which(each)]
        self._news.clear()
        self._news.extend(kept)
        return dropped


def _line(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= _MOST_LINE else line[:_MOST_LINE] + "…"


def _shortened(text: str, turn: int) -> str:
    return f"{text[:_MOST_ANSWER]}\n… cut here: projects.read has the rest{f', with turn={turn}' if turn else ''}" if len(text) > _MOST_ANSWER else text


def quoted(text: str) -> str:
    """Every line of it, whatever a line ends with for whoever reads it."""
    return "\n".join(f"> {line}" for line in text.splitlines())
