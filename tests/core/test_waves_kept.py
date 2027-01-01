import json

from candide.core.vcd import Signal, Waves
from candide.core.waves_kept import WavesKept
from candide.core.waves_view import Row

COUNT, CLOCK = Signal(("tb",), "count", 8, "bits", None), Signal(("tb",), "clk", 1, "bits", None)


def _waves(*signals):
    return Waves(signals, -15, 10)


def test_the_order_and_the_radix_come_back_for_the_signals_that_are_still_there(tmp_path):
    kept = WavesKept(tmp_path)
    kept.note("tb", [Row(COUNT, "bin", True, "#0a0b0c", tall=12), Row(CLOCK)])
    kept.write(kept.text())
    again = WavesKept(tmp_path)
    assert again.rows("tb", _waves(CLOCK, COUNT)) == (Row(COUNT, "bin", True, "#0a0b0c", tall=12), Row(CLOCK))
    assert again.rows("tb", _waves(CLOCK)) == (Row(CLOCK),)
    assert again.rows("other", _waves(CLOCK)) == ()
    again.note("tb", [])
    assert again.rows("tb", _waves(CLOCK)) == ()


def test_a_file_somebody_else_wrote_is_read_with_care(tmp_path):
    (tmp_path / "waves.kept").write_text(json.dumps({"tb": [["tb.clk", "roman"], ["tb.clk"], 3, ["tb.clk", "dec"], ["tb.count", "hex", False, "red"], ["tb.count", "hex", 1, ""]], "x": 4}))
    assert WavesKept(tmp_path).rows("tb", _waves(CLOCK, COUNT)) == (Row(CLOCK, "dec"), Row(COUNT, "hex"))
    (tmp_path / "waves.kept").write_text(json.dumps({"tb": [["tb.clk", "dec", True, ""], ["tb.count", "hex", True, "", 10**9]]}))
    assert WavesKept(tmp_path).rows("tb", _waves(CLOCK, COUNT)) == (Row(CLOCK, "dec", True), Row(COUNT, "hex", True))  # no colour nor height
    (tmp_path / "waves.kept").write_text("[1]")
    assert WavesKept(tmp_path).rows("tb", _waves(CLOCK)) == ()
