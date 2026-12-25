import pytest

from candide.core import vcd
from candide.core.vcd import read_vcd

GHDL = """$date
  Fri Dec 25 00:37:10 2026
$end
$version
  GHDL v0
$end
$timescale
  1 fs
$end
$scope module standard $end
$upscope $end
$scope module counter_tb $end
$var reg 1 ! clk $end
$var reg 4 $ count[3:0] $end
$scope module dut $end
$var reg 1 & clk $end
$comment state is not handled $end
$var string 8 * state $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
bUUUU $
0&
sidle *
#5000000
1!
b0101 $
1&
scounting *
#10000000
0!
0&
"""
ICARUS = """$timescale
\t1ps
$end
$scope module counter_tb $end
$var wire 4 ! count [3:0] $end
$var reg 1 " clk $end
$var real 1 % level $end
$scope module dut $end
$var wire 1 " clk $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
$dumpvars
bx !
r0.5 %
0"
$end
#5000
b11 !
1"
#80000
"""


def _read(tmp_path, text, **limits):
    path = tmp_path / "waves.vcd"
    path.write_text(text)
    return read_vcd(path, **limits)


def _named(waves):
    return {signal.path: signal for signal in waves.signals}


def _changes(signal):
    return list(zip(signal.trace.times, signal.trace.values))


def test_ghdl_signals_are_read_with_their_modules(tmp_path):
    waves = _read(tmp_path, GHDL)
    signals = _named(waves)
    assert list(signals) == ["counter_tb.clk", "counter_tb.count", "counter_tb.dut.clk", "counter_tb.dut.state"]
    assert signals["counter_tb.count"].width == 4
    assert (waves.exponent, waves.end) == (-15, 10_000_000)
    assert _changes(signals["counter_tb.clk"]) == [(0, "0"), (5_000_000, "1"), (10_000_000, "0")]
    assert _changes(signals["counter_tb.count"]) == [(0, "uuuu"), (5_000_000, "0101")]
    assert _changes(signals["counter_tb.dut.state"]) == [(0, "idle"), (5_000_000, "counting")]
    assert signals["counter_tb.dut.state"].kind == "text"


def test_icarus_signals_of_one_wire_share_their_changes(tmp_path):
    signals = _named(_read(tmp_path, ICARUS))
    assert signals["counter_tb.clk"].trace is signals["counter_tb.dut.clk"].trace
    assert _changes(signals["counter_tb.count"]) == [(0, "x"), (5000, "11")]
    assert _changes(signals["counter_tb.level"]) == [(0, "0.5")]
    assert signals["counter_tb.level"].kind == "real"


def test_the_end_is_the_last_time_written_even_without_a_change(tmp_path):
    assert _read(tmp_path, ICARUS).end == 80_000


def test_a_value_written_again_or_twice_at_a_time_is_one_change(tmp_path):
    signals = _named(_read(tmp_path, ICARUS + '1"\n0"\n#90000\n0"\n'))
    assert _changes(signals["counter_tb.clk"]) == [(0, "0"), (5000, "1"), (80_000, "0")]


def test_the_value_at_a_time_and_its_neighbours(tmp_path):
    clock = _named(_read(tmp_path, GHDL))["counter_tb.clk"].trace
    assert [clock.at(time) for time in (-1, 0, 4_999_999, 5_000_000, 99_000_000)] == [None, "0", "0", "1", "0"]
    assert clock.next_change(0) == 5_000_000
    assert clock.next_change(10_000_000) is None
    assert clock.previous_change(10_000_000) == 5_000_000
    assert clock.previous_change(0) is None


def test_reading_stops_at_the_limits_and_says_it(tmp_path):
    text = ICARUS + "".join(f'#{90_000 + step}\n{step % 2}"\n' for step in range(1000))
    waves = _read(tmp_path, text, most_changes=100)
    assert "100 changes" in waves.note
    assert waves.end < 90_200
    small = _read(tmp_path, text, most_bytes=600)
    assert small.note and small.end >= 80_000
    assert not _read(tmp_path, text).note


def test_a_file_cut_in_the_middle_is_read_up_to_there(tmp_path):
    waves = _read(tmp_path, GHDL[: GHDL.index("b0101 $") + 3])
    assert waves.end == 5_000_000


def test_a_block_boundary_changes_nothing(tmp_path, monkeypatch):
    whole = _read(tmp_path, GHDL)
    monkeypatch.setattr(vcd, "_BLOCK", 7)
    assert _read(tmp_path, GHDL) == whole


@pytest.mark.parametrize("text", ["", "hello world", "$scope module a $end $var wire 1 ! a $end", "\x00" * 5000])
def test_what_is_no_vcd_is_refused_with_a_reason(tmp_path, text):
    with pytest.raises(vcd.WavesError):
        _read(tmp_path, text)


def test_escape_codes_in_names_and_values_do_not_get_through(tmp_path):
    text = GHDL.replace("state $end", "st\x1b[31mate $end").replace("sidle", "si\x1b]0;x\x07dle")
    waves = _read(tmp_path, text)
    said = "".join(signal.path + "".join(signal.trace.values) for signal in waves.signals)
    assert said.isprintable()


def test_a_word_without_an_end_does_not_fill_the_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(vcd, "_BLOCK", 100)
    monkeypatch.setattr(vcd, "_LONGEST_WORD", 1000)
    with pytest.raises(vcd.WavesError):
        _read(tmp_path, GHDL + "b" + "0" * 5000 + " $\n")


@pytest.mark.parametrize("width", ["0", "-3", "999999999", "x"])
def test_a_width_that_makes_no_sense_is_refused(tmp_path, width):
    with pytest.raises(vcd.WavesError):
        _read(tmp_path, GHDL.replace("reg 4 $", f"reg {width} $"))


def test_a_parameter_is_no_signal_to_show_first(tmp_path):
    from candide.core.waves_view import first_signals

    waves = _read(tmp_path, ICARUS.replace("$scope module dut", "$var parameter 32 & WIDTH $end\n$scope module dut"))
    assert "counter_tb.WIDTH" in _named(waves)
    assert [signal.path for signal in first_signals(waves)] == ["counter_tb.count", "counter_tb.clk", "counter_tb.level"]
