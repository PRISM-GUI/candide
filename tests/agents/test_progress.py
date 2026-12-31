from candide.agents.events import MessageChunk, Plan, Prompted, ToolCall, TurnEnded, UserMessage
from candide.agents.progress import Progress


def _plan(*statuses):
    return Plan(tuple((f"step {at + 1}", status) for at, status in enumerate(statuses)))


def _tool(id, status, title="Run tests"):
    return ToolCall(id, title, "execute", status, (), ())


def _told(*timed):
    progress = Progress()
    for event, now in timed:
        progress.apply(event, now)
    return progress


def test_the_plan_gives_the_steps_and_when_each_began_and_ended():
    progress = _told(
        (Prompted("go"), 100.0),
        (_plan("in_progress", "pending", "pending"), 101.0),
        (_plan("completed", "in_progress", "pending"), 130.0),
    )
    assert [(step.text, step.status) for step in progress.steps] == [
        ("step 1", "completed"), ("step 2", "in_progress"), ("step 3", "pending"),
    ]
    assert [(step.began, step.ended) for step in progress.steps] == [(101.0, 130.0), (130.0, None), (None, None)]
    assert (progress.done, progress.current.text, progress.began) == (1, "step 2", 100.0)


def test_tool_calls_go_under_the_step_that_runs_with_their_times():
    progress = _told(
        (_tool("t0", "in_progress", "Read the plan"), 99.0),
        (_plan("in_progress", "pending"), 100.0),
        (_tool("t1", "in_progress"), 102.0),
        (_tool("t1", "completed", ""), 110.0),  # an update need not say its title again
        (_tool("t2", "failed", "Build"), 111.0),
    )
    [before] = progress.loose
    assert (before.title, before.began) == ("Read the plan", 99.0)
    acts = progress.steps[0].acts
    assert [(act.title, act.status, act.began, act.ended) for act in acts] == [
        ("Run tests", "completed", 102.0, 110.0), ("Build", "failed", 111.0, 111.0),
    ]


def test_a_step_that_runs_when_the_turn_fails_is_stopped_there():
    progress = _told((_plan("completed", "in_progress"), 100.0), (TurnEnded("error"), 120.0))
    assert [(step.status, step.ended) for step in progress.steps] == [("completed", 100.0), ("stopped", 120.0)]
    assert progress.current is None


def test_a_step_keeps_its_times_when_the_plan_is_told_again_and_one_is_added():
    progress = _told((_plan("in_progress"), 100.0), (Plan((("step 1", "in_progress"), ("a new one", "pending"))), 105.0))
    assert [(step.text, step.began) for step in progress.steps] == [("step 1", 100.0), ("a new one", None)]
    assert progress.total == 2


def test_a_conversation_read_again_has_its_steps_but_no_times():
    progress = _told((UserMessage("go"), None), (_plan("completed", "in_progress"), None), (MessageChunk("hm"), None))
    assert [(step.status, step.began, step.ended) for step in progress.steps] == [("completed", None, None), ("in_progress", None, None)]
    assert progress.began is None


def test_the_progress_line_says_the_steps_done_the_one_that_runs_and_its_minutes():
    from candide.agents.progress import progress_line

    progress = _told((_plan("completed", "completed", "in_progress", "pending"), 100.0))
    assert progress_line(progress, [], 100.0 + 4 * 60 + 10) == "2/4 · step 3 · 4 min"
    assert progress_line(progress, [], 130.0) == "2/4 · step 3 · <1 min"
    assert progress_line(progress, [], None) == "2/4 · step 3"  # no time: a title that would change each minute
    assert progress_line(Progress(), [], 100.0) == ""  # an agent without a plan


def test_sub_agents_roll_up_into_their_leaders_line():
    from candide.agents.progress import progress_line

    leader = _told((_plan("completed", "pending"), 100.0))
    subs = [_told((_plan("completed", "in_progress"), 100.0)), _told((_plan("completed", "completed", "pending"), 100.0)), Progress()]
    assert progress_line(leader, subs, None) == "1/2 · sub-agents 3/5"
    assert progress_line(Progress(), subs, None) == "sub-agents 3/5"


def test_when_it_was_started_by_another_agent_and_when_its_last_turn_ended():
    from candide.agents.events import Led

    progress = _told((Led(1, "Fake"), 50.0), (Prompted("go"), 51.0), (TurnEnded("end_turn"), 90.0))
    assert (progress.led, progress.rested) == (50.0, 90.0)
    progress.apply(Prompted("more"), 100.0)
    assert progress.rested is None


def _timed_plan(took, left):
    """Steps done that took `took` seconds each, in turn, then one that runs from the last's end, then `left` to come."""
    names = [f"step {at}" for at in range(len(took) + 1 + left)]
    statuses = lambda done: tuple((name, "completed" if at < done else "in_progress" if at == done else "pending") for at, name in enumerate(names))
    timed, now = [], 0.0
    for done in range(len(took) + 1):
        timed.append((Plan(statuses(done)), now))
        now += took[done] if done < len(took) else 0
    return _told(*timed), now


def test_the_time_left_is_a_range_from_the_steps_done_and_none_with_too_few():
    from candide.agents.progress import estimate

    progress, now = _timed_plan([60.0, 120.0, 180.0, 240.0], left=2)
    low, high = estimate(progress, now, {})
    assert 3 * 60 <= low < high <= 3 * 240  # the one that runs and two to come
    assert estimate(_timed_plan([60.0], left=3)[0], 60.0, {}) is None  # one step done tells too little
    assert estimate(_timed_plan([60.0, 60.0], left=0)[0], 500.0, {}) == (0.0, 0.0)  # the last one, overdue


def test_a_step_to_come_that_runs_the_tests_takes_at_least_as_long_as_they_did():
    from candide.agents.progress import estimate

    progress, now = _timed_plan([60.0, 60.0], left=0)
    progress.steps.append(type(progress.steps[0])("Run the tests"))
    low, _high = estimate(progress, now, {"test": 600.0})
    assert low >= 600.0


def test_the_estimate_is_said_in_minutes_as_one():
    from candide.agents.progress import said_estimate

    assert said_estimate((300.0, 900.0)) == "about 5–15 min left (an estimate)"
    assert said_estimate((20.0, 50.0)) == "about a minute left (an estimate)"
    assert said_estimate((290.0, 310.0)) == "about 5 min left (an estimate)"


def test_an_agent_without_a_plan_has_the_steps_it_reports_and_a_plan_wins():
    from candide.agents.events import Reported
    from candide.agents.progress import progress_line

    progress = _told((Reported(1, 3, "reading", "working"), 100.0), (Reported(2, 3, "running the tests", "blocked"), 160.0))
    assert [(step.text, step.status) for step in progress.steps] == [("Step 1", "completed"), ("Step 2", "in_progress"), ("Step 3", "pending")]
    assert progress.steps[0].took == 60.0 and progress.current.doing == "running the tests" and progress.current.state == "blocked"
    assert progress_line(progress, [], None) == "1/3 · running the tests"
    progress.apply(_plan("in_progress"), 170.0)
    progress.apply(Reported(3, 3, "done", "working"), 180.0)
    assert [step.text for step in progress.steps] == ["step 1"]
