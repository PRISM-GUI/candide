import pytest

from candide.core.module_uses import Use, declared, most_named, places

USER = '''from __future__ import annotations
import pack.core.facts
import pack.core.facts as f
from pack.core import facts, other
from pack.core.facts import Fact as F, make
from . import near


def show(fact: F) -> None:
    pack.core.facts.run()
    pack.other.facts()
    f.run(); f.stop()
    é = facts.x
    other.facts(make)
'''


def test_the_lines_of_python_that_name_something_of_a_module():
    found = places("pack/ui/a.py", USER, "src/pack/core/facts.py", "", [1, 2, 3, 4])
    assert [tuple(place) for place in found] == [
        (1, 0, ""), (2, 0, ""), (3, 0, ""), (4, 0, ""), (8, 15, "F"), (9, 4, "run"), (11, 4, "run"), (12, 9, "x"), (13, 16, "make")]


def test_a_module_beside_and_a_package():
    assert [p.line for p in places("pack/ui/a.py", "from . import near\nnear.x\n", "pack/ui/near.py", "", [0])] == [0, 1]
    assert [p.line for p in places("a.py", "from pack.core import Core\nx = 1\nCore()\n", "src/pack/core/__init__.py", "", [0])] == [0, 2]
    assert places("a.py", "not python (", "b.py", "", [3]) == [(3, 0, "")]


HEADER = r'''#pragma once
#define LIMIT 3
// class NotThis {};
#include <vector>
namespace app::core {
inline namespace v1 {
class [[nodiscard]] Shape { public: void inside(); int member; };
template <typename T> struct Box;
enum Colour { red = 1, green };
enum class Mode { fast };
using Shapes = std::vector<Shape>;
typedef int Number;
constexpr int most = 4;
std::vector<int> made(int count, int (*what)(int)) { if (count) { return other(); } return {}; }
extern int shared;
}
}
extern "C" { void plain(void); }
'''


def test_what_a_header_declares():
    assert declared(HEADER) == {"LIMIT", "Shape", "Box", "Colour", "red", "green", "Mode", "Shapes", "Number", "most", "made", "shared", "plain"}


def test_the_lines_of_cpp_that_name_something_of_a_header():
    user = '#include "a.hpp"\n// Shape\nauto x = "Shape";\nint member;\n  auto é = Shape{}; Shape y;\nreturn made(LIMIT);\n'
    assert places("b.cpp", user, "a.hpp", HEADER, [0]) == [(0, 0, ""), (4, 12, "Shape"), (5, 7, "made")]


@pytest.mark.timeout(10)
def test_odd_code_ends():
    declared("{" * 100_000)
    declared("namespace a {" * 20_000)
    declared("}" * 100_000 + "(" * 100_000)
    declared("class " * 50_000)


def test_what_is_named_the_most():
    assert most_named([Use("a", at, 0, name, "", "b") for at, name in enumerate(["", "x", "y", "y", "z"])], 2) == [("y", 2), ("x", 1)]
