import sys
import time

import pytest

from candide.core.rst_page import Context, markdown_of


def read_from(files):
    """A `read` answering from `files`, recording the paths it was asked for."""
    calls = []

    def read(path):
        calls.append(path)
        return files.get(path)

    read.calls = calls
    return read


def test_empty_text():
    assert markdown_of("") == ""


def test_a_paragraph():
    assert markdown_of("Hello world.") == "Hello world.\n"


def test_sections_keep_their_lines():
    text = "Title\n=====\n\nBody text.\n\nSub\n---\n\nMore.\n"
    assert markdown_of(text) == "# Title\n\n\nBody text.\n\n## Sub\n\n\nMore.\n"


def test_inline_markup_and_escapes():
    assert markdown_of("Some *em* and **strong** and ``lit`` and 5 * 3 and a_b.") == ("Some *em* and **strong** and `lit` and 5 \\* 3 and a\\_b.\n")


def test_a_literal_with_a_backquote_gets_a_longer_fence():
    assert markdown_of("``a ` b``") == "`` a ` b ``\n"


def test_the_default_role_is_italic():
    assert markdown_of("`text`") == "*text*\n"


def test_a_line_starting_like_markdown_is_escaped():
    assert markdown_of("# not a heading") == "\\# not a heading\n"
    assert markdown_of("> not a quote") == "\\> not a quote\n"


def test_lists():
    assert markdown_of("- one\n- two\n") == "- one\n- two\n"
    assert markdown_of("1. one\n2. two\n") == "1. one\n2. two\n"
    assert markdown_of("- one\n- two\n\n  - nested\n") == "- one\n- two\n\n  - nested\n"


def test_a_definition_list():
    assert markdown_of("Term\n    Definition text.\n") == "**Term**\n\nDefinition text.\n"


def test_a_field_list():
    assert markdown_of("Text.\n\n:Author: Me\n") == "Text.\n\n**Author:** Me\n"


def test_an_option_list():
    assert markdown_of("-a  description\n-b  other\n") == "`-a` — description\n`-b` — other\n"


def test_a_line_block():
    assert markdown_of("| one\n| two\n") == "one  \ntwo\n"


def test_a_block_quote():
    assert markdown_of("    quoted\n") == "> quoted\n"


def test_a_literal_block():
    assert markdown_of("Code::\n\n    x = 1\n") == "Code:\n\n```\nx = 1\n```\n"


def test_a_doctest_block_is_python():
    assert markdown_of(">>> x = 1\n>>> x\n1\n") == "```python\n>>> x = 1\n>>> x\n1\n```\n"


def test_a_code_block_directive():
    text = ".. code-block:: python\n   :linenos:\n   :caption: Example\n\n   x = 1\n"
    assert markdown_of(text) == "**Example**\n```python\nx = 1\n```\n"


def test_math():
    assert markdown_of(":math:`x^2`") == "$x^2$\n"
    assert markdown_of(".. math::\n\n   x = 1\n") == "$$\nx = 1\n$$\n"


def test_a_mermaid_block():
    assert markdown_of(".. mermaid::\n\n   graph TD\n   A --> B\n") == "```mermaid\ngraph TD\nA --> B\n```\n"


@pytest.mark.parametrize(
    "text, expected",
    [
        (".. note:: Remember this.\n\n   More text.\n", "> [!NOTE]\n> Remember this.\n>\n> More text.\n"),
        (".. note:: **Not** ``x``\n   here.\n", "> [!NOTE]\n> **Not** `x`\n> here.\n"),
        (".. topic:: The ``x``\n\n   text\n", "> [!NOTE]\n> **The `x`**\n>\n> text\n"),
        (".. tip::\n\n   text\n", "> [!TIP]\n> text\n"),
        (".. important::\n\n   text\n", "> [!IMPORTANT]\n> text\n"),
        (".. warning::\n\n   text\n", "> [!WARNING]\n> text\n"),
        (".. caution::\n\n   text\n", "> [!CAUTION]\n> text\n"),
        (".. hint::\n\n   text\n", "> [!TIP]\n> **Hint**\n>\n> text\n"),
        (".. attention::\n\n   text\n", "> [!WARNING]\n> **Attention**\n>\n> text\n"),
        (".. danger::\n\n   text\n", "> [!CAUTION]\n> **Danger**\n>\n> text\n"),
        (".. error::\n\n   text\n", "> [!CAUTION]\n> **Error**\n>\n> text\n"),
        (".. seealso::\n\n   text\n", "> [!NOTE]\n> **See Also**\n>\n> text\n"),
        (".. admonition:: Title\n\n   text\n", "> [!NOTE]\n> **Title**\n>\n> text\n"),
        (".. topic:: Title\n\n   text\n", "> [!NOTE]\n> **Title**\n>\n> text\n"),
        (".. versionadded:: 1.2\n\n   text\n", "> [!NOTE]\n> **New in version 1.2**\n>\n> text\n"),
        (".. versionchanged:: 1.2\n\n   text\n", "> [!NOTE]\n> **Changed in version 1.2**\n>\n> text\n"),
        (".. deprecated:: 1.2\n\n   text\n", "> [!NOTE]\n> **Deprecated since version 1.2**\n>\n> text\n"),
    ],
)
def test_admonitions_become_github_alerts(text, expected):
    assert markdown_of(text) == expected


