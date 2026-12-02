from candide.core.panels import hidden, placed, shown


def _group(*panels, active=0):
    return {"panels": list(panels), "active": active, "vertical": False, "sizes": [], "parts": []}


def _split(*parts, vertical=False):
    return {"panels": [], "active": 0, "vertical": vertical, "sizes": [], "parts": list(parts)}


def test_the_group_holding_the_panel_shows_it():
    layout = _split(_split(_group("files"), _group("a.py")), _group("problems", "console", "build"), vertical=True)
    after = shown(layout, "build")
    assert after["parts"][1]["active"] == 2
    assert layout["parts"][1]["active"] == 0  # the value given is left alone
    assert after["parts"][0] == layout["parts"][0]


def test_a_panel_not_in_the_layout_changes_nothing():
    layout = _group("files")
    assert shown(layout, "build") == layout


def _sized(*parts, sizes, vertical=False):
    return {**_split(*parts, vertical=vertical), "sizes": list(sizes)}


def test_a_panel_sharing_its_group_is_hidden_and_placed_back_beside_its_mates():
    layout = _split(_group("files"), _group("a.md"), _group("changes", "preview", active=1))
    after, mates = hidden(layout, "preview")
    assert after == _split(_group("files"), _group("a.md"), _group("changes"))
    assert mates == ["changes"]
    assert placed(after, "preview", mates, beside="a.md") == _split(
        _group("files"), _group("a.md"), _group("changes", "preview", active=1)
    )


def test_a_panel_alone_in_its_column_takes_the_column_with_it_and_comes_back_right_of_the_documents():
    top = _sized(_group("files"), _group("a.md"), _group("preview"), sizes=[240, 960, 360])
    layout = _sized(top, _group("problems"), sizes=[720, 140], vertical=True)
    after, mates = hidden(layout, "preview")
    assert after["parts"][0] == _sized(_group("files"), _group("a.md"), sizes=[240, 960])
    assert mates == []
    assert placed(after, "preview", mates, beside="a.md")["parts"][0] == _sized(
        _group("files"), _group("a.md"), _group("preview"), sizes=[240, 960, 360]
    )


def test_a_split_left_with_one_part_becomes_that_part():
    layout = _sized(_group("a.md"), _group("preview"), sizes=[960, 360])
    after, _mates = hidden(layout, "preview")
    assert after == _group("a.md")
    assert placed(after, "preview", [], beside="a.md") == _sized(
        _group("a.md"), _group("preview"), sizes=[960, 360]
    )


def test_mates_gone_since_it_was_hidden_place_it_right_of_the_documents():
    layout = _sized(_group("files"), _group("a.md"), sizes=[240, 960])
    assert placed(layout, "preview", ["meson"], beside="a.md") == _sized(
        _group("files"), _group("a.md"), _group("preview"), sizes=[240, 960, 360]
    )
