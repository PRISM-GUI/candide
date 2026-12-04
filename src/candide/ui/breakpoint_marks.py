"""An editor's gutter and the breakpoints model: a click toggles, the dots show the model, and
an edit that moves a dot moves the breakpoint (the model is what the user sees)."""

from candide.core.breakpoints import Breakpoints


def show(document, marks: list[tuple[int, str]]) -> None:
    document.set_gutter_marks(marks)


def attach(document, path: str, breakpoints: Breakpoints) -> None:
    document.set_gutter_click(lambda block: breakpoints.toggle(path, block))
    document.observe_gutter_marks(
        lambda marks: breakpoints.set_lines(path, [block for block, _kind in marks])
    )
    breakpoints.clamp(path, max(len(document.text.splitlines()), 1))
    show(document, breakpoints.marks(path))
