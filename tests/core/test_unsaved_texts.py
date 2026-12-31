import hashlib
import os
import pathlib

from candide.core import files, unsaved_texts
from candide.core.unsaved_texts import Kept, UnsavedTexts, digest_of


def test_what_is_kept_is_there_for_the_next_one_until_forgotten(tmp_path):
    texts = UnsavedTexts(tmp_path)
    assert texts.all() == []
    odd = Kept("src/é b.py", b'{"a"}\r\nx\n\n', "1")
    texts.keep(Kept("a.py", b"old", ""))
    texts.keep(Kept("a.py", "new é\n".encode(), "2"))
    texts.keep(odd)
    assert UnsavedTexts(tmp_path).all() == [Kept("a.py", "new é\n".encode(), "2"), odd]
    texts.forget("a.py")
    texts.forget("a.py")
    assert UnsavedTexts(tmp_path).all() == [odd]
    assert not list(tmp_path.iterdir())  # nothing in the project
    other = tmp_path / "other"
    other.mkdir()
    assert UnsavedTexts(other).all() == []


def test_a_text_that_another_program_reads_is_forgotten_once_it_is_read(tmp_path, monkeypatch):
    """Windows refuses to remove a file that is open."""
    texts, refused, unlink = UnsavedTexts(tmp_path), [], pathlib.Path.unlink
    texts.keep(Kept("a.py", b"x", ""))

    def in_use_at_first(self, missing_ok=False):
        if not refused:
            refused.append(self)
            raise PermissionError(13, "in use")
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(files, "_READ_SECONDS", 5)
    monkeypatch.setattr(pathlib.Path, "unlink", in_use_at_first)
    texts.forget("a.py")
    assert refused and texts.all() == []


def test_only_its_user_reads_it(tmp_path):
    texts = UnsavedTexts(tmp_path)
    texts.keep(Kept("a.py", b"secret", ""))
    (file,) = texts._folder.glob("*.text")
    if os.name != "nt":
        assert file.stat().st_mode & 0o777 == 0o600 and texts._folder.stat().st_mode & 0o777 == 0o700


def test_a_text_too_large_takes_its_older_one_away(tmp_path, monkeypatch):
    monkeypatch.setattr(unsaved_texts, "_MOST_BYTES", 10)
    texts = UnsavedTexts(tmp_path)
    texts.keep(Kept("a.py", b"short", ""))
    texts.keep(Kept("a.py", b"x" * 11, ""))
    assert texts.all() == []


def test_a_file_that_is_not_one_of_them_is_left_out(tmp_path):
    texts = UnsavedTexts(tmp_path)
    texts.keep(Kept("a.py", b"x", ""))
    for n, content in enumerate((b"", b"no line", b"[1]\nx", b'{"path": "../b.py", "base": ""}\nx', b'{"path": 3, "base": ""}\nx', b'{"path": "b.py"}\nx')):
        (texts._folder / f"{n}.text").write_bytes(content)
    assert [kept.path for kept in texts.all()] == ["a.py"]


def test_an_opening_that_never_ended_is_told_once(tmp_path):
    texts = UnsavedTexts(tmp_path)
    assert not texts.opening()
    texts.opened()
    assert not texts.opening()
    assert UnsavedTexts(tmp_path).opening()  # killed meanwhile
    texts.opened()
    assert not texts.opening()


def test_a_file_whose_lines_only_end_otherwise_is_the_same(tmp_path):
    (tmp_path / "a").write_bytes(b"x\r\ny\n")
    assert digest_of(tmp_path / "a") == hashlib.sha256(b"x\ny\n").hexdigest() and digest_of(tmp_path / "b") == ""
