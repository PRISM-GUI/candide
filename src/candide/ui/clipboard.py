"""The system clipboard: the first installed of the usual programs, or a no-op without one."""

import shutil
import subprocess

_COMMANDS = (
    ("xclip", "-selection", "clipboard"),
    ("wl-copy",),
    ("pbcopy",),
)


def copy_text(text: str) -> bool:
    """True when the clipboard took the text; False when no clipboard program is installed."""
    for command in _COMMANDS:
        if shutil.which(command[0]) is not None:
            subprocess.run(command, input=text, text=True, check=False)
            return True
    return False
