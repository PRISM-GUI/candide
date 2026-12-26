import pytest

from candide.ui.page_completions import offered

FILES = ["README.md", "doc/guide.md", "doc/my notes.md", "doc/images/a.png", "src/a.py"]
TEXTS = {"doc/guide.md": "# One\n## The `x`!\n# One\n", "README.md": "# Install\n"}


def _said(page, before):
    return [item[1] for item in offered(page, before, FILES, TEXTS.get)]


def test_the_files_of_the_project_as_the_page_names_them():
    assert _said("doc/guide.md", "see [notes](") == ["my%20notes.md", "images/a.png", "../README.md", "../src/a.py"]
    assert _said("doc/guide.md", "![the orbit](im") == ["images/a.png"]
    assert offered("README.md", "[é](doc/gu", FILES, TEXTS.get)[0] == ("doc/guide.md", "doc/guide.md", "", False, (6, 0))


def test_the_headings_after_a_hash():
    assert _said("doc/guide.md", "[up](#") == ["#one", "#the-x", "#one-1"]
    assert offered("doc/guide.md", "[x](../README.md#in", FILES, TEXTS.get) == [("../README.md#install", "../README.md#install", "Install", False, (15, 0))]


@pytest.mark.parametrize("before", ["", "a (b", "[a](b.md) c", "[a](https://a.org/", "# Title", "[a](../src/a.py#", "[a](../../x.md#"])
def test_nothing_elsewhere(before):
    assert _said("doc/guide.md", before) == []
