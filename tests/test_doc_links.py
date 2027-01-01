"""The README and the manual: what they link to is there, and each picture says what it shows."""

import pathlib
import re

import pytest

from candide.core.page_notes import slug_of

ROOT = pathlib.Path(__file__).parents[1]
OURS = "https://github.com/PRISM-GUI/candide/blob/main/"
RAW = "https://raw.githubusercontent.com/PRISM-GUI/candide/main/"
PAGES = [ROOT / "README.md", ROOT / "AGENTS.md", *sorted((ROOT / "docs" / "manual").glob("*.md"))]


def _prose(page: pathlib.Path) -> str:
    """Without its examples of code: a link there is an example too."""
    return re.sub(r"`[^`\n]*`", "", re.sub(r"^```.*?^```", "", page.read_text("utf-8"), flags=re.M | re.S))


def _headings(page: pathlib.Path) -> set[str]:
    text = re.sub(r"^```.*?^```", "", page.read_text("utf-8"), flags=re.M | re.S)
    return {slug_of(words) for words in re.findall(r"^#+ +(.+)$", text, re.M)}


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_links_and_pictures_lead_somewhere(page):
    lost = []
    for target in re.findall(r"\]\(([^)\s]+)\)", _prose(page)):
        ours = target.removeprefix(OURS).removeprefix(RAW)
        if re.match(r"\w+:", ours):
            continue
        path, _, heading = ours.partition("#")
        file = (ROOT if ours != target else page.parent) / path if path else page
        if not file.exists() or (heading and heading not in _headings(file)):
            lost.append(target)
    assert lost == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_pictures_say_what_they_show(page):
    assert [picture for words, picture in re.findall(r"!\[([^\]]*)\]\(([^)\s]+)\)", _prose(page)) if len(words) < 20] == []


def test_every_picture_taken_is_used():
    told = "".join(page.read_text("utf-8") for page in PAGES)
    taken = re.findall(r'^@scene\("([\w-]+)"', (ROOT / "docs" / "pictures" / "scenes.py").read_text("utf-8"), re.M)
    assert [name for name in taken if f"pictures/{name}.png" not in told] == []
