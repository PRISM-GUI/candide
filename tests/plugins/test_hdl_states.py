"""State machines found in the cells Yosys has: what leads from one state to the other, whatever the language."""

import time

import pytest

from candide.plugins.hdl_states import Change, State, amaranth_state_names, drivers_of, machine_of, state_names

STATE, NEXT = [10, 11], [20, 21]
NAMES = {(2,): "go", (3,): "done", (4,): "rst", (10, 11): "state"}


def _cell(type, y, parameters=None, **pins):
    directions = {name: "input" for name in pins} | ({"Y": "output"} if y else {})
    return {"type": type, "attributes": {"src": "a.v:4.3-9.10"}, "parameters": parameters or {}, "connections": pins | ({"Y": y} if y else {}), "port_directions": directions}


def _register(type="$dff", parameters=None, **more):
    cell = _cell(type, None, parameters, CLK=[9], D=NEXT, Q=STATE, **more)
    cell["port_directions"]["Q"] = "output"
    return cell


def _is(value, out):
    return _cell("$eq", [out], A=STATE, B=list(reversed(value)))


# case (state) 0: if (go) 1; 1: 2; 2: if (done) 0; endcase
CELLS = [
    _is("00", 30), _is("01", 31), _is("10", 32),
    _cell("$mux", [40, 41], A=STATE, B=["1", "0"], S=[2]),
    _cell("$mux", [42, 43], A=STATE, B=["0", "0"], S=[3]),
    _cell("$pmux", [50, 51], A=STATE, B=[40, 41, "0", "1", 42, 43], S=[30, 31, 32]),
    _cell("$mux", NEXT, A=[50, 51], B=["0", "0"], S=[4]),
]


def _named(bits):
    return NAMES.get(bits, "")


def test_the_states_and_what_leads_from_one_to_the_other():
    machine = machine_of(_register(), drivers_of(CELLS), _named)
    assert machine.states == (State(0, True), State(1, False), State(2, False))
    assert machine.changes == (Change(0, 1, "go"), Change(1, 2, ""), Change(2, 0, "done"))
    assert [(change.target, change.when) for change in machine.anywhere] == [(0, "rst")]
    assert (machine.path, machine.line) == ("a.v", 3)


def test_a_reset_without_a_clock_says_where_it_starts():
    cells = [*CELLS[:-1], _cell("$mux", NEXT, A=[50, 51], B=[50, 51], S=[4])]
    machine = machine_of(_register("$adff", {"ARST_VALUE": "00"}, ARST=[4]), drivers_of(cells), _named)
    assert machine.states[0] == State(0, True) and machine.anywhere == ()


def test_what_is_not_a_state_machine_is_not_taken_for_one():
    count = [_cell("$add", NEXT, A=STATE, B=["1"])]
    assert machine_of(_register(), drivers_of(count), _named) is None
    chosen = [_cell("$mux", NEXT, A=["0", "1"], B=["1", "0"], S=[2])]  # one of two values, whatever it was
    assert machine_of(_register(), drivers_of(chosen), _named) is None
    assert machine_of(_register(), drivers_of([]), _named) is None


def test_a_chain_of_ifs_says_what_was_refused_before():
    cells = [
        _is("00", 30), _cell("$logic_and", [33], A=[30], B=[2]), _cell("$logic_not", [34], A=[3]), _cell("$logic_and", [35], A=[30], B=[34]),
        _cell("$mux", [40, 41], A=["0", "0"], B=["1", "1"], S=[35]),
        _cell("$mux", NEXT, A=[40, 41], B=["1", "0"], S=[33]),
    ]
    machine = machine_of(_register(), drivers_of(cells), _named)
    assert machine.changes == (Change(0, 1, "go"), Change(0, 3, "not go and not done"), Change(1, 0, ""), Change(3, 0, ""))


def test_the_names_the_code_gives_the_states():
    vhdl = "architecture rtl of a is\n type states is (idle, -- waits\n load, send);\n signal old, state : states := idle;\nbegin"
    assert state_names(vhdl, "state") == {0: "idle", 1: "load", 2: "send"}
    verilog = """localparam IDLE = 2'b00, LOAD = 2'd1; // SEND = 7
    parameter SEND = 'h2, WIDTH = 1;
    case (state) IDLE, OTHER: if (go) state <= LOAD; SEND: state <= IDLE; endcase"""
    assert state_names(verilog, "state") == {0: "IDLE", 1: "LOAD", 2: "SEND"}
    assert state_names("signal state : unsigned(1 downto 0);", "state") == {}


