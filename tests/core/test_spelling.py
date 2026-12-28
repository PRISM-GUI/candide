import json
import shutil

import pytest

from candide.core import spelling
from candide.core.spelling import Misspelt, RightWords, moved, read


def _typo(path, line, at, word, *instead):
    return json.dumps({"type": "typo", "path": path, "line_num": line, "byte_offset": at, "typo": word, "corrections": list(instead)})


def test_what_typos_says_is_read_and_a_files_name_is_left_out():
    output = "\n".join([
        _typo("./a.py", 3, 22, "wich", "which", "witch"),
        json.dumps({"type": "typo", "path": "teh.py", "byte_offset": 0, "typo": "teh", "corrections": ["the"]}),
        json.dumps({"type": "binary_file", "path": "b.png"}),
        _typo("./a.py", 4, 0, "\u00e9tte"),
    ])
    assert read(output) == {"./a.py": [Misspelt(2, 22, 26, "wich", ("which", "witch")), Misspelt(3, 0, 5, "\u00e9tte", ())]}


@pytest.mark.parametrize(
    "new, lines",
    [
        ("a x b y c", [1, 3]),
        ("new a x b y c", [2, 4]),
        ("a x new b y c", [1, 4]),
        ("a x b c", [1]),
        ("a xx b y c", [3]),
        ("a x b y c y c", [1, 3]),
        ("", []),
    ],
)
def test_what_was_found_follows_its_line(new, lines):
    old = "a x b y c".split()
    found = [Misspelt(1, 0, 1, "x", ()), Misspelt(3, 0, 1, "y", ())]
    assert [each.line for each in moved(found, old, new.split())] == lines


def test_a_word_said_right_stays_so(tmp_path):
    right = RightWords(tmp_path / "words.txt")
    found = [Misspelt(0, 0, 3, "Teh", ()), Misspelt(0, 4, 8, "wich", ())]
    right.accept("teh")
    RightWords(tmp_path / "words.txt").accept("Other")
    assert (tmp_path / "words.txt").read_text() == "other\nteh\n"
    assert right.among(found) == found[1:] == RightWords(tmp_path / "words.txt").among(found)


def test_a_word_that_could_not_be_kept_is_still_misspelt(tmp_path, monkeypatch):
    def broken(*_args, **_more):
        raise OSError("the words file cannot be written")

    monkeypatch.setattr(spelling, "write_atomic", broken)
    right = RightWords(tmp_path / "words.txt")
    found = [Misspelt(0, 0, 3, "teh", ())]
    with pytest.raises(OSError):
        right.accept("teh")
    assert right.among(found) == found


@pytest.mark.skipif(shutil.which("typos") is None, reason="typos is not installed")
def test_the_real_program(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n# \u00e9t\u00e9 teh wheres\n")
    (tmp_path / "typos.toml").write_text("[default.extend-words]\nwheres = 'wheres'\n")
    program = shutil.which("typos")
    teh = Misspelt(1, 8, 11, "teh", ("the",))
    assert spelling.in_text(program, tmp_path, (tmp_path / "a.py").read_text()) == [teh]
    assert spelling.in_text(program, tmp_path, "right\n") == []
    assert spelling.in_project(program, tmp_path) == {"a.py": [teh]}
    (tmp_path / "typos.toml").write_text("[nonsense")
    with pytest.raises(ValueError):
        spelling.in_text(program, tmp_path, "teh\n")
