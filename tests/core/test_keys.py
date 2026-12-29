import sys
import typing

import prism
import pytest

from candide.core.keys import BadKey, check, layered, normalized, preset, usable
from candide.core.settings import Keymap
from candide.ui import menus

PRESETS = [name for name in typing.get_args(Keymap) if name != "candide"]


@pytest.mark.parametrize(
    ("typed", "key"),
    [("ctrl+shift+s", "Ctrl+Shift+S"), ("Shift + Ctrl + s", "Ctrl+Shift+S"), ("cmd+o", "Ctrl+O"), ("Cmd+Option+K", "Ctrl+Alt+K"),
     ("f5", "F5"), ("shift+pagedown", None), ("alt+pagedown", "Alt+PgDown"), ("Ctrl+.", "Ctrl+."), ("  ", ""),
     ("ctrl+k  ctrl + s", "Ctrl+K Ctrl+S"), ("Ctrl+K w", "Ctrl+K W"), ("F5 Enter", "F5 Enter")],
)
def test_a_key_is_read_as_people_type_it(typed, key):
    if key is None:
        with pytest.raises(BadKey):
            normalized(typed)
    else:
        assert normalized(typed) == key


@pytest.mark.parametrize("typed", ["s", "Shift+S", "Enter", "Ctrl+", "Ctrl+Banana", "Hyper+S", "F13", "Ctrl++", "+", "Ctrl+é",
                                   "K Ctrl+S", "Ctrl+K Ctrl+S Ctrl+T", "Ctrl+K Banana"])
def test_a_key_nobody_can_press_or_that_types_is_refused(typed):
    with pytest.raises(BadKey):
        normalized(typed)


@pytest.mark.parametrize("typed", ["Ctrl+C", "ctrl+z", "Ctrl+Shift+Left", "Alt+F", "Ctrl+C Ctrl+S"])
def test_the_editors_keys_and_the_menus_letters_are_refused(typed):
    with pytest.raises(BadKey):
        check(typed)


def test_a_later_layer_takes_a_key_from_an_earlier_one():
    keys = layered({"a": "F1", "b": "F2", "c": "F3"}, {"b": "F1"}, {"c": "", "d": "F2"})
    assert keys == {"b": "F1", "d": "F2"}


def test_two_actions_can_swap_their_keys():
    assert layered({"a": "F1", "b": "F2"}, {"a": "F2", "b": "F1"}) == {"a": "F2", "b": "F1"}


def test_a_first_key_of_two_is_no_longer_a_key_alone():
    below = {"one": "Ctrl+K", "two": "Ctrl+J Ctrl+S", "three": "Ctrl+L W"}
    assert layered(below, {"x": "Ctrl+K Ctrl+S", "y": "Ctrl+J", "z": "Ctrl+L V"}) == {
        "three": "Ctrl+L W", "x": "Ctrl+K Ctrl+S", "y": "Ctrl+J", "z": "Ctrl+L V"}
    keys, problems = usable({"a": "Ctrl+K", "b": "Ctrl+K Ctrl+S", "c": "Ctrl+J C", "d": "Ctrl+J"})
    assert keys == {"a": "Ctrl+K", "c": "Ctrl+J C"}
    assert [problem.split(":")[0] for problem in problems] == ["b", "d"]


def test_a_wrong_key_is_left_out_with_a_reason():
    keys, problems = usable({"a": "ctrl+k", "b": "Ctrl+Banana", "c": "Ctrl+K", "d": ""})
    assert keys == {"a": "Ctrl+K", "d": ""}
    assert [problem.split(":")[0] for problem in problems] == ["b", "c"]


@pytest.mark.parametrize("name", PRESETS)
def test_a_preset_names_real_actions_and_gives_each_a_key_that_works(name):
    keys = preset(name)
    assert keys.keys() <= {item.id for item in menus.items()}
    assert usable(keys) == (keys, [])
    if sys.platform != "darwin":  # where some keys of Candide are others
        assert keys.items().isdisjoint(menus.default_keys().items())
    merged = layered(menus.default_keys(), keys)
    assert len(set(merged.values())) == len(merged)


def test_prism_takes_every_key_candide_does():
    named = ["Delete", "Backspace", "Enter", "Esc", "Tab", "Space", "Home", "End", "PgUp", "PgDown", "Left", "Right", "Up", "Down"]
    typed = [chr(code) for code in range(33, 127) if chr(code) != "+"]
    keys = [normalized(f"Ctrl+Alt+Shift+{key}") for key in [*named, *typed, *(f"F{n}" for n in range(1, 13))]]
    keys += [normalized(f"Ctrl+K {key}") for key in [*named, *typed]]

    class Window(prism.Model):
        menu = prism.menu("Keys", [{"text": key, "shortcut": key} for key in keys])

    Window()
