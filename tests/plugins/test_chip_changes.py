"""What a build changed on the chip since the one before."""

import json
import os
import pathlib

from candide.plugins.chip_changes import before_of, changes_text, keep, part_changes, use_changes
from candide.plugins.chip_layout import LayoutError, read_layout
from candide.plugins.chip_reader import ChipReader
from plugins.test_chip_layout import CELLS, NAMES, PLACED, REPORT, ROOT, _cell


def _was():
    """One register less in d1, no fifo, and a module that is no longer there; slower."""
    cells = {name: cell for name, cell in CELLS.items() if name not in ("d1.n_FF_Q_3", "$flatten\\u2.\\fifo.$abc$1")}
    cells |= {f"old.n{number}_LUT4": _cell("LUT4", f"X1Y1/LUT{number}") for number in range(3)}
    report = json.loads(REPORT)
    report["critical_paths"][1]["path"][0]["delay"] = 2
    report["utilization"]["TRELLIS_COMB"]["used"] = 7
    return json.dumps({"modules": {"top": {"cells": cells, "netnames": NAMES}}}), json.dumps(report)


def test_what_each_module_has_more_or_less():
    now, before = read_layout(PLACED, REPORT, ROOT), read_layout(*_was(), ROOT)
    assert part_changes(now, before) == {"d1": 1, "u2.fifo": 1, "old": -3}
    assert use_changes(now, before) == {"TRELLIS_COMB": -4}
    assert changes_text(now, before) == (
        "Since the build before:\n  old: -3 cells\n  d1: +1 cells\n  u2.fifo: +1 cells\n  slowest path: 1.75 ns, 2.50 before"
    )
    assert changes_text(now, now) == "" and changes_text(now, None) == ""


def test_the_files_of_the_build_before_are_kept_and_read(tmp_path):
    made = tmp_path / "made"
    made.mkdir()
    reader = ChipReader(tmp_path, lambda: "made", list)
    was_placed, was_report = _was()
    (made / "top.pnr.json").write_text(was_placed)
    (made / "report.json").write_text(was_report)
    assert reader.before() is None and reader.layout().path.delay == 2.5
    for file in ("made/top.pnr.json", "made/report.json", "made/never.json"):
        keep(tmp_path, file)
    assert sorted(os.listdir(made)) == ["report.before.json", "top.pnr.before.json"]
    try:
        reader.layout()
    except LayoutError as error:  # the one before is not shown as the last one
        assert "build the project first" in str(error)
    (made / "top.pnr.json").write_text(PLACED)
    (made / "report.json").write_text(REPORT)
    assert reader.layout().path.delay == 1.75 and reader.before().path.delay == 2.5
    assert reader.before() is reader.before()  # read once
    keep(tmp_path, "made/gone.json")
    (made / "top.pnr.before.json").write_text("{")
    assert reader.before() is None
    assert before_of(pathlib.PurePosixPath("a/top.pnr.json").as_posix()) == "a/top.pnr.before.json"
