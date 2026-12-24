"""What a running cell gives, kept as nbformat keeps it: streams joined, texts as lines, and no more than a limit."""

from __future__ import annotations

import json

from candide.core.notebook import lines_of, text_of

MOST_TEXT = 1_000_000  # characters of a cell
MOST_DATA = 20_000_000  # characters of a cell's pictures and tables
MOST_OUTPUTS = 500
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
            self._size = {"text": 0, "data": 0}
            self._full = False

    @property
    def failed(self) -> bool:
        return any(output["output_type"] == "error" for output in self.outputs)

    def add(self, output: dict) -> None:
        clean = _as_kept(output)
        if clean is None:
            return
        if self._clear_first:
            self.clear()
        if clean["output_type"] == "error" or self._fits(clean):
            self.outputs = _joined(self.outputs, clean)
        elif not self._full:
            self._full = True
            self.outputs = [*self.outputs, _stream("stderr", "[This cell gave too much: the rest is not kept]\n")]

    def _fits(self, output: dict) -> bool:
        kind, most = ("text", MOST_TEXT) if output["output_type"] == "stream" else ("data", MOST_DATA)
        self._size[kind] += len(text_of(output["text"])) if kind == "text" else len(json.dumps(output))
        return self._size[kind] <= most and len(self.outputs) < MOST_OUTPUTS


def _joined(outputs: list[dict], new: dict) -> list[dict]:
    last = outputs[-1] if outputs else {}
    if new["output_type"] != "stream":
        return [*outputs, new]
    if last.get("output_type") != "stream" or last["name"] != new["name"]:
        return [*outputs, {**new, "text": lines_of(_drawn_over(text_of(new["text"])))}]
    *whole, open_line = [*last["text"], ""] if last["text"][-1:] and last["text"][-1].endswith("\n") else last["text"] or [""]
    return [*outputs[:-1], {**last, "text": [*whole, *lines_of(_drawn_over(open_line + text_of(new["text"])))]}]


def _drawn_over(text: str) -> str:
    """A progress bar goes back to the start of its line and writes over it: only the last one is left."""
    return "\n".join(map(_last_drawn, text.split("\n"))) if "\r" in text else text


def _last_drawn(line: str) -> str:
    body = line.rstrip("\r")
    return body.rpartition("\r")[2] + line[len(body) :]


def _stream(name: str, text: str) -> dict:
    return {"name": name, "output_type": "stream", "text": lines_of(text)}


def _as_kept(output: dict) -> dict | None:
    """In nbformat's form and order; None for what is none of its outputs."""
    kind = output.get("output_type")
    if kind not in _KINDS:
        return None
    if kind == "stream":
        return _stream("stderr" if output.get("name") == "stderr" else "stdout", _word(output.get("text")))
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
