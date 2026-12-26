from array import array

from candide.core.vcd import Signal, Trace, Waves
from candide.core.waves_unknown import unknown_text


def _waves(**values):
    """`dut__count="x"`: a signal of the module dut in the test bench tb, with its values."""
    signals = []
    for path, said in values.items():
        *scope, name = path.split("__")
        signals.append(Signal(("tb", *scope), name, 1, "bits", Trace(array("q", range(len(said))), list(said))))
    return Waves(tuple(signals), -9, 10)


def test_a_register_without_a_first_value_is_named_before_the_wires_that_show_it():
    said = unknown_text(_waves(clk="0101", led="x", dut__count="x", dut__led="x"))
    assert said == "count and led never have a known value: a register needs a first one, or a reset"


def test_many_are_counted():
    assert unknown_text(_waves(a="x", b="u", c="x", d="x", e="x")).startswith("a, b, c and 2 others never have")
    assert unknown_text(_waves(a="x")).startswith("a never has")


def test_nothing_is_said_of_what_is_known_at_last_or_of_what_stays_inside():
    assert unknown_text(_waves(led="x01", clk="01")) == ""
    assert unknown_text(_waves(clk="01", dut__memory="x")) == ""
    assert unknown_text(Waves((), -9, 0)) == ""
