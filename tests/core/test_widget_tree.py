import time

from candide.core.widget_tree import nested, size_of


def _widget(code, x, y, width, height):
    return {"code": code, "x": x, "y": y, "width": width, "height": height}


def _named(widgets):
    """Each widget with what holds it, by the names the code gives them."""
    nodes = nested(widgets)
    return [(widgets[node.index]["code"], None if node.parent is None else widgets[node.parent]["code"]) for node in nodes]


def test_a_widget_is_inside_the_last_one_before_it_that_holds_it():
    widgets = [
        _widget("Lab", 0, 0, 400, 300),
        _widget("Lab::group", 10, 10, 200, 100),
        _widget("Lab::group::rate", 20, 20, 100, 28),
        _widget("Lab::group::name", 20, 60, 100, 28),
        _widget("Lab::bottom", 10, 220, 100, 28),
    ]
    assert _named(widgets) == [
        ("Lab", None),
        ("Lab::group", "Lab"),
        ("Lab::group::rate", "Lab::group"),
        ("Lab::group::name", "Lab::group"),
        ("Lab::bottom", "Lab"),
    ]


def test_two_widgets_with_the_same_rectangle_are_one_inside_the_other():
    widgets = [_widget("Lab", 0, 0, 400, 300), _widget("Lab::over", 0, 0, 400, 300), _widget("Lab::over::more", 0, 0, 400, 300)]
    assert _named(widgets) == [("Lab", None), ("Lab::over", "Lab"), ("Lab::over::more", "Lab::over")]


def test_a_pixel_of_tolerance_on_each_side_and_no_more():
    lab = _widget("Lab", 10, 10, 100, 50)
    assert _named([lab, _widget("Lab::label", 9, 9, 102, 52)]) == [("Lab", None), ("Lab::label", "Lab")]
    assert _named([lab, _widget("Lab::icon", 7, 10, 105, 50)]) == [("Lab", None), ("Lab::icon", None)]


def test_one_beside_the_others_is_a_root_where_there_is_nothing_around_it():
    widgets = [_widget("Lab", 0, 0, 400, 300), _widget("Lab::rate", 20, 20, 100, 28), _widget("Popup", 500, 0, 200, 100)]
    assert _named(widgets) == [("Lab", None), ("Lab::rate", "Lab"), ("Popup", None)]


def test_five_thousand_widgets_are_walked_in_under_a_second():
    chain = [_widget(f"Lab::a{number}", 0, 0, 100, 100) for number in range(2_500)]
    beside = [_widget(f"Lab::b{number}", 1_000 + number * 200, 0, 100, 100) for number in range(2_500)]
    begun = time.process_time()
    nodes = nested([*chain, *beside])
    assert time.process_time() - begun < 1
    assert [node.parent for node in nodes[:3]] == [None, 0, 1]
    assert [node.parent for node in nodes[2_500:2_503]] == [None, None, None]


def test_the_size_of_a_widget_as_it_is_written():
    assert size_of(_widget("Lab::rate", 0, 0, 456, 28)) == "456 \u00d7 28"
    assert size_of(_widget("Lab::rate", 0, 0, 456.4, 27.6)) == "456 \u00d7 28"
