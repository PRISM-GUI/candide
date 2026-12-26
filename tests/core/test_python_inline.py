import pytest

from candide.core.python_inline import inline_variable
from candide.core.python_source import CannotChange


def _inlined(source: str):
    """`|` is the caret."""
    at = source.index("|")
    text = source.replace("|", "")
    line = source[:at].count("\n")
    change = inline_variable(text, (line, len(source[:at].rpartition("\n")[2].encode())))
    return change, change.applied(text)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("va|lue = a + b\nprint(value)\n", "print(a + b)\n"),
        ("value = a + b\nprint(|value * 2)\n", "print((a + b) * 2)\n"),
        ("value| = a * b\nprint(value + value)\n", "print(a * b + a * b)\n"),
        ("def f(é):\n    v| = é.x\n    'é'; return v.y\n", "def f(é):\n    'é'; return é.x.y\n"),
        ("n| = 1\nprint(n.real)\n", "print((1).real)\n"),
        ("t| = 1, 2\nprint(t)\nfor x in t: pass\n", "print((1, 2))\nfor x in 1, 2: pass\n"),
        ("v| = (\n    a +\n    b\n)\nprint(v)\n", "print(a +\n    b)\n"),
        ("v|: int = a if b else c\nw = v if v else 0\n", "w = (a if b else c) if (a if b else c) else 0\n"),
        ("def f(a):\n    v| = a + 1  # why\n    return v\n", "def f(a):\n    # why\n    return a + 1\n"),
        ("v| = a\nprint(f'{v}', [v for v in b])\n", "print(f'{a}', [v for v in b])\n"),
        ("def f():\n    x = 1\n    y| = x\n    x = y + 1\n    return x\n", "def f():\n    x = 1\n    x = x + 1\n    return x\n"),
        ("v| = d.e\n@v\ndef f(a=v): pass\n", "@d.e\ndef f(a=d.e): pass\n"),
        ("v| = a if b else c\nprint([x for x in v])\nprint(v, -v)\n", "print([x for x in (a if b else c)])\nprint(a if b else c, -(a if b else c))\n"),
        ("if a:\n    v| = g()\n    print(v)\n", "if a:\n    print(g())\n"),
    ],
)
def test_its_value_goes_where_it_was_read(before, after):
    assert _inlined(before)[1] == after


@pytest.mark.parametrize(
    ("source", "why"),
    [
        ("def f(a|): return a\n", "parameter"),
        ("v| = 1\nv = 2\nprint(v)\n", "more than one"),
        ("v| = 1\nv += 2\nprint(v)\n", "more than one"),
        ("for v| in a: print(v)\n", "="),
        ("a, b| = c\nprint(b)\n", "="),
        ("v| = 1\n", "read"),
        ("if a:\n    v| = 1\nprint(v)\n", "every way"),
        ("while a:\n    print(v)\n    v| = 1\n", "every way"),
        ("def f(a):\n    v| = a\n    a = 2\n    return v\n", "a changes"),
        ("def f(a):\n    v| = a\n    return lambda: v\n", "later"),
        ("def f(a):\n    v| = a\n    def g(): return v\n    return g\n", "later"),
        ("v| = b\nprint([v for b in c])\n", "b is another"),
        ("v| = a['x']\nprint(f'{v}')\n", "f-string"),
        ("class A:\n    v| = 1\n    w = v\n", "class"),
        ("v| = 1; print(v)\n", "line of its own"),
        ("print(1|)\n", "name"),
        ("def f():\n    global v\n    v| = 1\n    print(v)\n", "global"),
    ],
)
def test_why_it_cannot(source, why):
    with pytest.raises(CannotChange, match=why):
        _inlined(source)


def test_a_call_made_later_or_more_than_once_is_said():
    assert "2 times" in _inlined("v| = g()\nprint(v, v)\n")[0].note
    assert "later" in _inlined("v| = g()\nh()\nprint(v)\n")[0].note
    assert "changed" in _inlined("v| = a[0]\na.pop()\nprint(v)\n")[0].note
    assert not _inlined("v| = a.b\nprint(v)\n")[0].note


def test_the_caret_goes_to_the_first_place():
    assert _inlined("v| = 1\nw = 2\nprint(v, v)\n")[0].places == [(1, 6)]
