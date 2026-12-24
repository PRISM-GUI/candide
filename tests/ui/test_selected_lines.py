import pytest

from candide.ui.context_menus import selected_lines


@pytest.mark.parametrize("selection, lines", [
    (((4, 3), (4, 3)), (5, 5)), (((4, 0), (4, 0)), (5, 5)), (((1, 0), (3, 0)), (2, 3)), (((3, 2), (1, 5)), (2, 4)),
])
def test_the_lines_of_a_selection(selection, lines):
    assert selected_lines(selection) == lines
