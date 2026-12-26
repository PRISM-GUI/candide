"""Extracting a variable or a function from Python: what the file becomes, and what is refused."""

import textwrap

import pytest

from candide.core.python_extract import extract_function, extract_variable
from candide.core.python_source import CannotChange


def _marked(source: str):
    """The text without its « and », and where they were: (line, byte)."""
    text = textwrap.dedent(source).lstrip("\n")
    begin = text.index("«")
    text = text.replace("«", "", 1)
    end = text.index("»")
    text = text.replace("»", "", 1)
    place = lambda at: (text.count("\n", 0, at), len(text[text.rfind("\n", 0, at) + 1 : at].encode()))
    return text, place(begin), place(end)


def _after(extract, source: str) -> str:
    text, begin, end = _marked(source)
    done = extract(text, begin, end)
    return done.applied(text)


def _is(source: str) -> str:
    return textwrap.dedent(source).lstrip("\n")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("print(«(a + b)» * 2)\n", "value = a + b\nprint(value * 2)\n"),
        ("print(« a.speed() »)\n", "speed = a.speed()\nprint( speed )\n"),
        ("é = 'é'; print(é)\nprint('é', «len(é)»)\n", "é = 'é'; print(é)\nlength = len(é)\nprint('é', length)\n"),
        ("def f(x):\n    return «x.get_mean(1)» + 1\n", "def f(x):\n    mean = x.get_mean(1)\n    return mean + 1\n"),
        ("«work(1)»\n", "value = work(1)\n"),
        ("x = foo(\n    «a,\n    b»)\n", None),
        ("x = foo(«a +\n    b»)\n", "value = (a +\n    b)\nx = foo(value)\n"),
        ("speed = 1\nprint(«a.speed»)\n", "speed = 1\nspeed_2 = a.speed\nprint(speed_2)\n"),
        ("@wraps(«make(1)»)\ndef f(): pass\n", "value = make(1)\n@wraps(value)\ndef f(): pass\n"),
        ("if a:\n    pass\nelse:\n    if «b > 1»: pass\n", "if a:\n    pass\nelse:\n    value = b > 1\n    if value: pass\n"),
        ("print([x for x in «rows(1)»])\n", "value = rows(1)\nprint([x for x in value])\n"),
        ("print(f\"{«a.speed()»:.1f}\")\n", "speed = a.speed()\nprint(f\"{speed:.1f}\")\n"),
    ],
)
def test_a_variable(before, after):
    if after is None:
        with pytest.raises(CannotChange):
            _after(extract_variable, before)
    else:
        assert _after(extract_variable, before) == after


@pytest.mark.parametrize(
    ("source", "why"),
    [
        ("while «read()»: pass\n", "each turn"),
        ("if a: pass\nelif «b()»: pass\n", "elif"),
        ("print([«x + 1» for x in a])\n", "x"),
        ("f = lambda x: «x + 1»\n", "lambda"),
        ("«x» = 1\n", "expression"),
        ("if a: print(«b()»)\n", "line of its own"),
        ("class A:\n    x: «int» = 1\n", "class"),
        ("def f(x: «int»): pass\n", "type"),
        ("if (m := a()) and «m.b»: pass\n", "m has"),
        ("print(a «+ b»)\n", "expression"),
        ("print(a[«:, 0»])\n", "expression"),
        ("print(f'{a«:.1f»}')\n", "expression"),
        ("print(«a + b» * 2)\n", "expression"),
        ("def broken(:\n    «a»\n", "Python"),
        ("sum(«x for x in a»)\n", "expression"),
    ],
)
def test_what_is_no_variable_is_said(source, why):
    text, begin, end = _marked(source)
    with pytest.raises(match=why):
        extract_variable(text, begin, end)


def test_a_function_takes_what_it_reads_and_gives_what_is_read_after():
    before = """
        import math

        # Of the wind
        def f(rows, scale):
            total = 0
            «for row in rows:
                total += row * scale
            mean = total / len(rows)  # of all
            unused = 1»
            return math.sqrt(mean) + total
        """
    after = """
        import math

        def extracted(rows, scale, total):
            for row in rows:
                total += row * scale
            mean = total / len(rows)  # of all
            unused = 1
            return total, mean


        # Of the wind
        def f(rows, scale):
            total = 0
            total, mean = extracted(rows, scale, total)
            return math.sqrt(mean) + total
        """
    assert _after(extract_function, before) == _is(after)


def test_a_method():
    before = """
        class A:
            def f(self, x):
                «y = self.a + x
                self.b = y»
                return x

            def g(self): pass
        """
    after = """
        class A:
            def f(self, x):
                self.extracted(x)
                return x

            def extracted(self, x):
                y = self.a + x
                self.b = y

            def g(self): pass
        """
    assert _after(extract_function, before) == _is(after)


