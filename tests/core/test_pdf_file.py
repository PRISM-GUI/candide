import pytest
from pdf_help import small_pdf

from candide.core import pdf_file
from candide.core.pdf_file import Drawing, Link, PdfError

pytest.importorskip("pypdfium2")


@pytest.fixture
def pdf(tmp_path):
    (tmp_path / "a.pdf").write_bytes(small_pdf())
    return tmp_path / "a.pdf"


def test_its_pages_and_its_chapters(pdf):
    found = pdf_file.contents(pdf)
    assert found.sizes == [(200, 300), (300, 200)]  # the second is turned
    assert [(each.title, each.page) for each in found.chapters] == [("Second", 1)]


def test_words_are_found_where_they_are_seen(pdf):
    first, second = pdf_file.find(pdf, "waves")
    assert (first.page, second.page) == (0, 1)
    x, y, width, height = first.boxes[0]
    assert 65 < x < 75 and 30 < y < 45 and width > 40 > height
    _, _, width, height = second.boxes[0]
    assert height > width
    assert pdf_file.find(pdf, "tides") == []
    assert "Hello waves" in pdf_file.text_of(pdf, [0, 1])


def test_links_lead_to_a_page_or_to_the_web(pdf):
    assert pdf_file.link_at(pdf, 0, 40, 45) == Link(1, 0.0, "")
    assert pdf_file.link_at(pdf, 0, 40, 245) == Link(None, 0.0, "https://example.org/a")
    assert pdf_file.link_at(pdf, 0, 190, 150) is None


def test_the_pages_asked_for_are_drawn_opaque(pdf):
    drawn = []
    Drawing(pdf, [1, 0], 2.0).run(drawn.append)
    assert [page.number for page in drawn] == [1, 0]
    first = drawn[1]
    assert (first.width, first.height) == (400, 600) and first.rgba[:4] == b"\xff\0\0\xff" and set(first.rgba[3::4]) == {255}
    assert "".join(letter[4] for letter in first.letters) == "Hello waves"
    x, y, width, height, said = first.letters[0]
    assert said == "H" and 18 < x < 23 and 25 < y < 40 and 5 < width < height < 30


def test_what_is_no_pdf_says_so(tmp_path):
    (tmp_path / "b.pdf").write_text("no")
    with pytest.raises(PdfError, match="not a PDF"):
        pdf_file.contents(tmp_path / "b.pdf")
