"""Edit > Document the Function: what is written, for each way of documenting and each language."""

import ast
import re

import pytest

from candide.core.docstrings import blank_for, style_of
from candide.core.python_source import CannotChange


def _written(text, line, language="python", style="numpy"):
    """The text with the snippet in it, its places as `<words>`."""
    (row, byte), snippet = blank_for(text, line, language, style)
    lines = text.split("\n")
    margin = lines[row].encode()[:byte].decode()
    assert not margin.strip()
    assert [int(n) for n in re.findall(r"\$\{(\d+):", snippet)] == list(range(1, snippet.count("${") + 1))
    plain = re.sub(r"\\([\\$}])", r"\1", re.sub(r"\$\{\d+:([^}]*)\}", r"<\1>", snippet))
    put = plain.split("\n")
    lines[row : row + 1] = [f"{margin}{each}" if each else "" for each in put[:-1]] + [margin + put[-1] + lines[row][len(margin) :]]
    return "\n".join(lines)


AREA = '''\
import math

class Shape:
    @property
    def area(self, side: int, scale: "float" = 1.0, *more, name=None, **rest) -> dict[str, int]:
        # careful
        if side < 0:
            raise ValueError("no")
        def inner():
            raise KeyError
        return {}
'''


def test_numpys_way():
    after = _written(AREA, 7)
    assert after.split("\n")[5:30] == '''\
        """<What it does.>

        Parameters
        ----------
        side : int
            <...>
        scale : float, optional
            <...>
        *more
            <...>
        name : optional
            <...>
        **rest
            <...>

        Returns
        -------
        dict[str, int]
            <...>

        Raises
        ------
        ValueError
            <...>
        """'''.split("\n")
    assert after.split("\n")[30].strip() == "# careful"
    ast.parse(after)


def test_googles_way():
    assert _written(AREA, 4, style="google").split("\n")[5:21] == '''\
        """<What it does.>

        Args:
            side (int): <...>
            scale (float, optional): <...>
            *more: <...>
            name (optional): <...>
            **rest: <...>

        Returns:
            dict[str, int]: <...>

        Raises:
            ValueError: <...>
        """
        # careful'''.split("\n")


def test_sphinxs_way():
    after = _written("def f(a, *b):\n    yield a\n", 0, style="sphinx")
    assert after == 'def f(a, *b):\n    """<What it does.>\n\n    :param a: <...>\n    :param \\\\*b: <...>\n    :yields: <...>\n    """\n    yield a\n'


@pytest.mark.parametrize(("code", "kind"), [
    ("def f() -> None:\n    return None", None), ("def f():\n    return", None), ("def f():\n    return 1", "<type>"),
    ("def f() -> int: \n    raise NotImplementedError", "int"), ("def f():\n    def g():\n        return 1\n    g()", None),
    ("def f() -> Iterator[tuple[int, str]]:\n    yield 1, ''", "tuple[int, str]"), ("async def f():\n    return await g()", "<type>"),
    ("def f() -> NoReturn:\n    exit()", None), ("def f() -> Literal['}$']:\n    ...", "Literal['}$']"),
])
def test_what_a_function_gives(code, kind):
    lines = _written(code, 0).split("\n")
    title = next((at for at, line in enumerate(lines) if line.strip() in ("Returns", "Yields")), None)
    assert (lines[title + 2].strip() if title is not None else None) == kind
    assert (kind is not None or '"""<What it does.>"""' in "\n".join(lines))


def test_a_class_and_what_has_no_room():
    assert _written("class A:\n    x = 1\n", 1) == 'class A:\n    """<What it is.>"""\n    x = 1\n'
    assert _written("class A:\n    @cached\n    def f(self): \n        pass\n", 0).startswith('class A:\n    """<What it is.>"""\n    @cached\n')
    for text, line, why in [
        ("def f(): return 1", 0, "lines of its own"), ('def f():\n    "It."', 1, "documented already"), ("x = 1", 0, "in a function"), ("def f(:\n", 0, "cannot read"),
    ]:
        with pytest.raises(CannotChange, match=why):
            blank_for(text, line, "python")


