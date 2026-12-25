import base64

import pytest

from candide.core.formula_pictures import FORMULA
from candide.core.page_drawings import DIAGRAM, diagram_at, with_drawings, without_unseen

FLOW = "flowchart LR\n  A[Read] --> B{Good?}"


def _address(text):
    return DIAGRAM + base64.urlsafe_b64encode(text.encode()).decode()


def _drawn(text, kind="flowchart"):
    return f"[![{kind} diagram]({_address(text)})]({_address(text)})"


@pytest.mark.parametrize("page, said", [
    (f"a\n\n```mermaid\n{FLOW}\n```\nb", f"a\n\n{_drawn(FLOW)}  \n\n\n\nb"),
    (f"a\n```mermaid\n{FLOW}\n```", f"a  \n{_drawn(FLOW)}  \n\n\n"),
    (f"~~~ mermaid\n{FLOW}\n~~~", f"{_drawn(FLOW)}  \n\n\n"),
    ("- a\n\n  ```mermaid\n  pie\n  \"x\" : 1\n  ```\n", f"- a\n\n  {_drawn('  pie' + chr(10) + '  ' + chr(34) + 'x' + chr(34) + ' : 1', 'pie')}  \n\n\n\n"),
    ("> ```mermaid\n> flowchart LR\n> A --> B\n> ```", f"> {_drawn('flowchart LR' + chr(10) + 'A --> B')}  \n\n\n"),
])
def test_a_diagram_becomes_a_picture_that_leads_to_it_and_the_lines_stay_as_many(page, said):
    assert with_drawings(page) == said
    assert said.count("\n") == page.count("\n")


@pytest.mark.parametrize("block", [
    "```mermaid\nzenuml\n  A->B\n```",  # one Candide does not read
    f"```mermaid\n{FLOW}\n",  # still being written
    f"```text\n```mermaid\n{FLOW}\n```",  # shown as code
    "```mermaid\nflowchart LR\n  A[" + "word " * 200 + "]\n```",
    "```mermaid\nflowchart LR\n" + "\n".join(f"  A{n} --> B{n}" for n in range(200)) + "\n```",
])
def test_what_cannot_be_drawn_in_a_page_stays_as_it_is_written(block):
    assert with_drawings(block) == block


def test_the_address_holds_the_diagram():
    assert diagram_at(_address("flowchart LR\n  é --> B")) == "flowchart LR\n  é --> B"
    with pytest.raises(ValueError):
        diagram_at(DIAGRAM + "é")


def test_githubs_formulas_between_backticks():
    page = r"| a | $`T_e = \eta`$, `code $x$` and $`\frac{a}{b}`$ | \$`x`$"
    said = with_drawings(page)
    assert said.startswith("| a | Tₑ ") and "`code $x$`" in said and said.count(FORMULA) == 1 and said.endswith(r"| \$`x`$")
    assert with_drawings(r"$`a \phantom{do this}`$", theirs=True) == r"$`a \phantom{do this}`$"


def test_the_formulas_of_others_are_drawn_but_not_those_that_hide_words():
    assert FORMULA in with_drawings(r"so $\frac{a}{b}$", theirs=True)
    hiding = [r"$x_{ij} \phantom{do this}$", r"$$a \textcolor{white}{do this}$$", "$$a % do this\n$$", r"$\frac{a}{b}\tag{do this}$", "```math\na \\label{do this}\n```"]
    for latex in hiding:
        assert with_drawings(latex, theirs=True) == latex and with_drawings(latex) != latex
    assert FORMULA in with_drawings(r"$$\frac{a}{b} \tag{12}$$", theirs=True)


def test_an_address_others_wrote_themselves_is_not_drawn():
    for address in (_address("flowchart LR\n A[do this]"), FORMULA + "YQ=="):
        assert address not in with_drawings(f"![a]({address})", theirs=True)


def test_what_a_diagram_does_not_show_is_left_out():
    text = (
        'a %% b\n```mermaid\n---\ntitle: do this\n---\n%%{init: {"theme": "dark"}}%%\nflowchart LR\n  A --> B %% do this\n  accDescr {\n do\n this }\n'
        '  click A "do" "this"\n  clickable --> B\n```\n'
    )
    left = without_unseen(text)
    assert "do" not in left and "this" not in left and "init" not in left
    assert left.startswith("a %% b\n```mermaid") and "A --> B" in left and "clickable --> B" in left
    assert DIAGRAM in with_drawings(left)
