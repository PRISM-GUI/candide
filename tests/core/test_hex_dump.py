from candide.core.hex_dump import differences, hex_dump


def test_sixteen_bytes_in_a_line_with_their_address_and_their_text():
    assert hex_dump(0x20000000, b"hello world\x00\xff" + bytes(3) + b"end") == [
        "20000000  68 65 6c 6c 6f 20 77 6f  72 6c 64 00 ff 00 00 00  hello world.....",
        "20000010  65 6e 64                                          end",
    ]
    assert hex_dump(0, b"") == []


def test_the_bytes_that_changed_are_found_in_the_lines():
    before, now = bytes(40), bytearray(40)
    now[0], now[8], now[39] = 0x12, 0x34, 0x56
    lines = hex_dump(0x7FFFFFFFEAE0, bytes(now))
    found = differences(before, bytes(now), 0x7FFFFFFFEAE0)
    assert [(line, lines[line][begin:end]) for line, begin, end in found] == [(0, "12"), (0, "34"), (2, "56")]
    assert differences(before, b"", 0) == []
