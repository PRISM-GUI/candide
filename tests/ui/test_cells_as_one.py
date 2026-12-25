from candide.ui.cells_as_one import CellsAsOne


class _Document:
    def __init__(self, caret=(0, 0)):
        self.caret, self.uses, self.call_hint = caret, [], None

    def set_uses(self, uses):
        self.uses = uses

    def set_call_hint(self, *hint):
        self.call_hint = hint

    def end_call_hint(self):
        self.call_hint = None


def test_lines_are_counted_over_all_the_cells():
    above, here, below = _Document(), _Document((1, 4)), _Document()
    cells = CellsAsOne("a\nb\nf(a)\na\n", {0: above, 1: here, 3: below}, 1)
    assert cells.caret == (2, 4)
    cells.set_uses([(0, 0, 1), (2, 2, 3), (3, 0, 1)])
    assert (above.uses, here.uses, below.uses) == ([(0, 0, 1)], [(1, 2, 3)], [(0, 0, 1)])
    assert cells.uses == [(0, 0, 1), (2, 2, 3), (3, 0, 1)]
    cells.set_call_hint((2, 1), "f(x)", (2, 3), "")
    assert here.call_hint == ((1, 1), "f(x)", (2, 3), "") == cells.call_hint
    cells.end_call_hint()
    assert here.call_hint is None and above.call_hint is None
