import pytest

from candide.core.pasted_pictures import keep, takes


@pytest.fixture
def root(tmp_path):
    (tmp_path / "doc/shots").mkdir(parents=True)
    (tmp_path / "doc/shots/a b.png").write_bytes(b"1")
    return tmp_path


def test_a_picture_goes_in_images_beside_the_page_under_a_free_name(root):
    assert keep(root, "doc/guide.md", "", "image/png", b"22") == ("doc/images/guide-1.png", "![${1:picture}](images/guide-1.png)$0")
    assert keep(root, "doc/guide.md", "", "image/png", b"33")[0] == "doc/images/guide-2.png"
    assert (root / "doc/images/guide-1.png").read_bytes() == b"22"
    assert keep(root, "my page.md", "", "image/jpeg", b"4") == ("images/my page-1.jpg", "![${1:picture}](images/my%20page-1.jpg)$0")


@pytest.mark.parametrize(
    "page, text",
    [("doc/a.md", "![no](https://a.org/x.png) ![gone](old/b.png)\n![x](shots/a%20b.png)"), ("doc/a.rst", ".. image:: shots/a%20b.png\n"), ("doc/a.tex", r"\includegraphics[width=1cm]{shots/a b.png}")],
)
def test_or_where_those_of_the_page_are(root, page, text):
    path, shown = keep(root, page, text, "image/png", b"2")
    assert path == "doc/shots/a-1.png" and "shots/a-1.png" in shown


def test_a_name_with_a_blank_in_a_paper(root):
    assert r"{images/my paper-1.png\}" in keep(root, "my paper.tex", "", "image/png", b"4")[1]


def test_never_outside_the_project_nor_through_a_link(root, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "x.png").write_bytes(b"1")
    assert keep(root, "a.md", f"![x](../{outside.name}/x.png)", "image/png", b"2")[0] == "images/a-1.png"
    (root / "doc/images").symlink_to(outside)
    with pytest.raises(ValueError, match="a link"):
        keep(root, "doc/a.md", "", "image/png", b"2")
    with pytest.raises(ValueError, match="image/tiff"):
        keep(root, "a.md", "", "image/tiff", b"2")


def test_the_pages_that_show_pictures():
    assert takes("README.MD") and takes("paper.tex") and not takes("a.py")
