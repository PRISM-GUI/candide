from prism import icons

from candide.ui.window_tree import WidgetSource

WIDGETS = [
    {"code": "Lab", "x": 0, "y": 0, "width": 400, "height": 300},
    {"code": "Lab::group", "x": 10, "y": 10, "width": 200, "height": 100},
    {"code": "Lab::group::rate", "x": 20, "y": 20, "width": 100, "height": 28},
    {"code": "Lab::group::name", "x": 20, "y": 60, "width": 100, "height": 28},
    {"code": "Lab::box", "x": 10, "y": 220, "width": 100, "height": 28},
]


def _tree(widgets=WIDGETS):
    tree = WidgetSource()
    tree.show("lab.py", [dict(widget) for widget in widgets])
    return tree


def test_a_row_is_the_last_part_of_the_name_with_its_size():
    tree = _tree()
    lab, box = tree.root_at(0), tree.child_at(tree.root_at(0), 1)
    rate = tree.child_at(tree.child_at(lab, 0), 0)
    assert (tree.label(lab), tree.note(lab)) == ("Lab", "400 \u00d7 300")
    assert (tree.label(rate), tree.note(rate)) == ("rate", "100 \u00d7 28")
    assert (tree.label(box), tree.note(box)) == ("box", "100 \u00d7 28")
    assert tree.index(rate) == 2 and tree.index(lab) == 0


def test_a_name_with_dots_is_read_as_one_with_double_colons():
    tree = _tree([{"code": "Lab", "x": 0, "y": 0, "width": 400, "height": 300}, {"code": "Lab.rate", "x": 10, "y": 10, "width": 100, "height": 28}])
    rate = tree.child_at(tree.root_at(0), 0)
    assert (tree.label(rate), tree.note(rate)) == ("rate", "100 \u00d7 28")


def test_a_widget_inside_one_of_another_class_says_whose_it_is():
    tree = _tree([WIDGETS[0], {"code": "Knob::level", "x": 10, "y": 10, "width": 100, "height": 28}])
    assert tree.note(tree.child_at(tree.root_at(0), 0)) == "Knob, 100 \u00d7 28"


def test_a_row_that_holds_others_says_so_and_the_first_ones_are_open():
    tree = WidgetSource()
    opened = tree.show("lab.py", WIDGETS)
    lab, group = tree.root_at(0), tree.child_at(tree.root_at(0), 0)
    rate = tree.child_at(group, 0)
    assert tree.has_children(lab) and not tree.has_children(rate)
    assert tree.icon(lab) == icons.symbol_class and tree.icon(rate) == icons.symbol_field
    assert tree.parent(group) == lab and tree.parent(lab) is None
    assert opened == [lab, group]


def test_a_node_keeps_its_number_when_the_widgets_come_again():
    tree = _tree()
    lab, group = tree.root_at(0), tree.child_at(tree.root_at(0), 0)
    assert tree.show("lab.py", []) == []
    assert tree.show("lab.py", [dict(widget) for widget in WIDGETS]) == []  # closed by the user, it stays closed
    assert tree.root_at(0) == lab and tree.child_at(lab, 0) == group and tree.index(group) == 1


def test_the_same_names_in_another_program_are_other_rows():
    tree = _tree()
    lab = tree.root_at(0)
    opened = tree.show("other.py", WIDGETS)
    assert tree.root_at(0) != lab and tree.root_at(0) in opened and tree.index(lab) is None
