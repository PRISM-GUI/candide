import io
import math

import pytest

from candide.neovim import msgpack
from candide.neovim.msgpack import Handle, MsgpackError, pack, read


def _back(value):
    return read(io.BytesIO(pack(value)))


@pytest.mark.parametrize("value", [
    None, True, False, 0, 127, 128, 255, 65536, 2**63, 2**64 - 1, -1, -32, -33, -(2**63), 1.5, math.inf,
    "", "é" * 15, "x" * 31, "x" * 32, "x" * 300, "x" * 70000, b"", b"\xff" * 300, b"y" * 70000,
    [], [1, [2, ["a"]]], list(range(40)), list(range(70000)), {}, {"a": [1], 2: None}, {str(n): n for n in range(20)},
    Handle(0, 1), Handle(1, 1000), Handle(2, 2**40),
])
def test_what_is_packed_reads_back(value):
    assert _back(value) == value


@pytest.mark.parametrize("data, value", [
    (b"\xcc\xc8", 200), (b"\xcd\x01\x00", 256), (b"\xd0\x9c", -100), (b"\xd1\xff\x00", -256), (b"\xca\x3f\xc0\x00\x00", 1.5),
    (b"\xd4\x00\x05", Handle(0, 5)), (b"\xd5\x01\xcc\xc8", Handle(1, 200)), (b"\xd4\x07\x05", b"\x05"),
    (b"\xdf\x00\x00\x00\x01\xa1a\x01", {"a": 1}), (b"\xa1\xff", "\ufffd"),
])
def test_the_forms_only_the_other_side_writes(data, value):
    assert read(io.BytesIO(data)) == value


def test_messages_follow_each_other_and_the_end_is_said():
    stream = io.BytesIO(pack([1]) + pack("two"))
    assert [read(stream), read(stream)] == [[1], "two"]
    with pytest.raises(EOFError):
        read(stream)
    with pytest.raises(EOFError):
        read(io.BytesIO(pack("cut short")[:-1]))


def test_what_is_too_deep_or_too_large_is_refused():
    with pytest.raises(MsgpackError, match="deep"):
        read(io.BytesIO(b"\x91" * 100_000))
    with pytest.raises(MsgpackError, match="large"):
        read(io.BytesIO(b"\xdd\xff\xff\xff\xff"))
    with pytest.raises(MsgpackError, match="large"):
        read(io.BytesIO(b"\xc6\xff\xff\xff\xff"))


def test_a_message_is_counted_whole(monkeypatch):
    monkeypatch.setattr(msgpack, "MAX_BYTES", 1000)
    assert read(io.BytesIO(pack(["x" * 400] * 2)))
    with pytest.raises(MsgpackError, match="large"):
        read(io.BytesIO(pack(["x" * 400] * 3)))


@pytest.mark.parametrize("data", [b"\xc1", b"\x81\x90\x01", b"\xd4\x00\xc0"])
def test_nonsense_is_refused(data):
    with pytest.raises(MsgpackError):
        read(io.BytesIO(data))


def test_what_has_no_form_is_not_sent():
    loop = []
    loop.append(loop)
    for value in (object(), 2**64, loop):
        with pytest.raises(MsgpackError):
            pack(value)
