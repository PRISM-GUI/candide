"""A version of the local history as a row among a file's commits, and in words."""

from __future__ import annotations

import datetime
import time
from dataclasses import dataclass

from candide.core.local_history import CHANGED, DELETED, FOUND, SAVED, Version
from candide.plugins.git_log import LoggedCommit

TAKE_BACK = "Take this version back"
_KINDS = {FOUND: "As it was before", SAVED: "Saved", CHANGED: "Changed on the disk", DELETED: "Deleted"}


@dataclass(frozen=True)
class KeptVersion(LoggedCommit):
    version: Version


def day(at: int) -> str:
    try:
        return datetime.datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, ValueError, OSError):  # a commit may hold any number
        return ""


def short_day(at: int) -> str:
    """For a narrow column: the hour of today's, else the day."""
    date, _, hour = day(at).partition(" ")
    return hour if date == day(int(time.time())).partition(" ")[0] else date


def as_row(version: Version) -> KeptVersion:
    return KeptVersion(f"kept {version.id}", (), version.by, int(version.time), (), _KINDS[version.kind], version)


def said(version: Version) -> str:
    by = f", {version.by}" if version.by else ""
    return f"{day(int(version.time))}  {_KINDS[version.kind]}{by}"