def test_the_way_of_the_file_else_of_its_neighbours():
    numpy, google, sphinx = '"""\n    Returns\n    -------\n"""', '"""\n    Args:\n        a: b\n"""', '"""\n    :param a: b\n    :return: c\n"""'
    assert [style_of([each]) for each in (numpy, google, sphinx)] == ["numpy", "google", "sphinx"]
    assert style_of(["x = 1", google, numpy]) == "google" and style_of([]) == "numpy"


@pytest.mark.parametrize(("language", "code", "line", "names", "gives"), [
    ("cpp", "int area(int side, const std::vector<int>& v = {1, 2}, unsigned) const {", 0, ["side", "v"], True),
    ("cpp", "template <typename T, typename U = int>\nstd::map<T, U> made(void (*call)(int, T), U* rest[3]);", 1, ["call", "rest"], True),
    ("cpp", "void go(\n    int a,\n    std::function<int(int)> b)\n{", 2, ["a", "b"], False),
    ("cpp", "Shape::Shape(int side) : side_(side) {}", 0, ["side"], False),
    ("cpp", "    explicit Shape(int side);", 0, ["side"], False),
    ("cpp", "auto f(int a) -> void {", 0, ["a"], False),
    ("cpp", "    bool operator==(const Shape& other) const = default;", 0, ["other"], True),
    ("c", "static unsigned long\narea(struct shape *s, int);", 1, ["s"], True),
    ("c", "int main(void) {", 0, [], True),
    ("typescript", "export async function f<T>(a: Map<string, T>, b = 2, { c }: Opts, ...rest: T[]): Promise<void> {", 0, ["a", "b", "options3", "rest"], False),
    ("typescript", "const f = (a: number): number => a * 2", 0, ["a"], True),
    ("javascript", "  area(side) {\n    return side\n  }", 0, ["side"], True),
    ("javascript", "function f(a) {\n  return\n}", 0, ["a"], False),
])
def test_what_is_above_a_function(language, code, line, names, gives):
    after = _written(code, line, language)
    assert after.endswith(code) and after.lstrip().startswith("/**")
    assert re.findall(r"@param (?:\{\*\} )?(\w+) <...>", after) == names
    assert ("@return" in after) is gives


@pytest.mark.parametrize(("language", "code", "wanted"), [
    ("cpp", "class Shape {", "/** <What it is.> */\nclass Shape {"),
    ("cpp", "/// One.\nint a();\nint b(int c);", "/// One.\nint a();\n/// <What it does.>\n/// @param c <...>\n/// @return <...>\nint b(int c);"),
    ("cpp", "/** \\param x */\nint a(int x);\nvoid b(int c);", "/** \\param x */\nint a(int x);\n/**\n * <What it does.>\n * \\param c <...>\n */\nvoid b(int c);"),
    ("rust", "#[test]\npub fn area(side: i32) -> i32 {", "/// <What it does.>\n#[test]\npub fn area(side: i32) -> i32 {"),
    ("go", "func (s *Shape) Area(side int) int {", "// Area <does...>\nfunc (s *Shape) Area(side int) int {"),
])
def test_each_languages_way(language, code, wanted):
    assert _written(code, code.count("\n"), language) == wanted


def test_the_line_before_or_after_a_header_is_not_it():
    code = "}\n\nint f(int a)\n{\n"
    for line in (0, 1, 3):
        with pytest.raises(CannotChange):
            blank_for(code, line, "cpp")


@pytest.mark.parametrize(("language", "code"), [
    ("cpp", "    area(3);"), ("cpp", "    if (x) {"), ("cpp", "    return area(3);"), ("cpp", "int x = 3;"), ("cpp", "    list.push(3);"), ("cpp", "int f(int a);\n\n"), ("cpp", "}"), ("cpp", "int x = area(3);"), ("cpp", "/** It. */\nint a(int x);"),
    ("cpp", "    for (int i = 0; i < 3; ++i) {"), ("javascript", "  if (a) {"), ("go", "// It.\nfunc f() {"), ("rust", "let x = 3;"), ("fortran", "subroutine a"),
])
def test_what_is_no_header_is_refused(language, code):
    with pytest.raises(CannotChange):
        blank_for(code, code.count("\n"), language)
