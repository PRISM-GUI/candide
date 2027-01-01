# Sphinx configuration of the manual's site (Read the Docs): docs/index.md and the pages of docs/manual, read by MyST.
import pathlib
import re

project = "Candide"
author = "Alexis Jeandet"
copyright = "2027, Alexis Jeandet"

extensions = ["myst_parser", "sphinx_copybutton", "sphinxcontrib.mermaid"]
myst_enable_extensions = ["html_image", "colon_fence"]
myst_heading_anchors = 4
myst_fence_as_directive = ["mermaid"]

source_suffix = {".md": "markdown"}
root_doc = "index"
include_patterns = ["index.md", "manual/*.md", "release-notes/*.md"]
exclude_patterns = ["manual/README.md", "release-notes/next.md"]  # the first is the front page, in index.md
suppress_warnings = ["myst.header", "misc.highlighting_failure"]

html_theme = "furo"
html_title = "Candide, an IDE where AI agents work beside you"
html_short_title = "Candide"
html_theme_options = {
    "source_repository": "https://github.com/PRISM-GUI/candide/",
    "source_branch": "main",
    "source_directory": "docs/",
}

# Pages link to other files of the repository with paths that work on GitHub: on the site, they go there.
DOCS = pathlib.Path(__file__).resolve().parent
REPO = DOCS.parent
GITHUB = "https://github.com/PRISM-GUI/candide/blob/main/"
LINK = re.compile(r"(?<!!)(\[[^\]]*\]\()([^)#\s]+)")


def _served(path):
    return path.suffix == ".md" and path.parent in (DOCS / "manual", DOCS / "release-notes")


def _to_github(app, docname, source):
    here = (DOCS / docname).parent

    def swap(found):
        target = (here / found[2]).resolve()
        if target == DOCS / "manual" / "README.md":
            return found[1] + "/index.md"
        if "://" in found[2] or found[2].startswith("mailto:") or _served(target) or not target.is_relative_to(REPO):
            return found[0]
        return found[1] + GITHUB + target.relative_to(REPO).as_posix()

    source[0] = LINK.sub(swap, source[0])


def _front_page(app, docname, source):
    """The manual's README, whose links start from its folder."""
    if docname == "index":
        readme = (DOCS / "manual" / "README.md").read_text(encoding="utf-8")
        pages = re.sub(r"(\]\()(?!\w+://|\.\./|#)", r"\1manual/", readme).replace("](../", "](")
        source[0] = pages + "\n" + source[0]


def setup(app):
    app.connect("source-read", _front_page, priority=400)
    app.connect("source-read", _to_github)
