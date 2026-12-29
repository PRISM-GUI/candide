"""The subclasses of a class, read from the project's sources."""

import time

import pytest

from candide.core.code_model import Unavailable
from candide.core.location import Position, Range
from candide.core.python_classes import subclasses

BASE = "class Base:\n    pass\n"


def found(files, path="pkg/base.py", line=0):
    files = {"pkg/__init__.py": "", "pkg/base.py": BASE} | files
    return [(item.location.path, item.name) for item in subclasses(files, files.get, path, line)]


@pytest.mark.parametrize(
    "text",
    [
        "from pkg.base import Base\nclass A(Base): pass\n",
        "from pkg.base import Base as B\nclass A(int, B): pass\n",
        "from pkg.base import *\nclass A(Base): pass\n",
        "from pkg import base\nclass A(base.Base): pass\n",
        "import pkg.base\nclass A(pkg.base.Base): pass\n",
        "import pkg.base as b\nclass A(b.Base): pass\n",
        "from pkg.base import Base\nclass A(Base[int], metaclass=M): pass\n",
        "from pkg.base import Base\nOther = Base\nclass A(Other): pass\n",
        "try:\n    from fast import Base\nexcept ImportError:\n    from pkg.base import Base\nclass A(Base): pass\n",
        "def f():\n    from pkg.base import Base\n    class A(Base): pass\n",
        "from pkg.base import Base\nBase = Base\nclass A(Base): pass\n",
        "class Holder:\n    from pkg.base import Base\nclass A(Holder.Base): pass\n",
        "from pkg.base import Base\nif True:\n    @wraps\n    class A(\n        Base,\n    ): pass\n",
    ],
)
def test_a_base_is_found_however_it_is_said(text):
    assert found({"main.py": text}) == [("main.py", "A")]


@pytest.mark.parametrize(
    "text",
    [
        "class Base: pass\nclass A(Base): pass\n",
        "from other import Base\nclass A(Base): pass\n",
        "from pkg.base import Base\ndef f(Base): pass\nclass A(make(Base)): pass\n",
        "from pkg.base import Base\nclass A(Base()): pass\n",
        "class Holder:\n    from pkg.base import Base\nclass A(Base): pass\n",
        "class H:\n    from pkg.base import Base\n    def f(self):\n        class A(Base): pass\n",
        "from pkg.base import Base\nclass A(list[Base]): pass\n",
    ],
)
def test_a_class_that_only_has_the_name_is_not(text):
    assert found({"main.py": text}) == []


def test_a_name_goes_through_other_modules():
    files = {
        "pkg/__init__.py": "from .base import Base as Root\n",
        "lib/api.py": "from pkg import Root as Top\n",
        "main.py": "from lib.api import Top\nclass A(Top): pass\nclass Below(A): pass\n",
        "src/app/x.py": "from app.y import *\nclass C(Again): pass\n",
        "src/app/y.py": "from .x import *\nfrom pkg import *\nAgain: type = Root\n",
        "scripts/run.py": "from beside import B\nclass D(B): pass\n",
        "scripts/beside.py": "from pkg import Root as B\n",
    }
    assert found(files) == [("main.py", "A"), ("scripts/run.py", "D"), ("src/app/x.py", "C")]
    assert found(files, "main.py", 1) == [("main.py", "Below")]


def test_a_folder_without_an_init_is_a_package_too():
    assert found({"deep/in/m.py": BASE, "main.py": "from deep import in_, inn\nimport deep.inn.m\nclass A(deep.inn.m.Base): pass\n", "deep/inn/m.py": BASE}, "deep/inn/m.py") == [("main.py", "A")]


def test_the_place_is_the_name_of_the_class():
    text = "from pkg.base import Base\nx = '𝐀'; \nif 1:\n    class  Été(Base): pass\n"
    files = {"pkg/base.py": BASE, "main.py": text}
    assert subclasses(files, files.get, "pkg/base.py", 0)[0].location.range == Range(Position(3, 11), Position(3, 14))


def test_a_place_without_a_class_has_none_and_a_class_from_elsewhere_is_not_known():
    assert found({"main.py": "from pkg.base import Base\nclass A(Base): pass\n"}, line=1) == []
    with pytest.raises(Unavailable, match="project's own"):
        found({}, "/usr/lib/python3/ast.py")


def test_a_file_that_cannot_be_read_is_said_when_nothing_else_is_found():
    broken = {"bad.py": "from pkg.base import Base\nclass A(Base): pass\ndef (\n"}
    with pytest.raises(Unavailable, match="cannot parse bad.py"):
        found(broken)
    assert found(broken | {"main.py": "from pkg.base import Base\nclass B(Base): pass\n"}) == [("main.py", "B")]


@pytest.mark.parametrize(
    "text",
    [
        "from pkg.base import Base\n" + "X = X.Y\nY = X.X\n" * 200 + "class A(X, Base): pass\n",
        "from pkg.base import Base\n" + "".join(f"a{at} = a{at + 1}\n" for at in range(5000)) + "class A(a0, Base): pass\n",
        # Both long lines in comments: whether Python itself reads a chain of 100 000 attributes depends on its version.
        "from pkg.base import Base\nclass A(Base): pass\n#" + "a" * 300_000 + "\n#" + "b." * 100_000 + "c\nd = " + "b." * 500 + "c",
    ],
)
def test_a_file_made_to_be_slow_is_not(text):
    started = time.process_time()
    assert found({"main.py": text}) == [("main.py", "A")]
    assert time.process_time() - started < 3


def test_a_long_chain_of_aliases_reads_each_file_once():
    files = {"pkg/base.py": BASE, "end.py": "from pkg.base import Base\nclass A(Base): pass\n"}
    files |= {f"m{at}.py": f"A{at + 1} = {f'A{at}' if at else 'Base'}\n" + "x = 1\n" * 200 for at in range(2000)}
    read = []
    started = time.process_time()
    items = subclasses(files, lambda path: read.append(path) or files[path], "pkg/base.py", 0)
    assert [item.name for item in items] == ["A"]
    assert sorted(read) == sorted(files) and time.process_time() - started < 3


def test_it_stops_between_two_files_when_asked():
    files, read = {"pkg/base.py": BASE} | {f"m{at}.py": "class A(Base): pass\n" for at in range(50)}, []
    with pytest.raises(Unavailable, match="stopped"):
        subclasses(files, lambda path: read.append(path) or files[path], "pkg/base.py", 0, lambda: len(read) == 3)
    assert len(read) == 3
