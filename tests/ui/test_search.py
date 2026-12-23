import time

import pytest

from candide.ui import search
from candide.ui.search import BadPattern, Hit, Wanted, files_in, hit_label, pattern_of, text_query


def find(texts, needle, limit=200, **how):
    return search.find(texts, pattern_of(Wanted(needle, **how)), limit)


def _lines(text, needle, **how):
    return [hit.line for hit in find([("a", text)], needle, **how)]


def test_a_query_starting_with_percent_searches_text():
    assert text_query("%needle") == "needle"
    assert text_query("needle") is None


def test_find_lists_each_matching_line_with_its_byte_offset():
    texts = [
        ("a.py", "x = 1\nprint('Needle')\n"),
        ("b.py", "é needle needle\n"),
        ("c.py", "nothing here\n"),
    ]
    assert find(texts, "needle") == [
        Hit("a.py", 1, 7, "print('Needle')"),
        Hit("b.py", 0, 3, "é needle needle", 2),
    ]


def test_find_stops_at_the_limit_and_ignores_an_empty_query():
    texts = [("a.py", "hit\n" * 10)]
    assert len(find(texts, "hit", limit=3)) == 3
    assert find(texts, "") == []


def test_the_label_names_the_place_and_trims_the_line():
    assert hit_label(Hit("src/a.py", 4, 2, "    return needle  ")) == "src/a.py:5  return needle"
    long = Hit("a.py", 0, 0, "x" * 200)
    assert hit_label(long) == "a.py:1  " + "x" * 99 + "…"


def test_the_label_shows_the_match_of_a_very_long_line():
    text = "é" * 5000 + "needle" + "y" * 5000
    (hit,) = find([("a.js", text)], "needle")
    assert "needle" in hit_label(hit) and len(hit_label(hit)) < 120


def test_case_whole_words_and_regular_expressions():
    text = "Item\nitems\nan item\nitem_1"
    assert _lines(text, "item") == [0, 1, 2, 3]
    assert _lines(text, "item", case=True) == [1, 2, 3]
    assert _lines(text, "item", words=True) == [0, 2]
    assert _lines(text, "^item", regex=True, case=True) == [1, 3]
    assert _lines(text, "s$|_1", regex=True) == [1, 3]
    assert _lines("a.b\naxb", "a.b") == [0]
    assert _lines("one\ntwo", "x*", regex=True) == []  # matches of nothing


def test_a_line_ends_where_the_editor_says():
    # A form feed (old GNU sources) and U+2028 are characters, not ends of lines.
    assert _lines("a\f\nb\u2028\nneedle", "needle") == [2]


def test_a_bad_or_endless_regular_expression_is_said():
    with pytest.raises(BadPattern, match="Not a regular expression"):
        pattern_of(Wanted("(", regex=True))
    before = time.monotonic()
    with pytest.raises(BadPattern, match="too long"):
        find([("a", "a" * 5000 + "b")], "(a|aa)+$", regex=True)
    assert time.monotonic() - before < 10


def test_where_takes_folders_names_and_patterns():
    files = ["src/a.py", "src/b.cpp", "tests/a.py", "docs/src.md", "lib/src/c.py"]
    assert files_in(files, "") == files
    assert files_in(files, "src") == ["src/a.py", "src/b.cpp", "lib/src/c.py"]
    assert files_in(files, "*.py, !tests") == ["src/a.py", "lib/src/c.py"]
    assert files_in(files, "lib/src/") == ["lib/src/c.py"]
    assert files_in(files, "./src") == ["src/a.py", "src/b.cpp"]
    assert files_in(files, "!") == files


def test_ignored_files_are_left_out_unless_a_path_asks_for_them():
    files = ["a.py", "build/x.py", "notes.txt", "src/gen/b.py", "src/b.py"]
    ignored = ["build/", "notes.txt", "src/gen/"]
    assert files_in(files, "", ignored) == ["a.py", "src/b.py"]
    assert files_in(files, "*.py", ignored) == ["a.py", "src/b.py"]
    assert files_in(files, "./build", ignored) == ["build/x.py"]
    assert files_in(files, "src/gen", ignored) == ["src/gen/b.py"]


