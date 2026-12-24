import ast

import pytest

from candide.core.edits import apply_edits
from candide.core.python_moves import import_edits


def _after(files, old, new):
    """The texts of the files that change when `old` becomes `new`, and the files left."""
    edits, left = import_edits(files, files.get, old, new)
    by_path = {}
    for edit in edits:
        by_path.setdefault(edit.path, []).append(edit)
    texts = {path: apply_edits(files[path], some) for path, some in by_path.items()}
    for text in texts.values():
        ast.parse(text)
    return texts, left


def _user(text, old="pkg/a.py", new="lib/a.py", path="main.py", **others):
    files = {"pkg/__init__.py": "", "pkg/a.py": "", "pkg/b.py": "", path: text} | {name.replace("__", "/") + ".py": "" for name in others}
    texts, left = _after(files, old, new)
    return texts.get(path), left


@pytest.mark.parametrize(
    "before, after",
    [
        ("from pkg.a import f, g as h  # why\n", "from lib.a import f, g as h  # why\n"),
        ("from pkg.a import (\n    f,  # one\n    g,\n)\n", "from lib.a import (\n    f,  # one\n    g,\n)\n"),
        ("from pkg.a import *\n", "from lib.a import *\n"),
        ("from pkg \\\n    import a\n", "from lib import a\n"),
        ("from pkg import a as x\n", "from lib import a as x\n"),
        ("import pkg.a as x\nx.f()\n", "import lib.a as x\nx.f()\n"),
        ("import os, pkg.a\n\nprint('é', pkg.a.f(pkg.a.g))\n", "import os, lib.a\n\nprint('é', lib.a.f(lib.a.g))\n"),
        ("import pkg.a, pkg.b\n\npkg.a.f(pkg.b)\n", "import lib.a, pkg.b\n\nlib.a.f(pkg.b)\n"),
        ("def f():\n    from pkg import a, b, other as o\n", "def f():\n    from lib import a\n    from pkg import b, other as o\n"),
        ("if 1: from pkg import a, b\n", "if 1: from lib import a; from pkg import b\n"),
        ("é = 1; from pkg.a import f\n", "é = 1; from lib.a import f\n"),
    ],
)
def test_what_imports_it(before, after):
    assert _user(before) == (after, [])


@pytest.mark.parametrize("text", ["import pkg\n", "from pkg import b\n", "from pkg.b import a\n", "a = 'pkg.a'\n", "import a\n", "from . import a\n"])
def test_what_imports_something_else(text):
    assert _user(text) == (None, [])


def test_to_and_from_the_top():
    assert _user("from pkg import a\n", new="a.py") == ("import a\n", [])
    assert _user("from pkg import a as x, b\n", new="a.py") == ("import a as x\nfrom pkg import b\n", [])
    assert _user("import pkg.a\npkg.a.f()\n", new="a.py") == ("import a\na.f()\n", [])
    assert _user("import a\na.f()\n", old="a.py", new="pkg/sub/a.py", a="") == ("from pkg.sub import a\na.f()\n", [])
    assert _user("import a, os\n", old="a.py", new="pkg/sub/a.py", a="") == ("import pkg.sub.a as a, os\n", [])
    assert _user("import a as x\n", old="a.py", new="pkg/sub/a.py", a="") == ("import pkg.sub.a as x\n", [])


def test_a_new_name_too():
    assert _user("from pkg import a\na.f()\n", new="lib/n.py") == ("from lib import n\nn.f()\n", [])
    assert _user("from pkg import (a as x)\n", new="pkg/n.py") == ("from pkg import (n as x)\n", [])
    assert _user("import a\n", old="a.py", new="n.py", a="") == ("import n\n", [])


def test_relative_imports_of_it():
    assert _user("from .a import f\n", path="pkg/c.py", new="pkg/sub/a.py") == ("from .sub.a import f\n", [])
    assert _user("from . import a, b\n", path="pkg/c.py", new="pkg/sub/a.py") == ("from .sub import a\nfrom . import b\n", [])
    assert _user("from .a import f\n", path="pkg/c.py") == ("from lib.a import f\n", [])  # `..` would leave the package
    assert _user("from ..a import f\n", path="pkg/deep/c.py", new="pkg/deep/a.py") == ("from .a import f\n", [])


