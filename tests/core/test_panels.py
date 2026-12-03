from candide.core.panels import shown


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

