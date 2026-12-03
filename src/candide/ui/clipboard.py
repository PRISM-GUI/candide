"""The system clipboard, through the PRISM app that runs Candide."""

import prism


def copy_text(text: str) -> None:
    """Put the text on the running app's clipboard; nothing happens when no app runs."""
    prism.copy_text(text)