def test_the_imports_of_the_file_that_moves():
    files = {"pkg/__init__.py": "", "pkg/a.py": "from . import b, VERSION\nfrom .b import f\nimport os\nfrom pkg.b import g\n", "pkg/b.py": ""}
    texts, left = _after(files, "pkg/a.py", "pkg/sub/a.py")
    assert (texts["pkg/a.py"], left) == ("from .. import b, VERSION\nfrom ..b import f\nimport os\nfrom pkg.b import g\n", [])
    texts, left = _after(files, "pkg/a.py", "a.py")
    assert texts["pkg/a.py"] == "from pkg import b, VERSION\nfrom pkg.b import f\nimport os\nfrom pkg.b import g\n"


def test_a_folder():
    files = {
        "pkg/__init__.py": "",
        "pkg/a.py": "from .b import f\nfrom . import b\nfrom pkg.b import g\n",
        "pkg/b.py": "",
        "main.py": "import pkg.a\nfrom pkg import VERSION\n\nprint(pkg.a.f, pkg.VERSION)\n",
    }
    assert _after(files, "pkg", "lib/pkg") == (
        {
            "pkg/a.py": "from .b import f\nfrom . import b\nfrom lib.pkg.b import g\n",
            "main.py": "import lib.pkg.a\nfrom lib.pkg import VERSION\n\nprint(lib.pkg.a.f, lib.pkg.VERSION)\n",
        },
        [],
    )


def test_a_src_folder():
    files = {"src/pkg/a.py": "", "src/pkg/b.py": "from .a import f\n", "tests/test_a.py": "from pkg.a import f\nimport src.pkg.a as s\n"}
    texts, left = _after(files, "src/pkg/a.py", "src/pkg/sub/a.py")
    assert texts == {"src/pkg/b.py": "from .sub.a import f\n", "tests/test_a.py": "from pkg.sub.a import f\nimport src.pkg.sub.a as s\n"}
    assert _after({"a.py": "", "b.py": "import a\n", "src/c.py": ""}, "a.py", "src/a.py") == ({}, [])


def test_scripts_beside_each_other():
    files = {"tools/a.py": "", "tools/b.py": "import a\n"}
    assert _after(files, "tools/a.py", "tools/lib/a.py") == ({"tools/b.py": "from lib import a\n"}, [])
    assert _after(files, "tools", "bin/tools") == ({}, [])


def test_a_module_named_as_one_of_python():
    files = {"pkg/__init__.py": "", "pkg/time.py": "", "pkg/a.py": "import time\n"}
    assert _after(files, "pkg/a.py", "lib/a.py") == ({}, [])
    assert _after(files, "pkg/time.py", "lib/time.py") == ({}, [])


def test_what_is_left_to_the_user():
    assert _user("import pkg.a\n\ndef f(pkg):\n    pkg.a\n") == (None, ["main.py"])  # another `pkg`
    assert _user("from pkg import (  # why\n    a,\n    b,\n)\n") == (None, ["main.py"])  # the comment would go
    assert _user("from pkg import a\n", new="my-lib/a.py") == (None, ["main.py"])  # no name for an import
    assert _user("from pkg import a\nx = (\n") == (None, ["main.py"])
    assert _user("x = (  # a\n") == (None, [])


def test_the_code_below_follows_a_new_name():
    assert _user("from pkg import a\nprint(a.f(a))\n", new="lib/n.py") == ("from lib import n\nprint(n.f(n))\n", [])
    assert _user("import a, os\ndef f(): return a.g\n", old="a.py", new="n.py", a="") == ("import n, os\ndef f(): return n.g\n", [])


@pytest.mark.parametrize(
    "rest", ["a = 1\n", "n = 1\n", "def f(a): pass\n", "__all__ = ['a']\n", "def f(x: 'a.F'): pass\n", "def n(): pass\n", "from os import n\n"]
)
def test_a_name_used_for_something_else_too_keeps_the_import_as_it_was(rest):
    assert _user("from pkg import a\n" + rest, new="pkg/n.py") == ("from pkg import n as a\n" + rest, [])


def test_what_a_package_gives_to_others_keeps_its_name():
    assert _user("from . import a\n", path="lib/__init__.py", old="lib/a.py", new="lib/n.py", lib__a="") == ("from . import n as a\n", [])
