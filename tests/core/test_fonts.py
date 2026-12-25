import struct

import pytest

from candide.core import fonts


def font_file(family: str, style: str = "Regular", *, fixed: bool = True, old: tuple[str, str] | None = None) -> bytes:
    """The smallest font that says its name; `old`: the family and the style of before families had many faces."""
    said = {1: family, 2: style} if old is None else {1: old[0], 2: old[1], 16: family, 17: style}
    texts, records = b"", b""
    for name, text in said.items():
        data = text.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, name, len(data), len(texts))
        texts += data
    names = struct.pack(">HHH", 0, len(said), 6 + len(records)) + records + texts
    post = struct.pack(">IIIIII", 0x00030000, 0, 0, int(fixed), 0, 0)
    head = 12 + 2 * 16
    tables = struct.pack(">4sIII", b"name", 0, head, len(names)) + struct.pack(">4sIII", b"post", 0, head + len(names), len(post))
    return b"\0\1\0\0" + struct.pack(">HHHH", 2, 0, 0, 0) + tables + names + post


def test_the_regular_faces_of_fonts_for_code_by_family(tmp_path):
    (tmp_path / "deep" / "er").mkdir(parents=True)
    (tmp_path / "deep" / "er" / "hack.ttf").write_bytes(font_file("Hack"))
    (tmp_path / "hack-bold.ttf").write_bytes(font_file("Hack", "Bold"))
    (tmp_path / "arial.ttf").write_bytes(font_file("Arial", fixed=False))
    (tmp_path / "iosevka.OTF").write_bytes(font_file("Iosevka", "Regular", old=("Iosevka Regular", "Regular")))
    (tmp_path / "iosevka-thin.otf").write_bytes(font_file("Iosevka", "Thin", old=("Iosevka Thin", "Regular")))
    (tmp_path / "readme.txt").write_text("no font")
    assert fonts.code_fonts([tmp_path]) == {
        "Hack": tmp_path / "deep" / "er" / "hack.ttf",
        "Iosevka": tmp_path / "iosevka.OTF",
    }


@pytest.mark.parametrize("cut", [0, 3, 11, 20, 45, 60, 90])
def test_a_broken_font_is_passed_over(tmp_path, cut):
    (tmp_path / "broken.ttf").write_bytes(font_file("Broken")[:cut])
    (tmp_path / "good.ttf").write_bytes(font_file("Good"))
    assert list(fonts.code_fonts([tmp_path, tmp_path / "missing"])) == ["Good"]


def test_the_file_of_a_family_and_none_for_one_that_is_gone(tmp_path, monkeypatch):
    (tmp_path / "hack.ttf").write_bytes(font_file("Hack"))
    monkeypatch.setattr(fonts, "font_folders", lambda: [tmp_path])
    assert fonts.file_of("Hack") == str(tmp_path / "hack.ttf")
    assert fonts.file_of("Gone") == ""
    monkeypatch.setattr(fonts, "font_folders", None)
    assert fonts.file_of("") == ""  # nothing is read when none was chosen


def test_a_file_of_several_fonts_counts_for_its_first(tmp_path):
    one = font_file("Menlo")
    kind, count, *rest = struct.unpack(">4s4H", one[:12])
    shifted = b"".join(struct.pack(">4sIII", tag, total, start + 16, size) for tag, total, start, size in struct.iter_unpack(">4sIII", one[12:44]))
    (tmp_path / "menlo.ttc").write_bytes(b"ttcf" + struct.pack(">III", 0x00010000, 1, 16) + one[:12] + shifted + one[44:])
    assert list(fonts.code_fonts([tmp_path])) == ["Menlo"]
