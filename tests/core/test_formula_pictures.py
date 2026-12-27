import io

import pytest

from candide.core.formula_pictures import address_of, draw_formula
from candide.core.page_pictures import size_of

Image = pytest.importorskip("PIL.Image")


def _colours(data):
    picture = Image.open(io.BytesIO(data)).convert("RGBA")
    data = picture.tobytes()
    return {tuple(data[at:at + 3]) for at in range(0, len(data), 4) if data[at + 3] == 255}


@pytest.mark.parametrize("latex", [
    r"\frac{\partial \mathbf{B}}{\partial t} = \nabla \times (\mathbf{v}\times\mathbf{B})",
    r"\begin{equation} E = mc^2 \tag{3} \label{e} \end{equation}",
    r"\begin{eqnarray} a &=& b \\ c &=& d \nonumber \end{eqnarray}",
    r"\begin{align} a &= b \\ c &= d \end{align}",
    r"R = \begin{pmatrix} \cos\theta & -\sin\theta \\ \sin\theta & \cos\theta \end{pmatrix}",
    r"\bm{x} + \overline{v}",
])  # fmt: skip
@pytest.mark.parametrize("light", [True, False])
def test_a_formula_is_drawn_in_the_windows_ink(latex, light):
    data, scale, depth = draw_formula(address_of(latex), light)
    width, height = size_of(data)
    assert 20 < width / scale < 400 and 10 < height / scale < 100 and depth is None
    assert _colours(data) == {(0x24, 0x29, 0x2F) if light else (0xD6, 0xDA, 0xEA)}


def test_a_formula_among_words_says_where_its_line_is():
    def drawn(latex):
        data, scale, depth = draw_formula(address_of(latex, in_line=True), True)
        return size_of(data)[1] / scale, depth

    (x, x_depth), (y, y_depth), (half, half_depth) = drawn("x"), drawn("y"), drawn(r"\frac{1}{2}")
    assert 0 <= x_depth < 2 < y_depth < 6 < half_depth < half / 2 and x < y < half < 32


def _nested(begin, end, times):
    return begin * times + "x" + end * times


@pytest.mark.parametrize("latex", [
    r"\frac{a", r"\hspace{99999em} x", "x" * 5000, "{" * 2000, r"\begin{matrix}" + r"\\" * 1400 + r"\end{matrix}", "",
    _nested(r"\left(\begin{array}{c}", r"\end{array}\right)", 8), _nested(r"\begin{cases}", r"\end{cases}", 9),
    _nested(r"\left(", r"\right)", 14), _nested(r"\frac{1}{", "}", 30), _nested(r"\begin{matrix}", r"\end{matrix}", 100),
    r"\newcommand{\a}{xxxxxxxxxx}\newcommand{\b}{\a\a\a\a\a\a\a\a\a\a}\b", r"\def\a{x}\a", r"\def_\a{x}\a",
    r"\newenvironment{a}{x}{x}\begin{a}\end{a}", r"\DeclareMathOperator{\a}{x}\a",
])  # fmt: skip
@pytest.mark.timeout(20)
def test_what_cannot_be_drawn_is_said_and_never_a_large_picture(latex):
    with pytest.raises(ValueError):
        draw_formula(address_of(latex), True)


def test_an_address_that_holds_no_formula():
    with pytest.raises(ValueError):
        draw_formula("candide-formula:%%", True)


@pytest.mark.parametrize("latex", [r"\left(\sum_k q\right)", r"\left[\prod^n q\right]", r"\eta\left[a - w\Big(n - \sum_k q_k \boldsymbol{\Gamma}_k\Big)\right]"])
def test_the_brackets_around_a_sum_with_one_bound_are_as_tall_as_it(latex):
    picture, scale, _depth = draw_formula(address_of(latex), True)
    assert 25 < size_of(picture)[1] / scale < 80


def test_the_room_asked_after_a_line_is_not_written_out():
    asked, plain = (draw_formula(address_of(rf"\begin{{aligned}} a &= 1 \\{room} b &= 2 \\ [c] &= 3 \end{{aligned}}"), True) for room in ("[4pt]", ""))
    assert asked == plain
