"""What a build changed on the chip since the one before. Pure, but for keeping the files of the one before."""

from __future__ import annotations

import os
import pathlib
from collections import Counter

from candide.core.files import when_not_read
from candide.plugins.chip_layout import Layout

_MOST_PARTS = 20  # told to an agent


def before_of(path: str) -> str:
    """Where the file of the build before is: `top.pnr.before.json` of `top.pnr.json`."""
    return path.removesuffix(".json") + ".before.json"


def keep(root: pathlib.Path, path: str) -> None:
    """Sets a file of the last build aside. Without one, that of an earlier build stays."""
    if (root / path).is_file():
        when_not_read(lambda: os.replace(root / path, root / before_of(path)))


def part_changes(now: Layout, before: Layout | None) -> dict[str, int]:
    """How many cells more or less each module has, its own only; those that have as many are left out."""
    if before is None:
        return {}
    count = lambda layout: Counter({part: logic + registers for part, logic, registers in layout.parts()})
    is_, was = count(now), count(before)
    return {part: is_[part] - was[part] for part in is_ | was if is_[part] != was[part]}


def use_changes(now: Layout, before: Layout | None) -> dict[str, int]:
    """The same of each kind of thing the chip has."""
    if before is None:
        return {}
    was = {use.kind: use.taken for use in before.uses}
    return {use.kind: use.taken - was.get(use.kind, 0) for use in now.uses if use.taken != was.get(use.kind, 0)}


def signed(change: int) -> str:
    return f"{change:+d}" if change else ""


def path_change(now: Layout, before: Layout | None) -> str:
    """Of the slowest path: ", 9.80 before"; "" when it is as slow, or not known."""
    was = before.path if before is not None else None
    said = f"{was.delay:.2f}" if was is not None else ""
    return f", {said} before" if now.path is not None and said and said != f"{now.path.delay:.2f}" else ""


def changes_text(now: Layout, before: Layout | None) -> str:
    """For an agent; "" when nothing changed, or nothing was built before."""
    parts = sorted(part_changes(now, before).items(), key=lambda item: (-abs(item[1]), item[0]))
    said = [f"  {part or '(top)'}: {signed(change)} cells" for part, change in parts[:_MOST_PARTS]]
    said += [f"  and {len(parts) - _MOST_PARTS} more modules"] if len(parts) > _MOST_PARTS else []
    said += [f"  slowest path: {now.path.took}{changed}"] if (changed := path_change(now, before)) else []
    return "\n".join(["Since the build before:", *said]) if said else ""
