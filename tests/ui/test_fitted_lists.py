import prism
import pytest

from candide.ui.fitted_lists import fitted_tree
from candide.ui.search import Hit
from candide.ui.search_view import HitsTree


def _below(hits: int) -> float:
    source = HitsTree()
    source.show([Hit(f"f{at}.py", at + 1, 0, "use") for at in range(hits)])

    class Column(prism.Model):
        uses = prism.tree_field(source)
        below = prism.label("below")

        def view(self, vb):
            fitted_tree(vb, self.uses, 6, detail=False)
            vb.widget(self.below)

    column = Column()
    return prism._rect(column, column.below, 400, 800)[1]


def test_a_fitted_tree_follows_its_rows_up_to_its_most():
    if not hasattr(prism, "_rect"):
        pytest.skip("a PRISM that says where widgets are")
    none, one, many, more = _below(0), _below(1), _below(40), _below(80)
    assert none < one < many == more  # nothing for no row; past its most, it scrolls
    assert many < 400  # never half the column
