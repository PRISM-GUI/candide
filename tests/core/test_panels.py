from candide.core.panels import Panels, across, in_one_group, is_shown, shown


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


def _folded(name, side):
    return {"name": name, "side": side, "size": 300.0, "mates": ["x"], "beside": "y"}


def test_a_panel_a_saved_layout_does_not_know_joins_those_of_its_area():
    panels = _panels(files="left", problems="bottom", build="bottom", terminal="bottom")
    saved = _split(_split(_group("files"), _group("a.py")), _group("build", "problems", active=1), vertical=True)
    after, folded = panels.placed(saved, [], ())
    assert after["parts"][1] == _group("build", "problems", "terminal", active=1)
    assert after["parts"][0] == saved["parts"][0] and folded == []


def test_it_is_folded_away_with_them_when_they_are():
    panels = _panels(files="left", problems="bottom", terminal="bottom")
    saved = _group("a.py")
    away = [_folded("files", "left"), _folded("problems", "bottom")]
    after, folded = panels.placed(saved, away, ())
    assert after == saved
    assert folded == [*away, {"name": "terminal", "side": "bottom", "size": 300.0, "mates": [], "beside": ""}]


def test_with_none_of_its_area_around_it_gets_that_side_of_the_window():
    panels = _panels(files="left", terminal="bottom", tests="right")
    after, _ = panels.placed(_group("a.py"), [], ())
    right = after
    assert right["parts"][1]["panels"] == ["tests"] and not right["vertical"]
    bottom = right["parts"][0]
    assert bottom["parts"][1]["panels"] == ["terminal"] and bottom["vertical"]
    assert [part["panels"] for part in bottom["parts"][0]["parts"]] == [["files"], ["a.py"]]


def test_a_panel_the_user_closed_is_not_put_back():
    panels = _panels(problems="bottom", terminal="bottom")
    saved = _group("problems")
    assert panels.placed(saved, [], ["terminal"]) == (saved, [])


def test_the_files_group_stays_when_nothing_in_it_can_open_again():
    panels = _panels(files="left", problems="bottom")
    saved = _split(_split(_group("files"), _group("diagram:x", "gone.py", active=1)), _group("problems"), vertical=True)
    after = panels.with_documents(saved, ["a.py"], "start")
    assert after["parts"][0]["parts"] == [_group("files"), _group("start")]
    assert panels.with_documents(after, ["a.py"], "start") == after
    kept = _split(_group("files"), _group("a.py"))
    assert panels.with_documents(kept, ["a.py"], "start") == kept


def test_a_tab_moves_beside_an_open_file_and_leaves_the_rest_of_its_group():
    assert across(_group("console", "a.py"), "a.py", ["a.py"]) is None
    split = across(_group("console", "a.py", "b.py"), "a.py", ["a.py", "b.py"])
    assert is_shown(split, "a.py") and in_one_group(split, "console", "b.py")


def test_tool_panels_leave_the_open_files_group():
    panels = _panels(files="left", problems="bottom", terminal="bottom", tests="right")
    saved = _split(_group("a.py", "tests", "b.py", "terminal", active=2), _group("problems"), vertical=True)
    after = panels.out_of_documents(saved)
    assert after["parts"] == [_group("a.py", "b.py", active=1), _group("problems")]
    alone = _group("a.py", "terminal", active=1)
    assert panels.out_of_documents(alone) == _group("a.py")


def test_at_first_only_the_files_show_and_every_tool_panel_is_folded_on_its_side():
    panels = _panels(files="left", problems="bottom", build="bottom", agents="right")
    layout, folded = panels.default_layout("start")
    assert layout == _group("start")
    assert [(entry["name"], entry["side"], entry["mates"]) for entry in folded] == [
        ("files", "left", []),
        ("problems", "bottom", ["build"]),
        ("build", "bottom", ["problems"]),
        ("agents", "right", []),
    ]
    assert panels.placed(layout, folded, ()) == (layout, folded)


def test_a_panel_held_back_is_nowhere_until_it_is_let_in():
    panels = Panels()
    for name in ("git", "python"):
        panels.add(name, name.capitalize(), lambda vb: None)
    panels.hold_back("python")
    assert [name for name, *_ in panels.entries()] == ["git"] and len(panels.dock_panels()) == 2
    folded = [{"name": "git", "side": "right", "size": 1.0, "mates": [], "beside": ""}]
    assert panels.placed(_group("files"), folded, set()) == (_group("files"), folded)
    panels.let_in("python")
    assert [entry["name"] for entry in panels.placed(_group("files"), folded, set())[1]] == ["git", "python"]
