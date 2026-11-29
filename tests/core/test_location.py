from candide.core.location import byte_to_utf16, utf16_to_byte


def test_ascii_is_the_same_both_ways():
    assert utf16_to_byte("hello", 3) == 3 and byte_to_utf16("hello", 3) == 3


def test_emoji_counts_two_utf16_units_and_four_bytes():
    line = "a😀b"
    assert utf16_to_byte(line, 3) == 5  # after the emoji
    assert byte_to_utf16(line, 5) == 3


def test_accented_letter_is_one_unit_two_bytes():
    assert utf16_to_byte("é=1", 1) == 2 and byte_to_utf16("é=1", 2) == 1


def test_positions_past_the_end_clamp_to_the_line_end():
    assert utf16_to_byte("ab", 10) == 2 and byte_to_utf16("ab", 10) == 2