def test_a_transition():
    assert markdown_of("a\n\n----\n\nb\n") == "a\n\n---\n\nb\n"


def test_a_grid_table():
    text = "+---+---+\n| a | b |\n+===+===+\n| c | d |\n+---+---+\n"
    assert markdown_of(text) == "| a | b |\n| --- | --- |\n| c | d |\n"


def test_a_table_with_cells_that_span_is_html():
    text = "+---+---+\n| a     |\n+===+===+\n| c | d |\n+---+---+\n"
    assert markdown_of(text) == '<table>\n<tr><th colspan="2">a</th></tr>\n<tr><td>c</td><td>d</td></tr>\n</table>\n'


def test_a_list_table_and_the_pipe_in_a_cell():
    text = ".. list-table::\n\n   * - a | b\n     - c\n"
    assert markdown_of(text) == "| a \\| b | c |\n| --- | --- |\n"


def test_a_csv_table():
    text = ".. csv-table::\n\n   a, b\n   c, d\n"
    assert markdown_of(text) == "| a | b |\n| --- | --- |\n| c | d |\n"


def test_footnotes():
    text = "Text with a note [1]_.\n\n.. [1] The note text.\n"
    assert markdown_of(text) == "Text with a note [^1].\n\n[^1]: The note text.\n"


def test_citations():
    text = "See [ref]_.\n\n.. [ref] The reference.\n"
    assert markdown_of(text) == "See \\[ref\\].\n\n**ref** The reference.\n"


def test_images():
    assert markdown_of(".. image:: pic.png\n") == "![](pic.png)\n"
    assert markdown_of(".. image:: pic.png\n   :alt: A pic\n   :width: 200\n") == '<img src="pic.png" alt="A pic" width="200">\n'


def test_a_figure_with_its_caption():
    assert markdown_of(".. figure:: pic.png\n\n   A caption.\n") == "![](pic.png)\n\n*A caption.*\n"


def test_comments_and_targets_are_left_out():
    assert markdown_of(".. a comment\n\n.. _label:\n\nText.\n") == "\n\n\n\nText.\n"


def test_substitutions():
    assert markdown_of(".. |name| replace:: World\n\nHello |name|!\n") == "\n\nHello World!\n"


def test_links():
    assert markdown_of("See `Example <https://example.com>`_ now.\n") == "See [Example](https://example.com) now.\n"
    text = ".. _label:\n\nTarget paragraph.\n\nSee `words <label_>`_.\n"
    assert markdown_of(text) == "\n\nTarget paragraph.\n\nSee [words](#L3).\n"


def test_the_doc_role():
    read = read_from({"docs/usage.rst": "Usage\n=====\n\nBody.\n"})
    assert markdown_of(":doc:`usage`", path="docs/index.rst", read=read) == "[Usage](usage.rst)\n"
    assert markdown_of(":doc:`Words <usage>`", path="docs/index.rst", read=read) == "[Words](usage.rst)\n"
    assert markdown_of(":doc:`usage`", path="docs/index.rst", read=lambda p: None) == "[usage](usage.rst)\n"


def test_a_page_may_be_markdown_or_a_notebook():
    read = read_from({"docs/a.md": "# A\n", "docs/b.ipynb": "{}", "docs/index.rst": "Top\n===\n"})
    text = ".. toctree::\n\n   ./a\n   b\n   index\n   gone\n"
    assert markdown_of(text, path="docs/index.rst", read=read) == "- [a](a.md)\n- [b](b.ipynb)\n- [Top](index.rst)\n- [gone](gone.rst)\n"


def test_a_picture_that_is_a_link():
    assert markdown_of(".. image:: b.svg\n   :target: https://example.com\n") == "[![](b.svg)](https://example.com)\n"


