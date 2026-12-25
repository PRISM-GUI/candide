"""The environment uv keeps for a script that names its packages (PEP 723, `# /// script`), in uv's own cache."""

from __future__ import annotations

import logging
import pathlib
import subprocess

from candide.core.python_env import uv_program

_LOGGER = logging.getLogger(__name__)
_SECONDS = 10.0


def script_python(script: pathlib.Path, root: pathlib.Path) -> pathlib.Path | None:
    """Its Python; None while uv has made none, as it does when the script first runs. Nothing is installed."""
    uv = uv_program()
    if uv is None:
        return None
    asked = [uv, "python", "find", "--offline", "--no-python-downloads", "--script", str(script)]
    try:
        answer = subprocess.run(asked, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as error:
        _LOGGER.info("no environment known for %s: %s", script, error)
        return None
    python = pathlib.Path(answer.stdout.strip())
    return python if answer.returncode == 0 and _is_a_scripts(python) else None


def _is_a_scripts(python: pathlib.Path) -> bool:
    """Without one, uv names the project's environment, or the computer's Python."""
    folder = python.parent.parent
    return folder.parent.name.startswith("environments-") and (folder / "pyvenv.cfg").is_file()
