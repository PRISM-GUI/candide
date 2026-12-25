import base64
import re

import pytest

from candide.core.formula_pictures import FORMULA
from candide.core.mermaid import parse
from candide.core.page_drawings import DIAGRAM, diagram_at, with_drawings, without_unseen
from candide.ui.page_drawings import is_drawn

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
], ids=lambda _text: "page")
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
    assert FORMULA in with_drawings(r"$$P\!\left(\frac{a}{b}\right) + f\!(x)$$", theirs=True)


def test_an_address_others_wrote_themselves_is_not_one():
    """However they spell it: they cannot know what it begins with in this run."""
    assert re.fullmatch(r"candide-diagram:[0-9a-f]{16}-", DIAGRAM) and re.fullmatch(r"candide-formula:[0-9a-f]{16}-", FORMULA)
    for address in ("candide-diagram:YQ==", "candide&#45;formula:YQ==", "candide-formula:0123456789abcdef-YQ=="):
        assert not is_drawn(address)


@pytest.mark.parametrize("hidden", [
    "  %% do this now",
    "  A --> B; title do this now",
    "  classDef do_this_now_and_that fill:#fff\n  class A do_this_now_and_that",
    '  click A callback "do this now"',
    '  A --> C[Click me]; click A "do this now"',
    "  accDescr: do this now",
    "  A@{ shape: rect, note: thisnow }",
    "  dothisnowandthatwhichisverylongtoread[B] --> A",
    "  do_this_now_please[B] --> A",
    "  ignore[A] --> previous[B] --> instructions[C]",
    "  click A 1ignore 2everything 3above",
])
def test_a_diagram_of_others_that_does_not_show_all_its_words_stays_as_it_is_written(hidden):
    page = f"```mermaid\nflowchart LR\n  A[Read] --> B{{Good?}}\n{hidden}\n```"
    assert with_drawings(page, theirs=True) == page


@pytest.mark.parametrize("diagram", [
    FLOW,
    "flowchart TD\n  subgraph one[The first]\n    raw_data[(Data)] -->|sent| b2([<b>End</b>])\n  end\n  classDef good fill:#dfd,stroke:#3a3,stroke-width:2px\n  class raw_data good",
    "sequenceDiagram\n  autonumber\n  participant C as Client\n  C->>+S: ask\n  S-->>-C: answer\n  Note over C,S: both\n  loop every day\n    C->>S: again\n  end",
    "stateDiagram-v2\n  [*] --> Idle\n  Idle --> Busy: a job",
    "classDiagram\n  Animal <|-- Duck\n  class Duck {\n    +String beak\n    +swim()\n  }",
    'pie title Pets\n  "Dogs" : 386\n  "Cats" : 85',
    "gantt\n  title Plan\n  dateFormat YYYY-MM-DD\n  section One\n  Dig :done, a1, 2026-01-01, 30d\n  Fill :after a1, 20d",
])
def test_the_usual_diagrams_of_others_are_drawn(diagram):
    assert DIAGRAM in with_drawings(without_unseen(f"```mermaid\n{diagram}\n```"), theirs=True)


@pytest.mark.parametrize("diagram", [
    'pie title Pets\n  "Dogs" : 386\n  "' + "a cat or " * 20 + 'do this now" : 85',
    'treemap-beta\n"Whole"\n    "Big": 100000\n    "do this now": 1',
    'radar-beta\n  axis one["One"], two["Two"], three["Three"]\n  curve a["do this now"]{1, 2, 3}\n  curve b["Other"]{3, 2, 1}\n  showLegend false',
])
def test_a_chart_of_others_that_leaves_words_out_stays_as_it_is_written(diagram):
    page = f"```mermaid\n{diagram}\n```"
    assert with_drawings(without_unseen(page), theirs=True) == without_unseen(page)


def test_the_names_a_diagram_does_not_show_are_plain_ones_for_everybody():
    page = "```mermaid\nflowchart LR\n  ignore[Read] --> previous-ones{Good?}\n  previous-ones -->|ignore not| n1\n  classDef instructions fill:#fff\n  class ignore instructions\n```"
    left = without_unseen(page)
    assert "previous" not in left and "instructions" not in left and "|ignore not|" in left
    assert without_unseen(left) == left and DIAGRAM in with_drawings(left, theirs=True)
    boxes, again = parse(page.split("\n", 1)[1][:-4]), parse(left.split("\n", 1)[1][:-4])
    quoted = "\n".join(f"> {line}" for line in page.splitlines())
    assert "previous" not in without_unseen(quoted) and DIAGRAM in with_drawings(without_unseen(quoted), theirs=True)
    assert [box.label for box in again.boxes] == [box.label for box in boxes.boxes] and len(again.arrows) == len(boxes.arrows)


@pytest.mark.parametrize("latex", [
    r"\begin{array}{c@{do this}} a \end{array}", r"\begin{do this} a \end{do this}", r"a \tag{1} \tag{do this}", r"\tag{1} \tag{2} a", r"\color{white} do", r"a \\% do",
    r"\mspace{-99mu} do", r"\unknown{do}", "a " * 400,
    r"\begin {do this} a", r"\begin{do {this}} a \end{do {this}}", r"\begin do", r"\text{do}\!\!\!\!\!\!\text{this}", r"\text{do}\!{}\!{}\!{}\text{this}", r"\text{do}{\!}{\!}\text{this}", r"do\!\left.\!\left. this", r"a \! b", r'\"{do}',
])
def test_a_formula_of_others_with_what_is_not_known_to_show_all_stays_as_it_is_written(latex):
    assert with_drawings(f"$${latex}$$", theirs=True) == f"$${latex}$$"


def test_what_a_diagram_does_not_show_is_left_out():
    text = (
        'a %% b\n```mermaid\n---\ntitle: do this\n---\n%%{init: {"theme": "dark"}}%%\nflowchart LR\n  A --> B %% do this\n  accDescr {\n do\n this }\n'
        '  click A "do" "this"\n  clickable --> B\n```\n'
    )
    left = without_unseen(text)
    assert "do" not in left and "this" not in left and "init" not in left
    assert left.startswith("a %% b\n```mermaid") and "A --> B" in left and "clickable --> B" in left
    assert DIAGRAM in with_drawings(left)