def test_the_ref_role():
    text = ".. _mylabel:\n\nTarget paragraph.\n\nSee :ref:`mylabel` and :ref:`words <mylabel>` and :ref:`missing`.\n"
    assert markdown_of(text) == "\n\nTarget paragraph.\n\nSee [mylabel](#L3) and [words](#L3) and missing.\n"
    assert markdown_of(".. _Top:\n\nA title\n=======\n\n:ref:`top`\n").endswith("[A title](#a-title)\n")


def test_python_roles():
    assert markdown_of(":func:`~a.b.c`") == "`c`\n"
    assert markdown_of(":func:`text <a.b.c>`") == "`text`\n"
    assert markdown_of(":py:class:`X`") == "`X`\n"


def test_sup_and_sub():
    assert markdown_of(":sup:`2`") == "<sup>2</sup>\n"
    assert markdown_of(":sub:`i`") == "<sub>i</sub>\n"


def test_file_kbd_and_guilabel_roles():
    assert markdown_of(":kbd:`Ctrl-C`") == "`Ctrl-C`\n"
    assert markdown_of(":file:`a.py`") == "`a.py`\n"
    assert markdown_of(":guilabel:`OK`") == "**OK**\n"


def test_the_abbr_role():
    assert markdown_of(":abbr:`HTML (HyperText Markup Language)`") == '<abbr title="HyperText Markup Language">HTML</abbr>\n'


def test_the_term_role_is_plain():
    assert markdown_of(":term:`word`") == "word\n"


def test_the_download_role():
    assert markdown_of(":download:`file <../files/a.txt>`", path="docs/page.rst") == "[file](../files/a.txt)\n"


def test_an_unknown_role_is_its_text_plain():
    assert markdown_of(":frob:`text`") == "text\n"


def test_an_unknown_directive_is_a_line_of_code_and_its_content():
    assert markdown_of(".. frobnicate:: arg\n\n   content\n") == "`.. frobnicate:: arg`\n\ncontent\n"


def test_a_toctree():
    read = read_from({"usage.rst": "Usage\n=====\n\nBody.\n"})
    text = ".. toctree::\n   :caption: Contents\n\n   usage\n   api\n"
    assert markdown_of(text, path="index.rst", read=read) == "**Contents**\n\n- [Usage](usage.rst)\n- [api](api.rst)\n"


def test_a_hidden_toctree_shows_nothing():
    assert markdown_of(".. toctree::\n   :hidden:\n\n   usage\n", path="index.rst") == ""


def test_a_glob_toctree_shows_the_patterns_as_text():
    assert markdown_of(".. toctree::\n   :glob:\n\n   *.rst\n", path="index.rst") == "\\*.rst\n"


def test_include_reads_through_read():
    read = read_from({"docs/part.rst": "Included text.\n"})
    assert markdown_of(".. include:: part.rst\n", path="docs/index.rst", read=read) == "Included text.\n"
    assert read.calls == ["docs/part.rst"]


def test_include_of_itself_is_not_read():
    read = read_from({"a.rst": "x\n"})
    assert markdown_of(".. include:: a.rst\n", path="a.rst", read=read) == "`.. include:: a.rst`\n"
    assert read.calls == []


def test_include_out_of_the_project_is_not_asked_of_read():
    read = read_from({})
    assert markdown_of(".. include:: ../../etc/passwd\n", path="index.rst", read=read) == "`.. include:: ../../etc/passwd`\n"
    assert read.calls == []


def test_include_goes_at_most_five_deep():
    files = {f"f{at}.rst": f"Level {at}\n\n.. include:: f{at + 1}.rst\n" for at in range(1, 6)}
    files["f6.rst"] = "Level 6\n"
    read = read_from(files)
    out = markdown_of(".. include:: f1.rst\n", path="f0.rst", read=read)
    assert "Level 5" in out
    assert "Level 6" not in out
    assert "f6.rst" not in read.calls


def test_literalinclude():
    read = read_from({"docs/code.py": "a = 1\nb = 2\nc = 3\n"})
    text = ".. literalinclude:: code.py\n   :language: python\n   :lines: 1,3\n"
    assert markdown_of(text, path="docs/index.rst", read=read) == "```python\na = 1\nc = 3\n```\n"
    text = ".. literalinclude:: code.py\n   :start-after: a = 1\n   :end-before: c = 3\n"
    assert markdown_of(text, path="docs/index.rst", read=read) == "```\nb = 2\n```\n"


