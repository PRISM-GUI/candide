from candide.core.files import save_text


def test_a_file_keeps_its_line_endings(tmp_path):
    for name, ending in (("dos.txt", b"\r\n"), ("unix.txt", b"\n")):
        path = tmp_path / name
        path.write_bytes(b"one" + ending + b"two" + ending)
        save_text(path, "one\nTWO\n")
        assert path.read_bytes() == b"one" + ending + b"TWO" + ending


def test_a_new_or_empty_file_gets_plain_newlines(tmp_path):
    save_text(tmp_path / "new.txt", "a\nb\n")
    assert (tmp_path / "new.txt").read_bytes() == b"a\nb\n"
    (tmp_path / "empty.txt").write_bytes(b"")
    save_text(tmp_path / "empty.txt", "a\n")
    assert (tmp_path / "empty.txt").read_bytes() == b"a\n"


def test_text_already_holding_dos_endings_is_not_doubled(tmp_path):
    path = tmp_path / "dos.txt"
    path.write_bytes(b"one\r\n")
    save_text(path, "one\r\ntwo\n")
    assert path.read_bytes() == b"one\r\ntwo\r\n"


def test_a_file_mixing_both_endings_keeps_each_lines_own(tmp_path):
    path = tmp_path / "mixed.txt"
    path.write_bytes(b"one\ntwo\r\nthree\nfour\r\nlast")
    save_text(path, "one\nTWO\nnew\nthree\nfour\nlast\nmore")
    assert path.read_bytes() == b"one\nTWO\r\nnew\nthree\nfour\r\nlast\nmore"
    save_text(path, "four\n")
    assert path.read_bytes() == b"four\r\n"
