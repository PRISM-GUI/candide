"""What a running cell gives, kept as nbformat keeps it: streams joined, texts as lines, and no more than a limit."""

from __future__ import annotations

import json

from candide.core.drawn_text import DrawnText
from candide.core.notebook import lines_of, text_of
from candide.core.packages_named import NO_MODULE, modules_not_found

MOST_TEXT = 1_000_000  # characters of a cell
MOST_DATA = 20_000_000  # characters of a cell's pictures and tables
MOST_OUTPUTS = 500
_TOO_MUCH = "[This cell gave too much: the rest is not kept]\n"
_KINDS = ("stream", "display_data", "execute_result", "error")
_LINES = ("application/javascript", "image/svg+xml")  # beside text/*, what nbformat writes line by line


class Results:
    """`outputs` is a new list after each change: the one before may be being written to a file."""

    def __init__(self):
        self.clear()

    def clear(self, wait: bool = False) -> None:
        """`wait`: only when something else comes, so that a picture drawn again does not blink."""
        self._clear_first = wait
        if not wait:
            self.outputs: list[dict] = []
            self._text = 0  # characters of the streams that are over
            self._data = 0
            self._open = DrawnText()  # the last output's, when it is a stream
            self._full = False

    @property
    def failed(self) -> bool:
        return any(output["output_type"] == "error" for output in self.outputs)

    @property
    def modules_not_found(self) -> tuple[str, ...]:
        """Those the cell failed without."""
        return modules_not_found(output["evalue"] for output in self.outputs if output.get("ename") == NO_MODULE)

    def add(self, output: dict) -> dict | None:
        """The output as it is kept, when it is one of its own that can be drawn again."""
        clean = _as_kept(output)
        if clean is None:
            return None
        if self._clear_first:
            self.clear()
        if clean["output_type"] == "stream":
            self._write(clean["name"], text_of(output.get("text")))
        elif clean["output_type"] == "error" or self._fits(clean):
            self.outputs = [*self.outputs, clean]
            return clean
        else:
            self._refuse()
        return None

    def draw_again(self, old: dict, output: dict) -> dict | None:
        """`old`, one of the outputs, shows what `output` does from now on; None when it is gone or that is too much."""
        clean = _as_kept({**output, "output_type": "display_data"})
        at = next((at for at, each in enumerate(self.outputs) if each is old), None)
        if at is None or self._data - _size(old) + _size(clean) > MOST_DATA:
            return None
        new = {**old, "data": clean["data"], "metadata": clean["metadata"]}
        self._data += _size(new) - _size(old)
        self.outputs = [*self.outputs[:at], new, *self.outputs[at + 1 :]]
        return new

    def _write(self, name: str, text: str) -> None:
        last = self.outputs[-1] if self.outputs else {}
        goes_on = last.get("name") == name and last["output_type"] == "stream"
        drawn = self._open if goes_on else DrawnText()
        so_far = self._text + self._open.size
        if so_far > MOST_TEXT or (so_far + len(text) > MOST_TEXT and not DrawnText.moves(text)) or len(self.outputs) >= MOST_OUTPUTS:
            self._refuse()
            self._text = MOST_TEXT + 1  # nor what is short enough and comes after
            return
        if not goes_on:
            self._text += self._open.size
            self._open = drawn
        drawn.write(text)
        self.outputs = [*self.outputs[: -1 if goes_on else None], {"name": name, "output_type": "stream", "text": drawn.kept()}]

    def _refuse(self) -> None:
        if not self._full:
            self._full = True
            self._text += self._open.size
            self._open = DrawnText()
            self._open.write(_TOO_MUCH)
            self.outputs = [*self.outputs, {"name": "stderr", "output_type": "stream", "text": self._open.kept()}]

    def _fits(self, output: dict) -> bool:
        self._data += _size(output)
        return self._data <= MOST_DATA and len(self.outputs) < MOST_OUTPUTS


def _size(output: dict) -> int:
    return len(json.dumps(output))


def _as_kept(output: dict) -> dict | None:
    """In nbformat's form and order; None for what is none of its outputs."""
    kind = output.get("output_type")
    if kind not in _KINDS:
        return None
    if kind == "stream":
        return {"name": "stderr" if output.get("name") == "stderr" else "stdout", "output_type": kind}
    if kind == "error":
        traceback = output.get("traceback")
        return {
            "ename": _word(output.get("ename"))[:1000],
            "evalue": _word(output.get("evalue"))[:MOST_TEXT],
            "output_type": kind,
            "traceback": [_word(line)[:10_000] for line in traceback[:1000]] if isinstance(traceback, list) else [],
        }
    data, metadata, count = output.get("data"), output.get("metadata"), output.get("execution_count")
    ran = {"execution_count": count if type(count) is int else None} if kind == "execute_result" else {}
    return {
        "data": {mime: _by_lines(mime, value) for mime, value in _sorted(data).items()},
        **ran,
        "metadata": _sorted(metadata),
        "output_type": kind,
    }


def _word(value: object) -> str:
    return value if isinstance(value, str) else ""


def _sorted(value: object) -> dict:
    return json.loads(json.dumps(value, sort_keys=True)) if isinstance(value, dict) else {}


def _by_lines(mime: str, value: object) -> object:
    return lines_of(value) if isinstance(value, str) and (mime.startswith("text/") or mime in _LINES) else value
