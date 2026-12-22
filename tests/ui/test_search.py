from candide.ui.search import Hit, find, hit_label, text_query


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
        Hit("b.py", 0, 3, "é needle needle"),
    ]


def test_find_stops_at_the_limit_and_ignores_an_empty_query():
    texts = [("a.py", "hit\n" * 10)]
    assert len(find(texts, "hit", limit=3)) == 3
    assert find(texts, "") == []


def test_the_label_names_the_place_and_trims_the_line():
    assert hit_label(Hit("src/a.py", 4, 2, "    return needle  ")) == "src/a.py:5  return needle"
    long = Hit("a.py", 0, 0, "x" * 200)
    assert hit_label(long) == "a.py:1  " + "x" * 99 + "…"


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
