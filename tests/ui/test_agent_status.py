import time

from candide.agents.events import Command, Limit, Option, OptionValue, Quota, Usage
from candide.ui.agent_completion import Match, command_matches, completed, file_matches, last_word, mentioned
from candide.ui.agent_status import current_name, menus_of, options_text, usage_text, value_names

NOW = time.mktime((2026, 12, 22, 14, 0, 0, 0, 0, -1))


def _option(id, category, value, *names):
    return Option(id, id.title(), category, value, tuple(OptionValue(name.lower(), name) for name in names))


def test_values_with_the_same_name_stay_apart():
    option = Option("m", "M", "model", "b", (OptionValue("a", "X"), OptionValue("b", "X"), OptionValue("c", "Y")))
    assert value_names(option) == {"X (a)": "a", "X (b)": "b", "Y": "c"}
    assert current_name(option) == "X (b)"


def test_each_option_is_in_one_menu():
    options = (
        _option("model", "model", "opus", "Opus"),
        _option("fast", "speed", "off", "On", "Off"),
        _option("helper", "", "none", "None", "Tester"),
        _option("empty", "", ""),
    )
    menus = menus_of(options)
    assert menus["model"] == ([{"text": "Opus", "checked": True}], {"Opus": ("model", "opus")})
    assert menus["mode"] == ([], {})
    assert options_text(options) == "Opus"
    items, sets = menus["others"]
    assert items == [
        {"text": "Fast", "checked": False},
        {
            "text": "Helper",
            "items": [{"text": "Helper: None", "checked": True}, {"text": "Helper: Tester", "checked": False}],
        },
    ]
    assert sets["Fast"] == ("fast", "on")
    assert sets["Helper: Tester"] == ("helper", "tester")


def test_a_long_list_is_searched_instead():
    option = _option("model", "model", "m3", *(f"M{i}" for i in range(40)))
    items, sets = menus_of((option,))["model"]
    assert items == [{"text": "M3", "checked": True}, {"text": "Choose from 40…"}]
    assert sets == {"Choose from 40…": option}
    items, _ = menus_of((_option("helper", "", "m3", *(f"M{i}" for i in range(40))),))["others"]
    assert items == [{"text": "Helper", "items": [{"text": "Helper: M3", "checked": True}, {"text": "Helper: choose from 40…"}]}]


def test_usage_text():
    usage = Usage(49_997, 1_000_000, 0.304, "USD")
    quota = Quota((Limit("5-hour", 42.4, NOW + 7200), Limit("Weekly", 9, NOW + 3 * 86400), Limit("Old", 1, NOW - 5)))
    assert usage_text(usage, None, NOW) == "50k of 1M tokens (5%) · $0.30"
    assert usage_text(None, quota, NOW) == "5-hour 42%, resets 16:00 · Weekly 9%, resets Fri 14:00 · Old 1%"
    assert usage_text(None, None, NOW) == ""
    assert usage_text(Usage(900, 0, None, ""), None, NOW) == ""


def test_completing_replaces_the_last_word():
    assert last_word("look at @src/a") == "@src/a"
    assert last_word("look ") == ""
    assert completed("look at @a", 10, Match("a.py", "@a.py")) == ("look at @a.py ", 14)


def test_command_and_file_matches():
    commands = (Command("review", "Reviews\nthe changes"), Command("compact", "x" * 200))
    assert command_matches(commands, "/rev") == [Match("/review  Reviews the changes", "/review")]
    assert len(command_matches(commands, "/comp")[0].label) < 90
    assert [match.text for match in file_matches(["a.py", "src/main.py"], "@main", [])] == ["@src/main.py"]


def test_mentioned_files_are_whole_names():
    files = ["a.py", "a.pyi", "src/a.py", "my file.txt"]
    assert mentioned("see @a.py.", files) == ["a.py"]
    assert mentioned("see @a.pyi, @my file.txt", files) == ["a.pyi", "my file.txt"]
    assert mentioned("mail me@b.py", files) == []
