"""What the agent says about itself: its options, usage, limits, commands and plan."""

import pytest
from acp.schema import SessionConfigOptionBoolean, SessionConfigOptionSelect, SessionConfigSelectGroup, SessionConfigSelectOption
from agents.test_session import Rig

from candide.agents.events import Commands, Notice, OptionsChanged, OptionValue, Plan, Quota, TurnEnded, Usage
from candide.agents.updates import options_of, quota_of

pytestmark = pytest.mark.timeout(30)


@pytest.fixture
def rig(tmp_path):
    rig = Rig(tmp_path, preamble="PREAMBLE")
    rig.session.start()
    yield rig
    rig.session.stop()


def _values(event):
    return {option.id: option.value for option in event.options}


def test_the_options_are_told_at_the_start(rig):
    options = rig.wait_for(OptionsChanged).options
    assert [option.category for option in options] == ["model", "thought_level", "mode", "speed", ""]
    assert options[0].values[0] == OptionValue("opus", "Opus")


def test_setting_an_option_tells_them_all_again(rig):
    rig.wait_for(OptionsChanged)
    rig.session.set_option("model", "haiku")
    values = _values(rig.wait_for(OptionsChanged, 2))
    assert values["model"] == "haiku"
    assert "effort" not in values  # this model has none


def test_a_refused_option_keeps_the_old_value_and_says_why(rig):
    rig.wait_for(OptionsChanged)
    rig.session.set_option("model", "broken")
    assert _values(rig.wait_for(OptionsChanged, 2))["model"] == "opus"
    assert "no such model" in rig.wait_for(Notice).text


def test_usage_limits_and_plan(rig):
    rig.session.prompt("status")
    rig.wait_for(TurnEnded)
    assert rig.wait_for(Usage) == Usage(49_997, 1_000_000, 0.304, "USD")
    [limit] = rig.wait_for(Quota).limits
    assert (limit.label, limit.used_percent, limit.resets_at) == ("5-hour limit", 42.5, 1893492000.0)
    assert rig.wait_for(Plan).entries[1] == ("fix *it*", "in_progress")


def test_a_command_goes_first_and_alone(rig, tmp_path):
    rig.wait_for(Commands)
    rig.session.prompt("/compact now", [(tmp_path / "a.txt", "")])
    rig.wait_for(TurnEnded)
    assert "echo: /compact now\n" in rig.text()
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded, 2)
    assert "echo: PREAMBLE" in rig.text()  # the introduction waits for the first real prompt


def test_a_path_is_not_a_command(rig):
    rig.wait_for(Commands)
    rig.session.prompt("/usr/lib is what?")
    rig.wait_for(TurnEnded)
    assert "echo: PREAMBLE" in rig.text()


def test_grouped_and_boolean_options():
    grouped = SessionConfigOptionSelect(
        id="model", name="Model", current_value="b",
        options=[SessionConfigSelectGroup(group="g", name="G", options=[SessionConfigSelectOption(value="b", name="B")])],
    )
    switch = SessionConfigOptionBoolean(id="fast", name="Fast", current_value=True)
    model, fast = options_of([grouped, switch])
    assert model.values == (OptionValue("b", "B"),)
    assert (fast.value, [value.value for value in fast.values]) == (True, [True, False])
    assert options_of(None) == ()


@pytest.mark.parametrize("params", [None, [], {}, {"pools": 3}, {"pools": [1, {"meters": "x"}, {"meters": [{"usedPercent": "9"}]}]}])
def test_odd_quota_messages_are_read_as_nothing(params):
    assert quota_of({"method": "quota/status_update", "params": params}) == Quota(())
    assert quota_of({"method": "session/update", "params": params}) is None


def test_a_models_own_limit_has_the_models_name():
    def pool(name, *meters):
        return {"label": name, "meters": [{"label": label, "usedPercent": 1} for label in meters]}

    params = {"pools": [pool("Plan usage", "5-hour limit", "Weekly limit"), pool("Opus weekly", "Weekly limit")]}
    quota = quota_of({"method": "quota/status_update", "params": params})
    assert [limit.label for limit in quota.limits] == ["5-hour limit", "Weekly limit", "Opus weekly"]
