"""What the lines of a notebook under review are coloured by. PRISM's documents need an app to hold them."""

import prism
import pytest

from candide.ui.cell_colours import colour


class _Page(prism.Model):
    page, aside = prism.document(""), prism.document("")

    def view(self, vb):
        vb.code_editor(self.page, read_only=True)


@pytest.fixture
def page():
    model = _Page()
    with prism.headless(model, timeout=20):
        yield model


TEXT = "# import this\nimport os  # don't\n{\nx = '''\nreturn 1"


@pytest.mark.skipif(not hasattr(prism.BoundDocument, "set_semantic_spans"), reason="this PRISM lays no colours over a text")
def test_a_text_has_no_colour_and_each_cell_begins_anew(page):
    page.page.set_text(TEXT)
    colour(page.page, page.aside, "python", [(1, 1), (3, 1), (4, 1)])
    found = page.page.semantic_spans
    assert {line for line, *_ in found} == {1, 3, 4} and page.page.language == ""
    assert (1, 0, 6, "keyword") in found and (4, 0, 6, "keyword") in found
    colour(page.page, page.aside, "python", None)
    assert page.page.semantic_spans == [] and page.page.language == "python"


def test_a_file_that_is_no_notebook_is_code_as_a_whole(page):
    colour(page.page, page.aside, "python", None)
    assert page.page.language == "python"


@pytest.mark.skipif(not hasattr(prism.BoundDocument, "set_semantic_spans"), reason="this PRISM lays no colours over a text")
def test_a_very_long_cell_is_coloured_at_its_beginning_only(page):
    page.page.set_text("import os\n" * 3000)
    colour(page.page, page.aside, "python", [(0, 3000)])
    assert 100 < len({line for line, *_ in page.page.semantic_spans}) < 1000
