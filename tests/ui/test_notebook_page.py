
import pytest

from candide.ui.notebook_page import as_text, margin, results_of, shortened, table_of, text_page


def _code(source, *outputs, count=None):
    return {"cell_type": "code", "execution_count": count, "metadata": {}, "outputs": list(outputs), "source": source}


def _text(source, **more):
    return {"cell_type": "markdown", "metadata": {}, "source": source, **more}


def _data(**data):
    return {"output_type": "display_data", "data": {k.replace("_", "/"): v for k, v in data.items()}, "metadata": {}}


def _shown(**data):
    ((_kind, page),) = results_of([_data(**data)])
    return page


def _printed(text):
    return {"output_type": "stream", "name": "stdout", "text": [text]}


def test_words_are_a_log_with_their_colours_and_the_rest_a_page_in_the_order_they_came():
    found = results_of([_printed("\x1b[31m1\x1b[0m\n"), _data(text_plain="2"), _data(image_png="QUJD"), _printed("3\n")])
    assert [kind for kind, _page in found] == ["log", "page", "log"]
    assert (found[0][1].text, found[2][1].text) == ("\x1b[31m1\x1b[0m\n2", "3")


def test_a_cell_that_runs_or_waits_says_so():
    cell = _code("x", count=4)
    assert [margin(cell), margin(cell, "running"), margin(_code("x")), margin(_text("x"))] == ["[4]", "[*]", "[ ]", ""]


def test_a_long_text_shows_its_ends():
    text = shortened("\n".join(map(str, range(1000))) + "\n")
    assert text.startswith("0\n") and text.endswith("\n999") and "900 more lines" in text and len(text.split("\n")) == 101
    assert len(shortened("x" * 10_000)) < 2100


def test_an_error_shows_its_name_and_its_traceback():
    error = {"output_type": "error", "ename": "ValueError", "evalue": "no *b*", "traceback": ["\x1b[0;31mline\x1b[0m", 3]}
    ((kind, page),) = results_of([error])
    assert (kind, page.text) == ("log", "\x1b[0;31mline\x1b[0m")
    assert results_of([{**error, "traceback": []}])[0][1].text == "ValueError: no *b*"


def test_a_picture_is_named_by_what_it_holds():
    page = _shown(image_png="QUJD\n", text_plain="<Figure>")
    ((address, picture),) = page.pictures.items()
    assert f"![\\<Figure\\>]({address})" in page.text and picture.content() == b"ABC"
    assert _shown(image_png="QUJE").pictures.keys() != page.pictures.keys()
    with pytest.raises(ValueError):
        next(iter(_shown(image_png="QUJ").pictures.values())).content()


def test_an_attached_picture_shows_in_its_text():
    page = text_page(_text("![a](attachment:b%20c.png) ![d](attachment:none.png)", attachments={"b c.png": {"image/png": "QUJD"}}), "")
    assert len(page.pictures) == 1 and f"![a]({next(iter(page.pictures))})" in page.text and "attachment:none.png" in page.text


FRAME = """<div><style scoped>.a {b: c}</style><table border="1"><thead><tr style="x"><th></th><th>a|b</th></tr></thead>
<tbody><tr><th>0</th><td>1.5</td></tr><tr><th>1</th><td><script>alert(1)</script><b>x</b> &lt;y&gt;</td></tr></tbody></table><p>2 rows</p></div>"""


def test_a_table_is_read_from_its_html():
    assert table_of(FRAME) == "|  | a\\|b |\n| --- | --- |\n| 0 | 1\\.5 |\n| 1 | alert\\(1\\)x \\<y\\> |"
    assert table_of("<p>no</p>") is None and table_of("<table></table>") is None
    long = table_of("<table>" + "<tr><td>1</td></tr>" * 500 + "</table>")
    assert "399 more rows" in long and long.count("\n") < 110


def test_cells_over_several_rows_or_columns_are_written_once():
    """A pandas table grouped by two keys, with columns of two levels."""
    html = (
        "<table><tr><th></th><th></th><th colspan='2'>size</th></tr><tr><th></th><th></th><th>min</th><th>max</th></tr>"
        "<tr><th rowspan='2'>a</th><th>x</th><td>1</td><td>2</td></tr><tr><th>y</th><td>3</td><td>4</td></tr>"
        "<tr><th>b</th><th>x</th><td>5</td><td>6</td></tr></table>"
    )
    assert table_of(html).split("\n") == [
        "|  |  | size |  |", "| --- | --- | --- | --- |", "|  |  | min | max |", "| a | x | 1 | 2 |", "|  | y | 3 | 4 |", "| b | x | 5 | 6 |",
    ]
    wide = table_of("<table><tr><td colspan='999999' rowspan='999999'>a</td></tr><tr><td>b</td></tr></table>")
    assert wide.split("\n")[0].count("|") == 41 and len(wide) < 1000


def test_formulas_read_as_words():
    assert text_page(_text("Let $x_i^2$ cost $5 or $6, `$y$`"), "").text == "Let xᵢ² cost $5 or $6, `$y$`"
    assert _shown(text_latex="$\\displaystyle \\frac{a}{b}$", text_plain="<IPython.core.display.Math object>").text.startswith("![a\\/b](candide-formula:")
    ((kind, page),) = results_of([_data(text_latex="$x^2$", text_plain="x**2")])
    assert kind == "page" and page.text.startswith("![x²](candide-formula:")
    assert as_text(_data(text_latex="$x^2$", text_plain="x**2")) == "x**2"
    ((kind, _page),) = results_of([_data(text_latex="\\begin{tabular}{l}", text_plain="a table")])
    assert kind == "log"


def test_other_html_shows_the_plain_text():
    text = _shown(text_html="<script>evil()</script><b>x</b>", text_plain="plain").text
    assert "plain" in text and "evil" not in text
    assert "does not show\\: application\\/x" in results_of([{"output_type": "display_data", "data": {"application/x": {}}}])[0][1].text


def test_a_text_without_words_says_so():
    assert text_page(_text(" \n"), "*nothing*").text == "*nothing*" and text_page(_text("a"), "*nothing*").text == "a"



def _given(data):
    return {"output_type": "display_data", "data": data, "metadata": {}}


_FIGURE = {"data": [{"type": "bar", "x": ["a"], "y": [1], "name": "n"}], "layout": {"title": {"text": "Speeds [km/s]"}}}


def test_a_plotly_figure_is_drawn_and_told_to_an_agent():
    output = _given({"application/vnd.plotly.v1+json": _FIGURE, "text/html": "<div></div><script></script>"})
    ((kind, page),) = results_of([output])
    ((address, picture),) = page.pictures.items()
    assert kind == "page" and address in page.text and picture.content().startswith(b"<svg")
    assert as_text(output) == "[Plotly figure; Speeds [km/s]; bar n]"


def test_a_chart_that_a_browser_alone_draws_says_how_to_see_it():
    surface = _given({"application/vnd.plotly.v1+json": {"data": [{"type": "surface"}]}})
    altair = _given({"text/plain": "alt.Chart(...)", "text/html": "<script>vegaEmbed(spec)</script>"})
    ((_kind, page),) = results_of([surface, altair])
    assert "`fig.show(\"png\")`" in page.text and "`alt.renderers.enable(\"png\")`" in page.text and not page.pictures

