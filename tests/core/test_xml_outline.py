import time

from candide.core.outline import outline
from candide.core.xml_outline import elements, is_xml


def _tree(text):
    entries = outline(elements("a.xml", text))
    return [(entry.symbol.name, entry.parent, entry.symbol.location.range.start.line, entry.last_line) for entry in entries]


def test_elements_hold_those_inside_them():
    text = '<?xml version="1.0"?>\n<menu>\n  <item id="open"/>\n  <item name="h\u00e9"><key>o</key></item>\n</menu>\n'
    assert _tree(text) == [("menu", None, 1, 4), ("item open", 0, 2, 2), ("item h\u00e9", 0, 3, 3), ("key", 2, 3, 3)]


def test_a_file_on_one_line_keeps_its_tree():
    assert _tree('<a><b><c/></b><b/><d>t</d></a>') == [("a", None, 0, 0), ("b", 0, 0, 0), ("c", 1, 0, 0), ("b", 0, 0, 0), ("d", 0, 0, 0)]


def test_a_file_being_written_shows_what_can_be_read():
    assert [name for name, *_ in _tree("<a>\n  <b>\n  <c x=>\n")] == ["a", "b"]
    assert _tree("") == [] and _tree("no xml") == []


def test_a_declared_encoding_does_not_matter_to_a_text():
    assert _tree('<?xml version="1.0" encoding="ISO-8859-1"?><a id="\u00e9"/>') == [("a \u00e9", None, 0, 0)]


def test_words_that_unfold_without_end_are_not_read():
    laughs = "".join(f'<!ENTITY l{n} "{f"&l{n - 1};" * 10}">' for n in range(1, 12))
    started = time.monotonic()
    assert _tree(f'<!DOCTYPE a [<!ENTITY l0 "ha">{laughs}]><a>&l11;</a>') == []
    assert time.monotonic() - started < 1


def test_a_very_large_file_shows_its_first_elements_at_once():
    started = time.monotonic()
    assert len(elements("a.xml", "<a>" + "<b/>" * 400_000 + "</a>")) == 5000
    assert time.monotonic() - started < 2
    assert len(_tree("<a>" * 3000)) == 3000


def test_which_files_are_xml():
    assert is_xml("res/Icon.SVG") and is_xml("chip.svd") and not is_xml("a.html")
