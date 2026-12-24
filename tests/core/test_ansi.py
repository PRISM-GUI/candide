import pytest

from candide.core.ansi import look_left_open, strip_ansi


def test_strip_ansi_removes_sgr_osc8_and_cursor_codes():
    link = "\x1b]8;;file:///a.c\x1b\\a.c\x1b]8;;\x1b\\"
    assert strip_ansi("\x1b[1;31merror\x1b[0m: bad") == "error: bad"
    assert strip_ansi(f"see {link}:3") == "see a.c:3"
    assert strip_ansi("\x1b[2K\x1b[1Gdone\x1b[?25h") == "done"
    assert strip_ansi("\x1b]0;title\x07text") == "text"


def test_strip_ansi_keeps_the_text_after_the_last_carriage_return():
    assert strip_ansi("10%\r50%\r100%") == "100%"
    assert strip_ansi("plain") == "plain"


def test_a_trailing_carriage_return_is_pending_only():
    assert strip_ansi("abc\r") == "abc"
    assert strip_ansi("10%\r50%\r") == "50%"


def test_an_unterminated_osc_is_dropped():
    assert strip_ansi("a\x1b]8;;file:///x") == "a"


def test_an_osc_cut_by_an_escape_is_dropped():
    assert strip_ansi("a\x1b]0;title\x1b[31mb") == "ab"


def test_a_two_byte_escape_is_dropped():
    assert strip_ansi("\x1b(Bhello\x1b(B") == "hello"


def test_a_lone_escape_is_dropped():
    assert strip_ansi("end\x1b") == "end"


def test_a_csi_cut_by_a_new_escape_is_dropped():
    assert strip_ansi("\x1b[31\x1b[1mX") == "X"


def test_an_esc_inside_an_escape_starts_a_new_one():
    assert strip_ansi("\x1b\x1b[1mX") == "X"
    assert strip_ansi("\x1b]8;;u\x1b\x1b[1mX") == "X"


def test_an_esc_before_a_multibyte_character_drops_the_whole_character():
    assert strip_ansi("\x1b\u00e9x") == "x"
    assert strip_ansi("a\x1b(\ufffdb") == "ab"


@pytest.mark.parametrize("text, look", [
    ("plain", ""),
    ("\x1b[31mred", "\x1b[31m"),
    ("\x1b[31mred\x1b[0m", ""),
    ("\x1b[31mred\x1b[m", ""),
    ("\x1b[1;31mred\x1b[39m", "\x1b[1m"),
    ("\x1b[1m\x1b[2m\x1b[22m", ""),
    ("\x1b[31ma\x1b[92mb", "\x1b[92m"),
    ("\x1b[1;38;5;208ma\x1b[48;2;0;0;22mb", "\x1b[1;38;5;208;48;2;0;0;22m"),
    ("\x1b[31m\x1b[0;4m\x1b[2K", "\x1b[4m"),
    ("\x1b[4:3mx", "\x1b[4:3m"),
])
def test_the_look_a_text_leaves_open(text, look):
    assert look_left_open(text) == look


def test_the_look_left_open_stays_short():
    assert look_left_open("\x1b[31m\x1b[1mx\x1b[39m" * 1000) == "\x1b[1m"
