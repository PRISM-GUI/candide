"""A Copier template's questions as a form model. Pure: no UI, no Copier call.

Defaults, conditions and validators are Jinja over the other answers, rendered in a sandbox, but
only when `live` (the template is shipped or trusted): an untrusted template's Jinja is never
rendered here. Its Jinja default stays empty, its Jinja condition shows the question, its Jinja
validator shows no error; Copier does all three on generation.
Whatever fails to render is None: the form leaves the field empty and does not pass it on, Copier
computes it.

Callers put the preset (e.g. `kind`) into the answers they pass: rendering sees only those."""

from __future__ import annotations

import dataclasses
import functools
import pathlib
import re
import unicodedata
from typing import Literal

import yaml

_TEXT_TYPES = {"str", "int", "float", "path"}
_FALSE_WORDS = {"", "false", "0", "no", "none"}
_MAX_BYTES = 256 * 1024
_JINJA = re.compile(r"\{\{|\{%|\{#")
_CODE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_NOBODY = "Your Name"  # the author in the templates, for the user to replace

@functools.cache
def _environment():
    from jinja2 import StrictUndefined  # here: a window opens without a template, and Jinja is slow to import
    from jinja2.sandbox import SandboxedEnvironment

    return SandboxedEnvironment(undefined=StrictUndefined)


@dataclasses.dataclass(frozen=True)
class Question:
    name: str
    label: str
    kind: Literal["text", "bool", "choice", "multi", "secret"]
    choices: tuple[tuple[str, object], ...]
    default: object
    when: str | bool
    validator: str | None


def render(text_or_value: object, answers: dict) -> object | None:
    if not isinstance(text_or_value, str):
        return text_or_value
    try:
        return _environment().from_string(text_or_value).render(**answers)
    except Exception:
        return None


def _choices(raw: object) -> tuple[tuple[str, object], ...]:
    if isinstance(raw, dict):
        return tuple((str(label), v["value"] if isinstance(v, dict) else v) for label, v in raw.items())
    if not isinstance(raw, list):
        raise TypeError("choices must be a list or a mapping")
    return tuple(
        (str(c[0]), c[1]) if isinstance(c, list) and len(c) == 2 else (str(c), c) for c in raw
    )


def _kind(spec: dict) -> str | None:
    if "choices" in spec:
        return "multi" if spec.get("multiselect") else "choice"
    if spec.get("secret"):
        return "secret"
    kind = spec.get("type", "bool" if isinstance(spec.get("default"), bool) else "str")
    if kind == "bool":
        return "bool"
    return "text" if kind in _TEXT_TYPES else None


def _showable_default(kind: str, default: object) -> bool:
    return not isinstance(default, dict) and (kind == "multi" or not isinstance(default, list))


def _question(name: str, spec: dict) -> Question | None:
    kind = _kind(spec)
    default = spec.get("default", "")
    if kind is None or spec.get("when") is False or not _showable_default(kind, default):
        return None
    return Question(
        name=name,
        label=str(spec.get("help") or name),
        kind=kind,
        choices=_choices(spec["choices"]) if "choices" in spec else (),
        default=default,
        when=spec.get("when", True),
        validator=spec.get("validator"),
    )


def _read_bounded(path: pathlib.Path) -> str:
    with path.open("rb") as f:
        raw = f.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("copier.yml too large")
    return raw.decode("utf-8")


def questions_file(folder: pathlib.Path) -> pathlib.Path:
    yml = folder / "copier.yml"
    return yml if yml.exists() else folder / "copier.yaml"


def _safely(question, name: str, spec: dict) -> Question | None:
    try:
        return question(name, spec)
    except (TypeError, AttributeError, KeyError):
        return None


def load_questions(copier_yml: pathlib.Path, preset: dict) -> list[Question] | None:
    try:
        data = yaml.safe_load(_read_bounded(copier_yml))
    except (OSError, ValueError, yaml.YAMLError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    candidates = (
        (name, spec) for name, spec in data.items()
        if isinstance(spec, dict) and not str(name).startswith("_") and name not in preset
    )
    return [q for q in (_safely(_question, str(n), s) for n, s in candidates) if q is not None]


def _render_if(live: bool, text: object, answers: dict) -> object | None:
    """The one place that decides whether Jinja runs."""
    if not live and isinstance(text, str):
        return None if _JINJA.search(text) else text
    return render(text, answers)


def visible(q: Question, answers: dict, live: bool = True) -> bool:
    if not live and isinstance(q.when, str) and _JINJA.search(q.when):
        return True
    shown = _render_if(live, q.when, answers)
    if isinstance(shown, str):
        return shown.strip().lower() not in _FALSE_WORDS
    return bool(shown)


def default_of(q: Question, answers: dict, live: bool = True) -> object | None:
    if isinstance(q.default, list):
        return q.default
    return _render_if(live, q.default, answers)


def suggested(q: Question, default: object, author: str) -> object:
    """What to propose for a template's default that the user would have to repair: a code name with an accent or a
    space in it, an author who is nobody."""
    if q.name == "project_slug" and isinstance(default, str):
        return code_name(default)
    return author if q.name == "author" and default == _NOBODY and author else default


def code_name(text: str) -> str:
    if _CODE_NAME.fullmatch(text):
        return text
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_-]+", "_", plain).strip("_")


def error_of(q: Question, answers: dict, live: bool = True) -> str:
    if q.validator is None:
        return ""
    message = _render_if(live, q.validator, answers)
    return message.strip() if isinstance(message, str) else ""


def _shown(value: object) -> object:
    if value is None:
        return ""
    return value if isinstance(value, list) else str(value)


def changed_answers(
    questions: list[Question], answers: dict, defaults_seen: dict, preset: dict | None = None,
    live: bool = True,
) -> dict:
    changed = {
        q.name: answers[q.name]
        for q in questions
        if q.name in answers
        and visible(q, answers, live)
        and _shown(answers[q.name]) != _shown(defaults_seen.get(q.name))
    }
    return {**changed, **(preset or {})}
