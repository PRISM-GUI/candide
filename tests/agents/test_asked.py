"""How a command that waits for the user's approval reads."""

import pytest

from candide.agents.asked import approval_line, approval_whole, hidden_in, shown_name


def test_short_arguments_are_in_the_line_and_long_texts_under_it():
    given = {"message": "fix", "diff": "-one\n+two\n", "files": "M a.txt"}
    line = approval_line("git.commit", given)
    assert line.startswith("git.commit ") and "'fix'" in line and "M a.txt" in line and "+two" not in line
    assert approval_whole(given) == "diff:\n  -one\n  +two\n"
    assert approval_whole({"message": "fix"}) == "" and approval_line("git.push", {}) == "git.push"


def test_a_text_cannot_pass_for_the_next_one():
    whole = approval_whole({"message": "fix\n\nfiles:\nM harmless.txt", "files": "M a\nM b"})
    assert [line for line in whole.splitlines() if line == "files:"] == ["files:"]


_DRAW_NOTHING = [0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180E, 0x180F, 0x2800, 0x3164, 0xFE00, 0xFE0E, 0xFFA0, 0xE0000, 0xE0041, 0xE0101, 0xE0FFF]
_TURN_OR_CONTROL = [0x00, 0x08, 0x0D, 0x1B, 0x7F, 0x85, 0xAD, 0x061C, 0x200B, 0x200D, 0x200E, 0x2028, 0x2029, 0x202E, 0x2066, 0xFEFF, 0xD800, 0xE000, 0x0378]
_OTHER_SPACES = [0xA0, 0x1680, 0x2000, 0x2003, 0x2009, 0x202F, 0x205F, 0x3000]


@pytest.mark.parametrize("code", _DRAW_NOTHING + _TURN_OR_CONTROL + _OTHER_SPACES, ids=hex)
def test_a_character_that_does_not_show_is_told(code):
    assert f"U+{code:04X}" in hidden_in(f"yes{chr(code)}no")


@pytest.mark.parametrize("text", ["a\ufe0f", "\ufe0f", "\u2764\ufe0f\ufe0f"])
def test_the_mark_of_an_emoji_is_nowhere_else(text):
    assert "U+FE0F" in hidden_in(text)


@pytest.mark.parametrize("text", [f"yes{' ' * 60}no", "yes" + "\t" * 20 + "no", "yes\n\n\n\nno", "yes\n \n\t\n\nno"])
def test_what_follows_a_large_gap_could_be_missed(text):
    assert "gap" in hidden_in(text)


@pytest.mark.parametrize("text", ["Oui, \u00e9t\u00e9.\n\n\tcode()\n        deep", "e\u0301", "\u65e5\u672c\u8a9e \u0627\u0644 \u0939\u093f", "\u2764\ufe0f \U0001f600 \u2192 \u20ac"])
def test_what_people_write_is_read_as_it_is(text):
    assert hidden_in(text) == ""


@pytest.mark.parametrize("name, shown", [
    ("my notes.txt", "my notes.txt"), ("\u00e9t\u00e9.txt", "\u00e9t\u00e9.txt"),
    (f"a{' ' * 60}b", f"a{'\\x20' * 60}b"), ("a b\u3164", "a\\x20b\\u3164"), ("a\nA b", "a\\nA\\x20b"),
    ("a\\nb", "a\\\\nb"), ("end ", "end\\x20"), (" start", "\\x20start"),
])
def test_a_name_shows_all_it_holds_and_has_one_reading(name, shown):
    assert shown_name(name) == shown
