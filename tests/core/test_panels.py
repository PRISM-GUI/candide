from candide.core.panels import Panels, is_shown, shown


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



def test_the_shown_tab_of_a_group():
    layout = _split(_group("files"), _group("problems", "terminal", active=1), vertical=True)
    assert is_shown(layout, "terminal") and is_shown(layout, "files")
    assert not is_shown(layout, "problems") and not is_shown(layout, "build")


def _panels(**areas):
    panels = Panels()
    for name, area in areas.items():
        panels.add(name, name.title(), lambda _vb: None, area=area)
    return panels


def test_a_panel_a_saved_layout_does_not_know_joins_those_of_its_area():
    panels = _panels(files="left", problems="bottom", build="bottom", terminal="bottom", tests="right")
    saved = _split(_split(_group("files"), _group("a.py")), _group("build", "problems", active=1), vertical=True)
    after = panels.with_new(saved, ())
    assert after["parts"][1] == _group("build", "problems", "terminal", active=1)
    assert after["parts"][0] == saved["parts"][0]  # none of the right area: the dock places it


def test_a_panel_the_user_closed_is_not_put_back():
    panels = _panels(problems="bottom", terminal="bottom")
    saved = _group("problems")
    assert panels.with_new(saved, ["terminal"]) == saved
