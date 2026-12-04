"""An editor's gutter and the breakpoints model: a click toggles, the dots show the model, and
an edit that moves a dot moves the breakpoint (the model is what the user sees)."""

from candide.core.breakpoints import Breakpoints


def show(document, lines: list[int]) -> None:
    document.set_gutter_marks([(line, "breakpoint") for line in lines])


def attach(document, path: str, breakpoints: Breakpoints) -> None:
    document.set_gutter_click(lambda block: breakpoints.toggle(path, block))
    document.observe_gutter_marks(
        lambda marks: breakpoints.set_lines(path, [block for block, _kind in marks])
    )
    show(document, breakpoints.lines(path))
