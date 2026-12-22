from candide.ui.agent_completion import issue_matches

TITLES = {7: "It breaks", 12: "A  new\npanel", 123: "It breaks again", 2: "Slow"}


def test_issues_by_number_and_by_title():
    assert [match.text for match in issue_matches(TITLES, "12")] == ["#12", "#123"]
    assert [match.text for match in issue_matches(TITLES, "BREAKS")] == ["#123", "#7"]
    assert issue_matches(TITLES, "12")[0].label == "#12  A new panel"
    assert issue_matches(TITLES, "9") == [] and issue_matches({}, "1") == []
    assert len(issue_matches({n: "same" for n in range(20)}, "same")) == 3
