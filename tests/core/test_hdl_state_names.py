"""The names of a state machine's states in the waves of a simulation, whichever library wrote them."""

import importlib.util
import pathlib

from candide.core.vcd import read_vcd

_HELPER = pathlib.Path(__file__).parents[2] / "src/candide/hdl_helper/candide_hdl.py"


def _helper():
    spec = importlib.util.spec_from_file_location("candide_hdl_tested", _HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Signal:
    def __init__(self, width, names=None):
        self.width = width
        if names is not None:
            self._enumeration = names

    def __len__(self):
        return self.width


def test_the_states_are_named(tmp_path):
    helper = _helper()
    as_bits = "".join(f"{byte:08b}" for byte in b"RUN")
    file = tmp_path / "waves.vcd"
    file.write_text(
        "$var wire 2 ! state $end\n$var wire 1 \" busy $end\n$var wire 24 # other_state $end\n$var wire 2 $ count $end\n$enddefinitions $end\n"
        f"#0\nb00 !\n0\"\nb{as_bits} #\nb01 $\n#5\nb01 !\n1\"\nb01 $\n"
    )
    states = helper._states_of({_Signal(2, {0: "IDLE", 1: "RUN"}): "!", _Signal(1, {0: "FREE", 1: "TAKEN"}): '"', _Signal(2, {1: "RUN"}): "#", _Signal(2): "$"})
    helper._add_timescale(str(file), states)
    waves = {signal.name: (signal.kind, list(signal.trace.values)) for signal in read_vcd(file).signals}
    assert waves == {"state": ("text", ["IDLE", "RUN"]), "busy": ("text", ["FREE", "TAKEN"]), "other_state": ("text", ["RUN"]), "count": ("bits", ["01"])}
