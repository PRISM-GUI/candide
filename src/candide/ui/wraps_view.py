"""What the Meson panel's Wraps tab shows: a row per wrap, then the keys an update dropped.
Pure: wraps and what was read about them in, rows out."""

from __future__ import annotations

from collections.abc import Collection

from candide.plugins.meson_wraps import Wrap
from candide.ui.git_view import Row


def _flags(wrap: Wrap, status: dict[str, str], stale: dict[str, list[str]], older: Collection[str]) -> list[str]:
    return [
        flag
        for flag, wrong in (
            ("outdated", status.get(wrap.name) == "outdated"),
            ("not downloaded", not wrap.downloaded),
            ("patch files differ", bool(stale.get(wrap.name))),
            ("downloaded with an older wrap", wrap.name in older),
        )
        if wrong
    ]


def _wrap_label(wrap: Wrap, status: dict[str, str], stale: dict[str, list[str]], older: Collection[str]) -> str:
    kind = "" if wrap.kind == "wrap-file" else f"({wrap.kind.removeprefix('wrap-')})"
    head = " ".join(part for part in (wrap.name, wrap.version, kind) if part)
    return " · ".join([head, *_flags(wrap, status, stale, older)])


def _lost_rows(lost: dict[str, dict[str, dict[str, str]]]) -> list[Row]:
    rows = [
        Row(f"  {name}: {', '.join(sorted(key for keys in sections.values() for key in keys))}", ("lost", name))
        for name, sections in lost.items()
        if sections
    ]
    return [Row(f"Lost on update ({len(rows)})", None), *rows] if rows else []


def wrap_rows(
    wraps: list[Wrap],
    status: dict[str, str],
    lost: dict[str, dict[str, dict[str, str]]],
    stale: dict[str, list[str]],
    older: Collection[str] = (),
) -> list[Row]:
    rows = [Row(_wrap_label(wrap, status, stale, older), ("wrap", wrap.name)) for wrap in wraps]
    return rows + _lost_rows(lost) if rows else []