def test_the_offset_points_into_the_line_as_written():
    # "İ".lower() is two characters: an offset found in the lowered line would be one too far.
    assert find([("a.py", "İx needle")], "needle") == [Hit("a.py", 0, 4, "İx needle")]


def test_workspace_texts_prefer_the_open_buffer_and_skip_binary_and_huge_files(tmp_path):
    from candide.ui.search import MAX_BYTES, workspace_texts

    (tmp_path / "a.py").write_text("on disk\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("plain\n", encoding="utf-8", newline="\n")
    (tmp_path / "c.bin").write_bytes(b"\x00\x01needle")
    (tmp_path / "d.txt").write_text("x" * (MAX_BYTES + 1), encoding="utf-8")
    opened = {"a.py": "edited, not saved\n"}
    files = ["a.py", "b.py", "c.bin", "d.txt", "gone.py"]
    assert list(workspace_texts(tmp_path, files, opened.get)) == [
        ("a.py", "edited, not saved\n"),
        ("b.py", "plain\n"),
    ]


def test_a_replacement_touches_only_the_lines_asked_for():
    wanted = Wanted("a")
    new = search.replacer_of(wanted, r"\\1$1")
    assert search.replaced("a a\na\nba", pattern_of(wanted), {0, 2}, new) == (r"\\1$1 \\1$1" + "\na\nb" + r"\\1$1", 3)


def test_a_regular_expression_puts_its_groups_back():
    wanted = Wanted(r"(\w+)=(\w+)", regex=True)
    for template in ("$2=$1", r"\2=\1"):
        assert search.replaced("a=b c=d", pattern_of(wanted), {0}, search.replacer_of(wanted, template)) == ("b=a d=c", 2)
    with pytest.raises(BadPattern, match="Cannot replace"):
        search.replacer_of(wanted, "$3")


def test_files_on_disk_keep_their_endings_and_the_unreadable_are_said(tmp_path):
    (tmp_path / "dos.txt").write_bytes(b"old\r\nold\r\n")
    (tmp_path / "latin.txt").write_bytes(b"old \xe9\n")
    wanted = Wanted("old")
    lines = {"dos.txt": {1}, "latin.txt": {0}, "gone.txt": {0}}
    done = search.replace_on_disk(tmp_path, lines, pattern_of(wanted), search.replacer_of(wanted, "new"))
    assert (done.count, done.failed) == (1, ["latin.txt", "gone.txt"])
    assert (tmp_path / "dos.txt").read_bytes() == b"old\r\nnew\r\n"
    assert (tmp_path / "latin.txt").read_bytes() == b"old \xe9\n"


def test_links_are_neither_searched_nor_written_through(tmp_path):
    outside, root = tmp_path / "outside", tmp_path / "project"
    outside.mkdir()
    root.mkdir()
    (outside / "secret.txt").write_text("old\n")
    try:
        (root / "link.txt").symlink_to(outside / "secret.txt")
        (root / "folder").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this system lets nobody make links")
    assert list(search.workspace_texts(root, ["link.txt"], lambda _path: None)) == []
    wanted, lines = Wanted("old"), {"link.txt": {0}, "folder/secret.txt": {0}}
    done = search.replace_on_disk(root, lines, pattern_of(wanted), search.replacer_of(wanted, "new"))
    assert (done.count, done.failed) == (0, ["link.txt", "folder/secret.txt"])
    assert (outside / "secret.txt").read_text() == "old\n"


def test_a_replacement_is_taken_back_where_nothing_changed_since(tmp_path):
    for name in ("a.txt", "b.txt", "gone.txt"):
        (tmp_path / name).write_bytes(b"old\r\n")
    wanted = Wanted("old")
    lines = {name: {0} for name in ("a.txt", "b.txt", "gone.txt")}
    done = search.replace_on_disk(tmp_path, lines, pattern_of(wanted), search.replacer_of(wanted, "new"))
    (tmp_path / "b.txt").write_bytes(b"edited\n")
    (tmp_path / "gone.txt").unlink()
    assert search.put_back(tmp_path, done.files) == ["b.txt", "gone.txt"]
    assert (tmp_path / "a.txt").read_bytes() == b"old\r\n"
    assert (tmp_path / "b.txt").read_bytes() == b"edited\n"
