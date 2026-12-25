
import prism
import pytest

from candide.core import notebook as nb
from candide.ui.notebook_page import cell_at, headers, label, page_of, shortened, swallowing, table_of

SECRET = "nb-secret"


def _code(source, *outputs, count=None):
    return {"cell_type": "code", "execution_count": count, "metadata": {}, "outputs": list(outputs), "source": source}


def _text(source, **more):
    return {"cell_type": "markdown", "metadata": {}, "source": source, **more}


def _page(*cells, **more):
    return page_of(cells, "python", SECRET, more.pop("states", {}), **more)


def _shown(**data):
    return _page(_code("x", {"output_type": "display_data", "data": {k.replace("_", "/"): v for k, v in data.items()}, "metadata": {}}))


def test_a_cell_shows_its_number_its_code_and_what_it_printed():
    text = _page(_code("print(1)", {"output_type": "stream", "name": "stdout", "text": ["\x1b[31m1\x1b[0m\n"]}, count=4)).text
    assert text == f"[In \\[4\\]]({SECRET}:cell:0)\n\n```python\nprint(1)\n```\n\n*Out*\n\n> ```\n> 1\n> ```\n"


def test_a_cell_that_runs_or_waits_says_so():
    cell = _code("x", count=4)
    assert [label(cell), label(cell, "running"), label(_code("x"), "waiting"), label(_text("x"))] == ["In [4]", "In [*] running", "In [*] waiting", "Text"]


def test_backticks_in_a_text_do_not_end_its_block():
    assert "````python\na = '''```'''\n````" in _page(_code("a = '''```'''")).text


def test_a_long_text_shows_its_ends():
    text = shortened("\n".join(map(str, range(1000))) + "\n")
    assert text.startswith("0\n") and text.endswith("\n999") and "900 more lines" in text and len(text.split("\n")) == 101
    assert len(shortened("x" * 10_000)) < 2100


def test_an_error_shows_its_name_and_its_traceback():
    text = _page(_code("x", {"output_type": "error", "ename": "ValueError", "evalue": "no *b*", "traceback": ["\x1b[0;31mline\x1b[0m", 3]})).text
    assert "> **ValueError\\: no \\*b\\***" in text and "> line\n" in text


def test_a_picture_is_named_by_what_it_holds():
    page = _shown(image_png="QUJD\n", text_plain="<Figure>")
    ((address, picture),) = page.pictures.items()
    assert f"![\\<Figure\\>]({address})" in page.text and picture.content() == b"ABC"
    assert _shown(image_png="QUJE").pictures.keys() != page.pictures.keys()
    with pytest.raises(ValueError):
        next(iter(_shown(image_png="QUJ").pictures.values())).content()


def test_an_attached_picture_shows_in_its_text():
    page = _page(_text("![a](attachment:b%20c.png) ![d](attachment:none.png)", attachments={"b c.png": {"image/png": "QUJD"}}))
    assert len(page.pictures) == 1 and f"![a]({next(iter(page.pictures))})" in page.text and "attachment:none.png" in page.text


FRAME = """<div><style scoped>.a {b: c}</style><table border="1"><thead><tr style="x"><th></th><th>a|b</th></tr></thead>
<tbody><tr><th>0</th><td>1.5</td></tr><tr><th>1</th><td><script>alert(1)</script><b>x</b> &lt;y&gt;</td></tr></tbody></table><p>2 rows</p></div>"""


def test_a_table_is_read_from_its_html():
    assert table_of(FRAME) == "|  | a\\|b |\n| --- | --- |\n| 0 | 1\\.5 |\n| 1 | alert\\(1\\)x \\<y\\> |"
    assert table_of("<p>no</p>") is None and table_of("<table></table>") is None
    assert table_of("<table><tr><td colspan='2'>a</td></tr></table>") is None
    long = table_of("<table>" + "<tr><td>1</td></tr>" * 500 + "</table>")
    assert "399 more rows" in long and long.count("\n") < 110


def test_other_html_shows_the_plain_text():
    text = _shown(text_html="<script>evil()</script><b>x</b>", text_plain="plain").text
    assert "plain" in text and "evil" not in text
    assert "does not show\\: application\\/x" in _page(_code("x", {"output_type": "display_data", "data": {"application/x": {}}})).text


def test_a_notebook_cannot_make_a_header():
    assert cell_at("nb-secret:cell:3", SECRET) == 3
    assert cell_at("nb-other:cell:3", SECRET) is None and cell_at("nb-secret:cell:x", SECRET) is None


@pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
def test_a_text_that_swallows_what_follows_is_found():
    class Window(prism.Model):
        page = prism.document("")

        def view(self, vb):
            vb.text_view(self.page)

    window = Window()
    with prism.headless(window, timeout=20):

        def found(cells, as_source=()):
            window.page.set_text(_page(*cells, as_source=as_source).text, markdown=True)
            return headers(window.page.text, window.page.spans, SECRET)

        good = [_text("In [1]\n\n[In](nb-other:cell:1)\n\n- a"), _code("In = 1"), _text("# T"), _code("")]
        assert sorted(found(good)) == [0, 1, 2, 3]
        for opened in ("```\nleft open", "<!-- left open", "<pre>\nleft open", "~~~~"):
            cells = [_code("1"), _text(opened), _code("2"), _code("3")]
            assert swallowing(cells, found(cells)) == {1}, opened
            assert sorted(found(cells, as_source={1})) == [0, 1, 2, 3]
