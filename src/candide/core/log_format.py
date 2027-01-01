"""The formats of logs, as data: logs/*.toml, each a line made of named parts (log_parts.toml), or the keys of JSON and logfmt. Pure: what reads
a file with one is log_file.py."""

from __future__ import annotations

import functools
import pathlib
import re
import tomllib
from typing import Literal, NamedTuple

import pydantic

LEVELS = ("error", "warning", "info", "debug")
FIELDS = ("time", "level", "source", "message")
_PARTS = pathlib.Path(__file__).resolve().parent.parent / "log_parts.toml"
_USUAL = {"level": "level", "message": "text"}  # the part of a name that says none
_WORDS = {
    "error": ("e", "f", "a", "c", "err", "error", "fatal", "crit", "critical", "alert", "emerg", "emergency", "panic", "dpanic", "severe"),
    "warning": ("w", "warn", "wrn", "warning"),
    "info": ("i", "n", "inf", "info", "information", "notice", "success"),
    "debug": ("d", "t", "v", "dbg", "debug", "trace", "verbose", "fine"),
}
_NAMED = re.compile(r"\{(\w+)(?::(\w+))?\}")


class Part(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    pattern: str
    time: str = ""

    @pydantic.model_validator(mode="before")
    @classmethod
    def _short(cls, said):
        return {"pattern": said} if isinstance(said, str) else said

    @pydantic.field_validator("pattern")
    @classmethod
    def _without_groups(cls, pattern: str) -> str:
        try:
            groups = re.compile(pattern).groups
        except re.error as error:
            raise ValueError(f"{pattern!r}: {error}") from None
        if groups:
            raise ValueError(f"{pattern!r}: write its groups (?:...)")
        return pattern


class Line(NamedTuple):
    pattern: str
    names: tuple[str, ...]  # of its groups, in order
    time: str  # how its time is read, "" without one


class LogFormat(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    title: str
    kind: Literal["line", "json", "logfmt"] = "line"
    lines: tuple[str, ...] = ()
    examples: tuple[str, ...]
    keys: dict[Literal["time", "level", "source", "message"], tuple[str, ...]] = {}
    levels: dict[Literal["error", "warning", "info", "debug"], tuple[str, ...]] = {}
    parts: dict[str, Part] = {}

    @pydantic.model_validator(mode="after")
    def _reads_its_examples(self) -> LogFormat:
        if (self.kind == "line") != bool(self.lines) or (self.kind == "line") == bool(self.keys):
            raise ValueError("`lines` is for a format of lines, `keys` for json and logfmt")
        if not self.examples:
            raise ValueError("it needs an example, in `examples`")
        for example in self.examples if self.lines else ():
            if not any(re.match(line.pattern, example) for line in self.read):
                raise ValueError(f"it does not read its example {example!r}")
        return self

    @functools.cached_property
    def read(self) -> tuple[Line, ...]:
        return tuple(_line(text, {**parts(), **self.parts}) for text in self.lines)

    def words(self, level: str) -> str:
        """A regular expression of the format's words for `level`, in small letters."""
        said = (word.lower() for word in self.levels.get(level, ()))
        return "|".join((*said, *_WORDS[level])) if not self.levels else "|".join(said)


def make(_name: str, said: dict) -> LogFormat:
    return LogFormat.model_validate(said)


@functools.cache
def parts() -> dict[str, Part]:
    return {name: Part.model_validate(said) for name, said in tomllib.loads(_PARTS.read_text(encoding="utf-8")).items()}


def _line(text: str, known: dict[str, Part]) -> Line:
    names, pattern, time, at = [], "^", "", 0
    for found in _NAMED.finditer(text):
        name, kind = found[1], found[2] or _USUAL.get(found[1], "word")
        if kind not in known:
            raise ValueError(f"no part is named {kind!r}, in {text!r}")
        if name in names:
            raise ValueError(f"{name!r} is twice in {text!r}")
        if name == "time":
            time = known[kind].time
            if not time:
                raise ValueError(f"{kind!r} is not a time, in {text!r}")
        names.append(name)
        pattern += _spaced(text[at : found.start()]) + f"({known[kind].pattern})"
        at = found.end()
    if "message" not in names:
        raise ValueError(f"no {{message}} in {text!r}")
    return Line(pattern + _spaced(text[at:]) + r"\s*$", tuple(names), time)


def _spaced(text: str) -> str:
    """As written, a space being any number of them, and none after an opening bracket needed."""
    escaped = r"\s+".join(re.escape(word) for word in text.split(" "))
    return escaped + r"\s*" if text.endswith(("[", "(")) else escaped
