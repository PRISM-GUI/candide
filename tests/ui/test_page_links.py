"""Where a link in a Markdown page leads."""

import pytest

from candide.ui import page_links
from candide.ui.page_links import Place, heading_line, headings, line_of_fragment, place_of, slug_of

PAGE = """# Speasy

Install
-------
text
```
# not a heading
```
## Usage & `API` ##
## Install
### [Docs](https://a.org) now
####
| a |
"""


@pytest.mark.parametrize(
    "target, place",
    [
        ("b.md", Place("docs/b.md")),
        ("../src/a.py#L12", Place("src/a.py", "L12")),
        ("/README.md#install", Place("README.md", "install")),
        ("#usage", Place("docs/page.md", "usage")),
        ("my%20file.md?raw=1", Place("docs/my file.md")),
        ("../../secret", None),
        ("mailto:a@b.org", None),
        ("file:///etc/passwd", None),
        ("//server/share", None),
        ("C:\\x", None),
    ],
)
def test_the_file_a_link_names(target, place):
    assert place_of(target, "docs/page.md") == place


def test_headings_have_the_names_github_gives_them():
    assert [words for _line, words in headings(PAGE)] == [
        "Speasy", "Install", "Usage & `API`", "Install", "[Docs](https://a.org) now", ""]
    assert slug_of("Usage & `API`") == "usage--api"
    assert heading_line(PAGE, "speasy") == 0
    assert heading_line(PAGE, "install") == 2
    assert heading_line(PAGE, "install-1") == 9
    assert heading_line(PAGE, "docs-now") == 10
    assert heading_line(PAGE, "not-a-heading") is None
    assert line_of_fragment("x\ny", "L2") == 1
    assert line_of_fragment("x\ny", "L1-L2") == 0
    assert line_of_fragment("x", "") is None


@pytest.fixture
def followed(tmp_path, monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: done.append(("web", url)))
    done = []
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/b.md").write_text("# B\n")

    def follow(target):
        done.clear()
        page_links.follow(
            target, "docs/a.md", tmp_path.resolve(),
            open_file=lambda path: done.append(("open", path)),
            go_to=lambda path, fragment: done.append(("go", path, fragment)),
            say=lambda text: done.append(("say", text)),
        )
        return list(done)

    return follow


def test_a_link_is_followed(followed, tmp_path):
    assert followed("https://a.org") == [("web", "https://a.org")]
    assert followed("b.md#b") == [("open", "docs/b.md"), ("go", "docs/b.md", "b")]
    assert followed("c.md") == [("say", "docs/c.md is gone")]
    assert followed("../docs") == [("say", "docs is a folder")]
    assert followed("file:///etc/passwd")[0][0] == "say"
    (tmp_path / "docs/out.md").symlink_to("/etc/passwd")
    assert followed("out.md")[0][0] == "say"
