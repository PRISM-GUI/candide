import pytest

from candide.core.page_notes import as_github

FILES = ["index.md", "guides/DSP toolbox.md", "guides/index.md", "reference/Python API/Plotting.md", "old/deep/Plotting.md", "Plotting.py", "static/hero one.png"]


def _said(text):
    return as_github(text, lambda: FILES)


def test_the_settings_above_a_page_are_a_block_of_code():
    assert _said("---\ntitle: SciQLop\ntags:\n  - a\n---\n# One\n") == "```yaml\ntitle: SciQLop\ntags:\n  - a\n```\n# One\n"
    assert _said("+++\ntitle = 1\n+++") == "```toml\ntitle = 1\n```"
    assert _said("---\na: |\n  ```\n---\n") == "~~~~yaml\na: |\n  ```\n~~~~\n"


@pytest.mark.parametrize("text", ["---\n\nA line above.\n\n---\n", "Words\n---\na: 1\n---\n", "---\na: 1\n", "----\na\n----\n"])
def test_a_line_drawn_across_the_page_stays_one(text):
    assert _said(text) == text


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ("[[DSP toolbox]]", "[DSP toolbox](/guides/DSP%20toolbox.md)"),
        ("[[guides/dsp toolbox.md|the tools]]", "[the tools](/guides/DSP%20toolbox.md)"),
        ("[[Plotting#Several axes]]", "[Plotting#Several axes](/old/deep/Plotting.md#several-axes)"),
        ("[[reference/Python API/Plotting#A#B, c|p]]", "[p](/reference/Python%20API/Plotting.md#b-c)"),
        ("[[#Sharing it]]", "[Sharing it](#sharing-it)"),
        ("| [[DSP toolbox\\|d]] |", "| [d](/guides/DSP%20toolbox.md) |"),
        ("![[hero one.png|A hero]]", "![A hero](/static/hero%20one.png)"),
        ("![[hero one.png|300]]", "![](/static/hero%20one.png)"),
        ("![[DSP toolbox]]", "[DSP toolbox](/guides/DSP%20toolbox.md)"),
    ],
)
def test_a_link_by_the_name_of_a_page(written, said):
    assert _said(f"See {written}.") == f"See {said}."


@pytest.mark.parametrize("text", ["[[nothing there]]", "[[1, 2], [3, 4]]", "`[[DSP toolbox]]`", "```\n[[DSP toolbox]]\n```\n", "[[]]", "[[|a]]", "[[toolbox]]"])
def test_what_names_no_page_stays_as_it_is(text):
    assert _said(text) == text


def test_the_project_is_not_listed_for_a_page_without_such_links():
    assert as_github("# One\n[a](b.md)", lambda: pytest.fail("listed")) == "# One\n[a](b.md)"