def test_include_and_raw_never_read_the_disk(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET\n")
    text = f".. include:: {secret}\n\n.. raw:: html\n   :file: {secret}\n\n   <b>x</b>\n"
    out = markdown_of(text, path="page.rst", read=lambda p: None)
    assert "TOP SECRET" not in out
    assert "<b>x</b>" not in out


def test_highlight_sets_the_language_of_the_blocks_after_it():
    text = ".. highlight:: python\n\nCode::\n\n    x = 1\n"
    assert markdown_of(text) == "\n\nCode:\n\n```python\nx = 1\n```\n"


def test_only_shows_its_content():
    assert markdown_of(".. only:: html\n\n   shown\n") == "shown\n"


def test_a_rubric_is_bold():
    assert markdown_of(".. rubric:: Title\n") == "**Title**\n"


def test_autodoc_directives_are_one_line():
    assert markdown_of(".. autoclass:: speasy.X\n") == "*autoclass* `speasy.X`\n"
    assert markdown_of(".. currentmodule:: speasy\n") == "*currentmodule* `speasy`\n"


def test_a_signature_directive():
    assert markdown_of(".. py:function:: foo(x)\n\n   Does foo.\n") == "**`foo(x)`**\n\nDoes foo.\n"


def test_a_card_is_its_content_under_a_bold_title():
    assert markdown_of(".. card:: Title\n\n   text\n") == "**Title**\n\ntext\n"


def test_the_options_of_a_directive_are_not_its_title():
    cards = ".. grid:: 1 2\n   :gutter: 3\n\n   .. grid-item-card:: Read\n      :link: user/a\n      :link-type: doc\n\n      text\n"
    assert markdown_of(cards, path="docs/index.rst") == "[**Read**](user/a.rst)\n\ntext\n"
    assert markdown_of(".. card:: Web\n   :link: https://example.com\n") == "[**Web**](https://example.com)\n"
    assert markdown_of(".. some-extension:: x\n   :any: option\n\n   text\n") == "`.. some-extension:: x`\n\ntext\n"
    assert markdown_of(".. code-block:: c\n   :dedent: 2\n\n   int x;\n") == "```c\nint x;\n```\n"


def test_contents_is_left_out():
    assert markdown_of(".. contents::\n\nTitle\n=====\n") == "\n\n# Title\n"


def test_blocks_keep_their_source_lines():
    text = (
        "Title\n=====\n\nFirst paragraph.\n\n- item one\n- item two\n\n"
        ".. code-block:: python\n\n   x = 1\n\n.. note:: Note title.\n\n   Note body.\n\nLast paragraph.\n"
    )
    lines = markdown_of(text).split("\n")
    for source, output, expected in [
        (1, 1, "# Title"),
        (4, 4, "First paragraph."),
        (6, 6, "- item one"),
        (9, 9, "```python"),
        (13, 13, "> [!NOTE]"),
        (17, 18, "Last paragraph."),
    ]:
        assert lines[output - 1] == expected, f"source line {source} should come out at line {output}"


@pytest.mark.parametrize(
    "text",
    [
        "Some *unfinished markup\n",
        "a\x00b\x00c\n",
        ".. unknown::\n\n:unknown:`x`\n\n.. another::\n",
        "``unclosed literal\n",
        "[bad](link\n",
        ".. include::\n",
    ],
)
def test_hostile_texts_never_raise(text):
    assert isinstance(markdown_of(text), str)


def test_names_that_stand_for_one_another_do_not_multiply():
    text = "".join(f".. |a{at}| replace:: {f'|a{at + 1}| ' * 3}\n" for at in range(30)) + ".. |a30| replace:: x\n\n|a0|\n"
    assert markdown_of(text).startswith("```\n.. |a0| replace::")
    assert markdown_of(".. |a| replace:: |b|\n.. |b| replace:: |a|\n\n|a| and |B|\n")
    assert markdown_of(".. |v| replace:: 1.2\n\n" + "|V| " * 900).count("1.2") == 900


def test_what_an_included_file_names_and_nobody_defines_is_shown():
    read = read_from({"b.rst": ".. frob:: x\n\n   Some :nit:`words`.\n"})
    assert markdown_of(".. include:: b.rst\n", path="a.rst", read=read) == "`.. frob:: x`\n\nSome words.\n"


def test_files_that_include_one_another_do_not_multiply():
    asked = []

    def read(path):
        asked.append(path)
        return "".join(f".. include:: {name}.rst\n" for name in "abcdefgh") * 5

    markdown_of(".. include:: a.rst\n", path="x.rst", read=read)
    assert len(asked) <= 100


def test_what_a_page_defines_is_forgotten_after_it():
    from docutils.parsers.rst import directives, roles

    markdown_of(":mine:`x`")  # docutils keeps its own ones, once asked for
    before = dict(directives._directives), dict(roles._roles)
    markdown_of(".. role:: mine(strong)\n\n.. other:: x\n\n:mine:`x`\n")
    assert (directives._directives, roles._roles) == before
    assert markdown_of(":mine:`x`\n") == "x\n"


def test_what_goes_in_a_page_is_bounded_however_it_gets_there():
    big = "word " * 200 + "\n"
    read = read_from({"big.txt": big * 1500, "wide.rst": ":a" * 100_000})  # 1.5 MB
    twice = markdown_of(".. literalinclude:: big.txt\n\n.. literalinclude:: big.txt\n", path="a.rst", read=read)
    assert twice.endswith("`.. literalinclude:: big.txt`\n") and len(twice) < 2_000_000
    assert markdown_of(".. include:: wide.rst\n", path="a.rst", read=read) == "`.. include:: wide.rst`\n"
    words = ".. |a| replace:: " + "word " * 1800 + "\n\n"
    assert markdown_of(words + "|a| " * 1000).startswith("```\n.. |a| replace::")
    picture = ".. |a| image:: " + "a" * 9000 + ".png\n\n"
    assert markdown_of(picture + "|a| " * 1000).startswith("```\n.. |a| image::")


def test_no_file_is_read_once_the_page_is_full():
    big = ("x" * 999 + "\n") * 1999  # all but a thousand of the characters a page may take
    read = read_from({"a.rst": big, "b.rst": "y" * 1000 + "\n", "c.rst": "c\n"})
    ctx = Context("page.rst", read, lambda _words: None)
    assert ctx.taken("a.rst") == big
    assert ctx.taken("b.rst") is None
    assert ctx.taken("c.rst") is None
    assert read.calls == ["a.rst", "b.rst"]


def test_the_lines_asked_for_come_once_and_in_their_order():
    read = read_from({"a.py": "one\ntwo\nthree\nfour\n", "part.rst": "zero\n\none\n\ntwo\n"})
    asked = ".. literalinclude:: a.py\n   :lines: {}\n"
    lines = {spec: markdown_of(asked.format(spec), path="x.rst", read=read).split("\n")[1:-2] for spec in ("2-3,1", "1-3,2-3,1", "3-", "9", "3-1,0")}
    assert lines == {"2-3,1": ["one", "two", "three"], "1-3,2-3,1": ["one", "two", "three"], "3-": ["three", "four", ""], "9": [""], "3-1,0": ["one"]}
    assert markdown_of(".. include:: part.rst\n   :start-line: 2\n   :end-line: 3\n", path="x.rst", read=read) == "one\n"
    assert markdown_of(".. include:: part.rst\n   :start-after: zero\n   :end-before: two\n", path="x.rst", read=read) == "one\n"


def test_a_page_made_to_be_slow_is_shown_as_text(monkeypatch):
    from candide.core import rst_directives

    with monkeypatch.context() as quick:
        quick.setattr(rst_directives, "_MOST_SECONDS", 0.2)
        begun = time.perf_counter()
        assert markdown_of((":a" * 2000 + "\n\n") * 200).startswith("```\n:a:a")
        assert time.perf_counter() - begun < 5
    assert markdown_of("*one*\n" * 3000).startswith("\\*one\\*\n")  # one paragraph


def test_a_line_docutils_refuses_is_shown_as_text():
    assert markdown_of("a " * 6000).startswith("```\na a")


def test_five_thousand_nested_quotes_never_raise():
    lines = []
    for at in range(5000):
        lines += [" " * at + "x", ""]
    assert isinstance(markdown_of("\n".join(lines)), str)


def test_five_thousand_list_items_never_raise():
    assert isinstance(markdown_of("- x\n" * 5000), str)


def test_a_failure_returns_the_text_in_a_fence(monkeypatch):
    from candide.core import rst_writer

    monkeypatch.setattr(rst_writer, "write", lambda *args: 1 / 0)
    assert markdown_of("hello") == "```\nhello\n```\n"


def test_without_docutils_the_text_comes_back_in_a_fence(monkeypatch):
    monkeypatch.setitem(sys.modules, "docutils", None)
    monkeypatch.setitem(sys.modules, "docutils.core", None)
    assert markdown_of("hello") == "```\nhello\n```\n"
