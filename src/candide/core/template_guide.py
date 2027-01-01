"""What an agent reads of the templates a project can start from: each one's questions, and the answers they take."""

from __future__ import annotations

import pathlib

from candide.core.copier_form import Question, load_questions, questions_file
from candide.core.templates import Template, own_templates, shipped_templates


def offered() -> list[Template]:
    """Those Candide and PRISM bring: nothing in them comes from elsewhere."""
    return [*own_templates(), *shipped_templates()]


def titles() -> str:
    return ", ".join(template.title for template in offered())


def find(title: str) -> Template:
    found = next((template for template in offered() if template.title.casefold() == title.strip().casefold()), None)
    if found is None:
        raise ValueError(f"no template is called {title!r}: {titles()}")
    return found


def check_answers(template: Template, answers: dict[str, object]) -> None:
    """A wrong name would be passed over in silence, and the project be another than the one asked for."""
    asked = {question.name: question for question in questions_of(template)}
    for name, answer in answers.items():
        if name not in asked:
            raise ValueError(f"{template.title} has no question {name!r}: {', '.join(asked)}")
        values = [value for _label, value in asked[name].choices]
        given = answer if isinstance(answer, list) else [answer]
        if values and any(each not in values for each in given):
            raise ValueError(f"{name} is one of {', '.join(map(str, values))}: {answer!r}")


def questions_of(template: Template) -> list[Question]:
    return load_questions(questions_file(pathlib.Path(template.source)), template.preset) or []


def guide() -> str:
    return "\n\n".join("\n".join([f"## {template.title}", *map(_line, questions_of(template))]) for template in offered())


def _line(question: Question) -> str:
    choices = ", ".join(str(value) if str(value) == label else f"{value} ({label})" for label, value in question.choices)
    default = str(question.default).strip()
    of_others = "{" in default
    said = "worked out from the others" if of_others else default or "empty"
    return f"- {question.name}: {question.label}{f' One of: {choices}.' if choices else ''} By default: {said}."
