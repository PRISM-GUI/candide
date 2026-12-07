from candide.core.ansi import strip_ansi


def test_strip_ansi_removes_sgr_osc8_and_cursor_codes():
    link = "\x1b]8;;file:///a.c\x1b\\a.c\x1b]8;;\x1b\\"
    assert strip_ansi("\x1b[1;31merror\x1b[0m: bad") == "error: bad"
    assert strip_ansi(f"see {link}:3") == "see a.c:3"
    assert strip_ansi("\x1b[2K\x1b[1Gdone\x1b[?25h") == "done"
    assert strip_ansi("\x1b]0;title\x07text") == "text"


def test_strip_ansi_keeps_the_text_after_the_last_carriage_return():
    assert strip_ansi("10%\r50%\r100%") == "100%"
    assert strip_ansi("plain") == "plain"