def test_lines_of_a_script():
    before = """
        import numpy as np
        rows = np.ones(3)

        «total = 0
        for row in rows:
            total += row»
        print(total)
        """
    after = """
        import numpy as np
        rows = np.ones(3)

        def extracted(rows):
            total = 0
            for row in rows:
                total += row
            return total


        total = extracted(rows)
        print(total)
        """
    assert _after(extract_function, before) == _is(after)


def test_the_end_of_a_function_keeps_its_return():
    before = "def f(a):\n    «if a:\n        return 1\n    return a»\n"
    after = "def extracted(a):\n    if a:\n        return 1\n    return a\n\n\ndef f(a):\n    return extracted(a)\n"
    assert _after(extract_function, before) == after


def test_what_a_loop_carries_to_its_next_turn_is_taken_and_given():
    before = "def f(rows):\n    last = None\n    for row in rows:\n        «print(last)\n        last = row»\n"
    after = (
        "def extracted(last, row):\n    print(last)\n    last = row\n    return last\n\n\n"
        "def f(rows):\n    last = None\n    for row in rows:\n        last = extracted(last, row)\n"
    )
    assert _after(extract_function, before) == after


def test_what_only_one_branch_sets_keeps_its_value():
    before = "def f(a):\n    x = 1\n    «if a:\n        x = 2»\n    return x\n"
    after = "def extracted(a, x):\n    if a:\n        x = 2\n    return x\n\n\ndef f(a):\n    x = 1\n    x = extracted(a, x)\n    return x\n"
    assert _after(extract_function, before) == after


def test_the_names_of_a_function_around_are_taken():
    before = "def f(a):\n    def g(b):\n        «c = a + b\n        print(c)»\n    return g\n"
    after = "def extracted(a, b):\n    c = a + b\n    print(c)\n\n\ndef f(a):\n    def g(b):\n        extracted(a, b)\n    return g\n"
    assert _after(extract_function, before) == after


def test_names_of_inner_scopes_are_theirs():
    before = "def f(a):\n    «b = [x * a for x in range(3)]\n    c = sorted(b, key=lambda y: -y)»\n    return c\n"
    assert _after(extract_function, before).startswith("def extracted(a):\n")


def test_the_lines_inside_a_long_text_stay_as_they_are():
    before = 'def f():\n    if 1:\n        «a = """\n  x\n        y"""»\n        print(a)\n'
    assert 'def extracted():\n    a = """\n  x\n        y"""\n    return a\n' in _after(extract_function, before)


def test_waiting_code():
    before = "async def f(a):\n    «b = await a()»\n    return b\n"
    after = "async def extracted(a):\n    b = await a()\n    return b\n\n\nasync def f(a):\n    b = await extracted(a)\n    return b\n"
    assert _after(extract_function, before) == after


@pytest.mark.parametrize(
    ("source", "why"),
    [
        ("def f(a):\n    «if a:\n        return 1»\n    return 2\n", "return"),
        ("def f(a):\n    for x in a:\n        «if x:\n            break»\n", "break"),
        ("def f(a):\n    «yield a»\n", "yield"),
        ("def f():\n    global x\n    «x = 1»\n", "global"),
        ("def f(a):\n    «if a:\n        x = 1»\n    print(x)\n", "x"),
        ("class A:\n    «x = 1»\n", "class"),
        ("def f(a):\n    if a:\n        «x = 1\n    else:\n        x = 2»\n", "whole"),
        ("def f(a):\n    x = «a + 1»\n", "whole"),
        ("def f(a):\n    if a:\n        pass\n    «elif 1:\n        pass»\n", "elif"),
        ("«»x = 1\n", "Select"),
        ("def f(a):\n    «del a»\n", "del"),
    ],
)
def test_what_is_no_function_is_said(source, why):
    text, begin, end = _marked(source)
    with pytest.raises(match=why):
        extract_function(text, begin, end)


def test_a_name_that_another_branch_sets_too_is_not_taken():
    before = "def f(rows):\n    for row in rows:\n        if row:\n            «part = row.a\n            print(part)»\n        else:\n            part = row.b\n            print(part)\n"
    assert _after(extract_function, before).startswith("def extracted(row):\n    part = row.a\n    print(part)\n\n\n")


@pytest.mark.parametrize(("source", "says"), [("print(a and «b[0]»)\n", True), ("print(«b[0]» and a)\n", False), ("print(«a.b» if a else 1)\n", True)])
def test_what_was_read_only_sometimes_is_said(source, says):
    text, begin, end = _marked(source)
    assert bool(extract_variable(text, begin, end).note) is says


def test_a_value_given_and_read_in_one_line_is_not_taken():
    before = "def f(rows):\n    best = 0\n    for row in rows:\n        «best = now if (now := row.a) > best else best»\n    return best\n"
    assert _after(extract_function, before).startswith("def extracted(best, row):\n")


def test_a_script_may_have_lines_of_ipython():
    assert _after(extract_variable, "%matplotlib inline\nprint(«a + 1»)\n") == "%matplotlib inline\nvalue = a + 1\nprint(value)\n"
