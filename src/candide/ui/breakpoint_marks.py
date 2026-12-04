"""An editor's gutter and the breakpoints model: a click toggles, the dots show the model, and
an edit that moves a dot moves the breakpoint (each dot carries its breakpoint's tag)."""

from candide.core.breakpoints import Breakpoints


def show(document, marks: list[tuple[int, str, int]]) -> None:
    document.set_gutter_marks(marks)


def attach(document, path: str, breakpoints: Breakpoints) -> None:
    document.set_gutter_click(lambda block: breakpoints.toggle(path, block))
    document.observe_gutter_marks(lambda marks: breakpoints.follow(path, list(marks)))
    breakpoints.clamp(path, document.text.count("\n") + 1)
    show(document, breakpoints.gutter(path))
