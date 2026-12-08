"""A Copier template's questions as a form model. Pure: no UI, no Copier call.

Defaults, conditions and validators are Jinja over the other answers, rendered in a sandbox.
Whatever fails to render is None: the form leaves the field empty and does not pass it on, Copier
computes it.

Callers put the preset (e.g. `kind`) into the answers they pass: rendering sees only those."""

from __future__ import annotations

import dataclasses
import pathlib
from typing import Literal

import yaml
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

_TEXT_TYPES = {"str", "int", "float", "path"}
_FALSE_WORDS = {"", "false", "0", "no", "none"}
_MAX_BYTES = 256 * 1024
_MAX_SIZE = 10_000
_MAX_RANGE = 1000


def _bounded_range(*args):
    numbers = range(*args)
    if len(numbers) > _MAX_RANGE:
        raise OverflowError("range too large")
    return numbers


class _BoundedEnvironment(SandboxedEnvironment):
    """Rendering runs on the UI thread as the user types, so one huge result must not freeze it.

    simplify: nested loops can still be slow. Upgrade: render in a worker with a deadline."""

    intercepted_binops = frozenset({"*", "**"})

    def __init__(self, **options):
        super().__init__(**options)
        self.globals["range"] = _bounded_range   # Jinja's own cap is a module constant (100000)

    def call_binop(self, context, operator, left, right):
        if operator == "**" and isinstance(right, int) and abs(right) > 100:
            raise OverflowError("exponent too large")
        sized = [v for v in (left, right) if hasattr(v, "__len__")]
        counts = [v for v in (left, right) if isinstance(v, int)]
        if sized and counts and len(sized[0]) * abs(counts[0]) > _MAX_SIZE:
            raise OverflowError("result too large")
        result = super().call_binop(context, operator, left, right)
        if hasattr(result, "__len__") and len(result) > _MAX_SIZE:
            raise OverflowError("result too large")
        return result


_ENV = _BoundedEnvironment(undefined=StrictUndefined)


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
        return _ENV.from_string(text_or_value).render(**answers)
    except Exception:
        return None


def _choices(raw: object) -> tuple[tuple[str, object], ...]:
    if isinstance(raw, dict):
        return tuple((str(label), v["value"] if isinstance(v, dict) else v) for label, v in raw.items())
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
    return [q for q in (_question(str(n), s) for n, s in candidates) if q is not None]


def visible(q: Question, answers: dict) -> bool:
    shown = render(q.when, answers)
    if isinstance(shown, str):
        return shown.strip().lower() not in _FALSE_WORDS
    return bool(shown)


def default_of(q: Question, answers: dict) -> object | None:
    if isinstance(q.default, list):
        return q.default
    return render(q.default, answers)


def error_of(q: Question, answers: dict) -> str:
    if q.validator is None:
        return ""
    message = render(q.validator, answers)
    return message.strip() if isinstance(message, str) else ""


def _shown(value: object) -> object:
    if value is None:
        return ""
    return value if isinstance(value, list) else str(value)


def changed_answers(
    questions: list[Question], answers: dict, defaults_seen: dict, preset: dict | None = None
) -> dict:
    changed = {
        q.name: answers[q.name]
        for q in questions
        if q.name in answers
        and visible(q, answers)
        and _shown(answers[q.name]) != _shown(defaults_seen.get(q.name))
    }
    return {**changed, **(preset or {})}
