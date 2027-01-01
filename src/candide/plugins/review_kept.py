"""What the user leaves of a review between two sittings: comments not sent, files seen, text typed. A file for each
review, in the user's settings. Two windows may have the same review open: each write takes in what the other one
changed since. simplify: not when both write in the same instant; a lock on the file if that is ever seen."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import pathlib
from collections.abc import Callable
from dataclasses import dataclass, field

from candide.core.files import read_json, set_aside, when_not_read, write_atomic
from candide.plugins.github_model import Draft

_MOST_BYTES = 4 * 1024 * 1024
_LOGGER = logging.getLogger(__name__)
_FOLDER, _ONE_FILE = "review_drafts", "review_drafts.json"  # the second: every review's, until 2026-12-25


@dataclass
class Kept:
    head: str = ""  # the version the drafts are about
    drafts: list[Draft] = field(default_factory=list)
    seen: dict[str, str] = field(default_factory=dict)  # path -> digest of the changes seen
    typed: dict[tuple[str, str, int], str] = field(default_factory=dict)  # at a place, not added
    was: Kept | None = field(default=None, repr=False, compare=False)  # on the disk when it was read; None: never read


class KeptReviews:
    """{"key": "SciQLop/speasy#12", "head": commit, "drafts": [...], "seen": {path: digest},
    "typed": [[path, side, line, text], ...]}"""

    def __init__(self, settings: pathlib.Path):
        self._folder = settings / _FOLDER
        self._split(settings / _ONE_FILE)

    def read(self, key: str) -> Kept:
        entry = read_json(self._path(key), _MOST_BYTES)
        if not isinstance(entry, dict):
            return _as_read(Kept())
        seen, drafts = entry.get("seen"), entry.get("drafts")
        return _as_read(
            Kept(
                str(entry.get("head", "")),
                [draft for draft in map(_draft, drafts if isinstance(drafts, list) else []) if draft],
                {str(path): str(digest) for path, digest in seen.items()} if isinstance(seen, dict) else {},
                _typed(entry.get("typed")),
            )
        )

    def write(self, key: str, head: str, kept: Kept) -> Kept:
        """What is kept now: `kept`, with what another window changed since it was read. Its `head` is another one when that
        window has comments on another version: the new comments of this one are then among what was typed."""
        ours = dataclasses.replace(kept, head=head)
        now = ours if kept.was is None else _both(ours, self.read(key), kept.was)
        self._store(key, now)
        return _as_read(now)

    def _store(self, key: str, kept: Kept) -> None:
        path = self._path(key)
        if path.exists() and not isinstance(read_json(path, _MOST_BYTES), dict):
            set_aside(path)
        if not (kept.drafts or kept.seen or kept.typed):
            path.unlink(missing_ok=True)
            return
        drafts = [dataclasses.asdict(draft) for draft in kept.drafts]
        self._write(key, {"head": kept.head, "drafts": drafts, "seen": kept.seen, "typed": [[*place, text] for place, text in kept.typed.items()]})

    def forget(self, gone: Callable[[str], bool]) -> None:
        forget_files(self._folder, _MOST_BYTES, gone)

    def _path(self, key: str) -> pathlib.Path:
        return self._folder / file_name(key)

    def _write(self, key: str, entry: dict) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        write_atomic(self._path(key), json.dumps({"key": key, **entry}, indent=1))

    def _split(self, every: pathlib.Path) -> None:
        """Renamed first: of two windows that start together, one does it. One that cannot be read stays under that name."""
        mine = every.with_name(f"{every.name}.{os.getpid()}")
        try:
            when_not_read(lambda: every.rename(mine))
            entries = read_json(mine, _MOST_BYTES)
            if isinstance(entries, dict):
                for key, entry in entries.items():
                    if isinstance(entry, dict) and not self._path(key).exists():
                        self._write(key, entry)
                mine.unlink()
        except FileNotFoundError:
            pass
        except OSError as error:
            _LOGGER.warning("the drafts of reviews stay in %s: %s", mine, error)


def _as_read(kept: Kept) -> Kept:
    """With a copy of itself, to tell later what was changed in it."""
    return dataclasses.replace(kept, was=Kept(kept.head, [*kept.drafts], {**kept.seen}, {**kept.typed}))


def _both(ours: Kept, theirs: Kept, was: Kept) -> Kept:
    added = [draft for draft in ours.drafts if draft not in was.drafts and draft not in theirs.drafts]
    left = [draft for draft in theirs.drafts if draft in ours.drafts or draft not in was.drafts]
    typed = _changed_by_both(ours.typed, theirs.typed, was.typed, _joined)
    seen = _changed_by_both(ours.seen, theirs.seen, was.seen, lambda mine, _other: mine)
    if left and added and theirs.head != ours.head:  # their lines are those of two versions
        typed |= {place: _joined(draft.body, typed.get(place, "")) for draft in added for place in [(draft.path, draft.side, draft.line)]}
        return Kept(theirs.head, left, seen, typed)
    return Kept(theirs.head if left else ours.head, [*left, *added], seen, typed)


def _changed_by_both(ours: dict, theirs: dict, was: dict, both: Callable[[str, str], str]) -> dict:
    """`both`: what holds where the two changed the same one, and neither took it away."""

    def value(key) -> str | None:
        mine, other, before = ours.get(key), theirs.get(key), was.get(key)
        if mine == before or other == before:
            return other if mine == before else mine
        return both(mine, other) if mine is not None and other is not None else mine if other is None else other

    return {key: found for key in {**theirs, **ours} if (found := value(key)) is not None}


def _joined(mine: str, other: str) -> str:
    return mine if other in mine else other if mine in other else f"{other}\n\n{mine}"


def file_name(key: str) -> str:
    return f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"


def forget_files(folder: pathlib.Path, most_bytes: int, gone: Callable[[str], bool]) -> None:
    """Deletes what is kept of the reviews whose key is `gone`."""
    for path in folder.glob("*.json"):
        entry = read_json(path, most_bytes)
        if isinstance(entry, dict) and gone(str(entry.get("key", ""))):
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                _LOGGER.warning("%s stays: %s", path, error)


def _typed(entries: object) -> dict[tuple[str, str, int], str]:
    try:
        return {(str(path), str(side), int(line)): str(text) for path, side, line, text in entries or ()}
    except (TypeError, ValueError):  # not ours
        return {}


def _draft(entry: object) -> Draft | None:
    try:
        return Draft(**entry)
    except TypeError:  # not ours
        return None
