"""What an agent reads of the programs it ran: the end of one that failed, and any of its last ones again by its number."""

from __future__ import annotations

from candide.core.ansi import strip_ansi
from candide.core.commands import CALLER
from candide.plugins.meson_jobs import Finished

_LAST_LINES, _LONGEST_LINE = 30, 300
_MOST_LINES, _MOST_CHARACTERS = 500, 40_000


def with_last_lines(said: str, finished: Finished) -> str:
    """For an agent, whose answer is all it sees; the user has the Run panel."""
    if CALLER.get() is None or finished.cancelled or finished.exit_code == 0 or not finished.run:
        return said
    return f"{said}\nThe end of what it printed (run.output has the rest, with run={finished.run}):\n{_quoted(finished.lines[-_LAST_LINES:])}"


class RunAnswers:
    def __init__(self, core):
        self._output = core.output
        core.commands.command("run.output")(self.output)

    def output(self, run: int = 0, lines: int = 100) -> str:
        """What a program, a build or a test run that an agent started printed: the last `lines` of run number `run`. Without
        a number: which runs there are."""
        runs = {start.run: (start, printed, end) for start, printed, end in self._output.runs() if start.by_agent}
        if not run:
            return "\n".join(f"{number}: {start.title[:_LONGEST_LINE]}: {end or 'running'}" for number, (start, _printed, end) in runs.items()) or "No run yet"
        if run not in runs:
            raise ValueError(f"run {run} is not kept: {', '.join(map(str, runs)) or 'there is none'}")
        start, printed, end = runs[run]
        wanted = printed[-min(max(lines, 1), _MOST_LINES) :]
        left = f"{len(printed) - len(wanted)} lines before\n" if len(wanted) < len(printed) else ""
        return f"{start.title[:_LONGEST_LINE]}: {end or 'running'}\n{left}{_quoted(wanted)}"


def _quoted(lines) -> str:
    text = "\n".join(f"> {_cut(strip_ansi(line))}" for line in lines) or "(nothing)"
    return text if len(text) <= _MOST_CHARACTERS else f"… {text[-_MOST_CHARACTERS:]}"


def _cut(line: str) -> str:
    return line if len(line) <= _LONGEST_LINE else line[:_LONGEST_LINE] + "…"
