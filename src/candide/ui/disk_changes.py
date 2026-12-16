"""Which open files changed on disk."""

import pathlib
from collections.abc import Mapping


def changed_texts(
    root: pathlib.Path, paths: set[str], shown: Mapping[str, str], keep: set[str]
) -> dict[str, str]:
    """The new text of each of `paths` that is in `shown` (path -> text on screen), not in
    `keep` (files with edits of their own), and different on disk."""
    found = {}
    for path in paths & shown.keys() - keep:
        try:
            text = (root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if text != shown[path]:
            found[path] = text
    return found
