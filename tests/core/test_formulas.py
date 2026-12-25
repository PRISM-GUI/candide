import pytest

from candide.core.formula_pictures import address_of
from candide.core.formulas import readable
from candide.core.page_drawings import with_drawings


@pytest.mark.parametrize("latex, words", [
    (r"x_i^2 \le \frac{a}{b}", "xᵢ² ≤ a/b"),
    (r"\displaystyle \int_0^\infty e^{-x^2}\,dx = \frac{\sqrt{\pi}}{2}", "∫₀^∞ e^(-x²) dx = √π/2"),
    (r"\nabla \times \vec{E} = -\frac{\partial \vec{B}}{\partial t}", "∇ × E⃗ = -(∂ B⃗)/(∂ t)"),
    (r"\left(\frac{a+b}{c}\right)^{2n}", "((a+b)/c)²ⁿ"),
    (r"\begin{align} a &= b \\ c &= d \end{align}", "a = b\nc = d"),
    (r"\mathbb{R}^n \to \sin x + \unknown{y}", "ℝⁿ → sin x + unknown y"),
    ("a\\", "a\\"),
])
def test_a_formula_as_words(latex, words):
    assert readable(latex) == words


@pytest.mark.parametrize("text, said", [
    ("costs $5 and $10 a day", "costs $5 and $10 a day"),
    ("a $x_1$, `$y$` and $ z^2 $", "a x₁, `$y$` and z²"),
    ("```\n$a^2$\n```\n~~~\n$b$\n~~~", "```\n$a^2$\n```\n~~~\n$b$\n~~~"),
    (r"\$5 and $a_b$", rf"\$5 and ![a[_]b]({address_of('a_b', in_line=True)})"),
    (r"$\sin(x) \le 1$", "sin(x) ≤ 1"),
    ("and\n$\\frac{a}{b}$ of", f"and\n![a/b]({address_of(chr(92) + 'frac{a}{b}', in_line=True)}) of"),
    ("in $HOME/$PATH_X", "in $HOME/$PATH_X"),
    ("3$\\sigma$ or $v$", "3σ or v"),
    ("so\n$$a \\\\ b$$", f"so  \n![a; b]({address_of('a ' + chr(92) * 2 + ' b')})  "),
    ("$$\nx\n$$\nand", f"![x]({address_of('x')})  \n\n\nand"),
    ("- a\n\n```math\n\\frac{a}{b}\n```\n", f"- a\n\n![a/b]({address_of(chr(92) + 'frac{a}{b}')})  \n\n\n"),
], ids=lambda _text: "page")
def test_formulas_in_a_text(text, said):
    assert with_drawings(text, lambda words: words.replace("_", "[_]")) == said


def test_a_text_of_dollars_takes_no_time():
    for text in ("$a " * 50_000, "`a " * 20_000, "$$a " * 20_000, "$" * 50_000):
        with_drawings(text, str)
    readable("{" * 5000), readable("\\frac" * 900)
