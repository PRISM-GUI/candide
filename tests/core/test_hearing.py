"""The wait for an answer."""

import time

import pytest

from candide.core.hearing import Hearing, matches


@pytest.mark.parametrize("pattern, text, found", [
    ("ready", "not yet\\nI am ready.", True), ("value: *;", "value: 12;", True), ("a*b", "a\\nb", False), ("a*a", "a", False), (".*", "plain", False), ("*", "", True),
])
def test_a_pattern_is_plain_text_with_stars(pattern, text, found):
    assert matches(pattern, text.replace("\\n", "\n")) is found


def test_a_hard_pattern_is_quick():
    began = time.monotonic()
    assert not matches("a*" * 200 + "b", "a" * 20_000)
    assert time.monotonic() - began < 2


def test_what_came_before_the_question_is_no_answer():
    unfinished = ["ok> "]
    hearing = Hearing(lambda: unfinished[0])
    hearing.came(["ok"])
    hearing.from_now()
    assert not hearing.wait("ok", 0.1, lambda: False).found
    hearing.came(["ok> set", "ok"])
    unfinished[0] = ""
    assert hearing.wait("ok", 1, lambda: False) .text == "set\nok\n"


def test_the_first_prompt_is_heard_without_asking():
    hearing = Hearing(lambda: "Name: ")
    assert hearing.wait("Name:", 1, lambda: False).found
    assert hearing.wait("", 0.1, lambda: True).text == ""


@pytest.mark.parametrize("now, heard", [("Wrong", "Wrong\nName: "), ("Password: Wrong", "Wrong\nName: "), ("", "\nName: ")])
def test_a_line_written_again_from_its_start_is_heard(now, heard):
    """A progress bar, or a prompt that its answer takes the place of."""
    unfinished = ["Password: "]
    hearing = Hearing(lambda: unfinished[0])
    hearing.from_now()
    hearing.came([now])
    unfinished[0] = "Name: "
    assert hearing.wait("Name:", 1, lambda: False).text == heard


def test_an_unfinished_line_that_gets_shorter_is_heard():
    unfinished = ["downloading 100 %"]
    hearing = Hearing(lambda: unfinished[0])
    hearing.from_now()
    unfinished[0] = "done"
    assert hearing.wait("done", 0.2, lambda: False).found
