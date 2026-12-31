from candide.agents.events import Plan, ToolCall, TurnEnded
from candide.agents.progress import Progress
from candide.agents.timeline import timeline_rows


def _progress(*timed):
    progress = Progress()
    for event, now in timed:
        progress.apply(event, now)
    return progress


def _plan(*statuses):
    return Plan(tuple((f"step {at + 1}", status) for at, status in enumerate(statuses)))


def _said(rows):
    return [(row.text, row.dot, row.hollow, row.labels) for row in rows]


def test_the_newest_is_on_top_as_in_a_log_the_steps_to_come_hollow_above_the_one_that_runs():
    progress = _progress((_plan("in_progress", "pending", "pending"), 100.0), (_plan("completed", "in_progress", "pending"), 160.0))
    rows = timeline_rows(progress, set())
    assert _said(rows) == [
        ("step 3", True, True, ()),
        ("step 2", True, False, ("now",)),
        ("step 1", True, False, ()),
    ]
    assert [(row.began, row.took) for row in rows] == [(None, None), (160.0, None), (100.0, 60.0)]


def test_an_opened_step_shows_its_tool_calls_under_it_the_newest_first():
    progress = _progress(
        (_plan("in_progress"), 100.0),
        (ToolCall("a", "Read", "read", "completed", (), ()), 101.0),
        (ToolCall("b", "Run tests", "execute", "in_progress", (), ()), 105.0),
    )
    closed = timeline_rows(progress, set())
    assert [row.text for row in closed] == ["step 1"] and closed[0].acts == 2
    opened = timeline_rows(progress, {closed[0].key})
    assert _said(opened)[1:] == [("Run tests", False, False, ("running",)), ("Read", False, False, ())]
    assert [row.lane for row in opened] == [0, 0, 0]


def test_for_a_table_that_folds_every_step_has_its_tool_calls_under_it_one_deeper():
    progress = _progress(
        (ToolCall("loose", "Look around", "read", "completed", (), ()), 90.0),
        (_plan("completed", "in_progress"), 100.0),
        (ToolCall("a", "Read", "read", "completed", (), ()), 101.0),
    )
    rows = timeline_rows(progress, set(), folding=True)
    assert [(row.text, row.depth) for row in rows] == [("step 2", 0), ("Read", 1), ("step 1", 0), ("Look around", 0)]
    assert rows[1].spans == ("through",)  # the line runs on under a folded row
    last = timeline_rows(_progress((_plan("in_progress"), 100.0), (ToolCall("a", "Read", "read", "completed", (), ()), 101.0)), set(), folding=True)
    assert last[0].spans == ()  # folded, its tool calls end no line under it
    assert timeline_rows(_progress((_plan("in_progress"), 100.0), (ToolCall("a", "Read", "read", "completed", (), ()), 101.0)), {"step:0"}, folding=True)[0].spans == ("below",)


def test_a_stopped_step_says_so_and_calls_without_a_step_are_at_the_bottom():
    progress = _progress(
        (ToolCall("a", "Look around", "read", "completed", (), ()), 90.0),
        (_plan("in_progress"), 100.0),
        (TurnEnded("error"), 130.0),
    )
    rows = timeline_rows(progress, set())
    assert _said(rows) == [("step 1", True, False, ("stopped",)), ("Look around", False, False, ())]


def test_the_lines_of_the_lane_join_the_rows_from_the_top_one_to_the_bottom_one():
    rows = timeline_rows(_progress((_plan("completed", "in_progress", "pending"), 100.0)), set())
    assert [row.spans for row in rows] == [("below",), ("through",), ("above",)]
    assert [row.spans for row in timeline_rows(_progress((_plan("pending"), 100.0)), set())] == [()]


def _said_lanes(rows):
    return [(row.text, row.lane, row.spans, row.joins) for row in rows]


def test_a_sub_agent_is_a_branch_from_where_it_was_started_to_where_it_returned():
    from candide.agents.events import Led
    from candide.agents.timeline import Branch

    leader = _progress((_plan("completed", "in_progress"), 100.0), (_plan("completed", "completed", "in_progress"), 300.0))
    sub = _progress((Led(1, "Fake"), 150.0), (Plan((("write a test", "completed"),)), 160.0), (TurnEnded("end_turn"), 200.0))
    rows = timeline_rows(leader, set(), [Branch("Sub-agent 2", sub)])
    assert _said_lanes(rows) == [
        ("step 3", 0, ("below",), ()),
        ("Sub-agent 2 returned", 1, ("below",), ((0, 0, "through"), (0, 1, "above"))),
        ("write a test", 1, ("through",), ((0, 0, "through"),)),
        ("Sub-agent 2 started", 1, ("above",), ((0, 0, "through"), (1, 0, "below"))),
        ("step 2", 0, ("through",), ()),
        ("step 1", 0, ("above",), ()),
    ]


def test_a_sub_agent_still_at_work_has_no_return_and_the_commits_are_nodes_on_the_agents_line():
    from candide.agents.events import Led
    from candide.agents.timeline import Branch, Commit

    leader = _progress((_plan("in_progress"), 100.0))
    sub = _progress((Led(1, "Fake"), 150.0), (Plan((("write a test", "in_progress"),)), 160.0))
    rows = timeline_rows(leader, set(), [Branch("Sub-agent 2", sub)], [Commit("abcdef1234", "Pin fmt", 170.0)])
    assert [(row.text, row.lane, row.labels) for row in rows] == [
        ("Pin fmt", 0, ("abcdef1",)),
        ("write a test", 1, ("now",)),
        ("Sub-agent 2 started", 1, ()),
        ("step 1", 0, ("now",)),
    ]


def test_the_known_times_are_the_last_test_run_and_the_last_build():
    from candide.ui.timeline_tab import known_times

    runs = [{"source": "meson.test", "seconds": 40.0}, {"source": "meson.build", "seconds": 90.0}, {"source": "pytest", "seconds": 7.0},
            {"source": "meson.test", "seconds": 300.0}]
    assert known_times(runs) == {"test": 40.0, "build": 90.0}