def test_amaranth_numbers_the_states_in_the_order_they_are_named():
    code = """def elaborate(self, platform):
    with m.FSM():
        with m.State("OTHER"): pass
    with m.FSM() as fsm:
        with m.State("IDLE"):
            with m.If(self.go): m.next = "SEND"
        with m.State("LOAD"):
            m.next = "SEND"

        with m.State('SEND'):
            m.next = "IDLE"
    m.next = "NOT"
"""
    assert amaranth_state_names(code, 3) == {0: "IDLE", 1: "SEND", 2: "LOAD"}
    assert amaranth_state_names(code, 1) == {0: "OTHER"}
    assert amaranth_state_names(code, 2) == {} == amaranth_state_names("", 3)
    assert amaranth_state_names(code + code.replace("LOAD", "STORE"), 3) == {}  # which of the two it is, is not known


def test_a_case_whose_tests_are_compared_at_once_with_a_pattern():
    """As GHDL writes one."""
    cells = [
        _is("00", 30), _is("01", 31), _is("10", 32),
        _cell("$eq", [33], A=[32, 31, 30], B=["0", "0", "1"]), _cell("$eq", [34], A=[32, 31, 30], B=["0", "1", "0"]),
        _cell("$eq", [35], A=[32, 31, 30], B=["1", "0", "0"]),
        _cell("$mux", [40, 41], A=STATE, B=["1", "0"], S=[2]),
        _cell("$pmux", NEXT, A=["x", "x"], B=[40, 41, "0", "1", "0", "0"], S=[33, 34, 35]),
    ]
    machine = machine_of(_register(), drivers_of(cells), _named, started="00")
    assert machine.changes == (Change(0, 1, "go"), Change(1, 2, ""), Change(2, 0, ""))


@pytest.mark.parametrize("piece", ["signal ", "type t is (", "case (state) ", "localparam ", "x" * 50, "state <= ", "signal state,", "a = 'h1 "])
def test_a_text_made_to_be_slow_is_read_at_once(piece):
    code = "signal state : t " + piece * (400_000 // len(piece))
    started = time.monotonic()
    state_names(code, "state")
    assert time.monotonic() - started < 2


def test_names_are_found_however_they_are_declared():
    assert state_names("p : process is\n  variable other, State : kind;\nbegin; type kind is (IDLE, -- a; b\n RUN);", "state") == {0: "IDLE", 1: "RUN"}
    nested = "parameter A = 0, B = 1;\ncase (state) A: case (other) C: x = 1; endcase endcase\ncase (state) B: y = 1; endcase"
    assert state_names(nested, "state") == {0: "A", 1: "B"}


@pytest.mark.parametrize("listed, names", [
    ("{IDLE, LOAD, SEND}", {0: "IDLE", 1: "LOAD", 2: "SEND"}),
    ("{IDLE = 2'd1, LOAD, SEND = 'h8}", {1: "IDLE", 2: "LOAD", 8: "SEND"}),
    ("{IDLE = WIDTH, LOAD, SEND = 4}", {4: "SEND"}),  # counted from what is not known
    ("{STEP[4], IDLE, SEND = 6}", {6: "SEND"}),
])
def test_a_systemverilog_enumeration_counts_by_itself(listed, names):
    code = f"typedef enum logic [3:0] {listed} state_t; state_t state;\ncase (state) IDLE: state <= LOAD; LOAD: state <= SEND; endcase"
    assert state_names(code, "state") == names


def test_names_shared_by_several_modules():
    code = "case (state) p::IDLE: state <= p::RUN; p::RUN: state <= LAST; endcase"
    assert state_names(code, "state", "typedef enum {IDLE, RUN} t; localparam LAST = 7;") == {0: "IDLE", 1: "RUN", 7: "LAST"}
    assert state_names("localparam LAST = 3;" + code, "state", "localparam LAST = 7;") == {3: "LAST"}  # its own comes first
    assert state_names("signal state : t;", "state", "type t is (idle, run);") == {0: "idle", 1: "run"}


def test_an_enumeration_that_starts_at_a_huge_number_is_not_counted():
    """Each name after it would hold a number as large: 100,000 of them after one of a million digits are 100 GB."""
    code = f"typedef enum {{A = 'h{'f' * 1000}, S1, S2}} t; localparam B = 3; state <= S1; state <= B;"
    assert state_names(code, "state") == {3: "B"}
