from candide.core.imports import (
    CPP_SUFFIXES,
    PYTHON_SUFFIXES,
    include_uses,
    python_uses,
)


def exists_for(paths):
    s = set(paths)
    return lambda p: p in s


def test_import_module():
    exists = exists_for(["src/pkg/mod.py"])
    assert python_uses("src/pkg/a.py", "import pkg.mod\n", ["", "src"], exists) == [
        (0, "src/pkg/mod.py")
    ]


def test_import_package():
    exists = exists_for(["src/pkg/sub/__init__.py"])
    assert python_uses("src/pkg/a.py", "import pkg.sub\n", ["", "src"], exists) == [
        (0, "src/pkg/sub/__init__.py")
    ]


def test_import_deepest_existing_module():
    exists = exists_for(["src/pkg/mod.py"])
    assert python_uses("src/pkg/a.py", "import pkg.mod.func_name\n", ["", "src"], exists) == [
        (0, "src/pkg/mod.py")
    ]


def test_from_import_module_then_package():
    exists = exists_for(["src/pkg/mod.py"])
    assert python_uses("src/pkg/a.py", "from pkg import mod\n", ["", "src"], exists) == [
        (0, "src/pkg/mod.py")
    ]
    exists = exists_for(["src/pkg/__init__.py"])
    assert python_uses("src/pkg/a.py", "from pkg import mod\n", ["", "src"], exists) == [
        (0, "src/pkg/__init__.py")
    ]


def test_relative_imports():
    text = "from . import c\nfrom ..core import y\n"
    exists = exists_for(["src/pkg/a/c.py", "src/pkg/core/y.py"])
    assert python_uses("src/pkg/a/b.py", text, ["", "src"], exists) == [
        (0, "src/pkg/a/c.py"),
        (1, "src/pkg/core/y.py"),
    ]


def test_import_with_no_file():
    assert python_uses("src/pkg/a.py", "import os\n", ["", "src"], exists_for([])) == []


def test_syntax_error_gives_no_uses():
    assert python_uses("src/pkg/a.py", "import (unclosed\n", ["", "src"], exists_for([])) == []


def test_import_inside_function_counts():
    text = "def f():\n    import pkg.mod\n"
    exists = exists_for(["src/pkg/mod.py"])
    assert python_uses("src/pkg/a.py", text, ["", "src"], exists) == [
        (1, "src/pkg/mod.py")
    ]


def test_self_import_not_reported():
    exists = exists_for(["src/pkg/mod.py"])
    assert python_uses("src/pkg/mod.py", "import pkg.mod\n", ["", "src"], exists) == []


def test_duplicate_pairs_reported_once():
    exists = exists_for(["src/pkg/mod.py"])
    assert python_uses("src/pkg/a.py", "import pkg.mod, pkg.mod\n", ["", "src"], exists) == [
        (0, "src/pkg/mod.py")
    ]


def test_quoted_include():
    exists = exists_for(["src/a/y.hpp"])
    assert include_uses("src/a/x.cpp", '#include "y.hpp"\n', [], exists) == [
        (0, "src/a/y.hpp")
    ]


def test_angle_include():
    exists = exists_for(["include/prism/core/field.hpp"])
    assert include_uses(
        "src/a/x.cpp",
        "#include <prism/core/field.hpp>\n",
        ["include"],
        exists,
    ) == [(0, "include/prism/core/field.hpp")]


def test_angle_include_not_found():
    assert include_uses("src/a/x.cpp", "#include <vector>\n", ["include"], exists_for([])) == []


def test_spaces_after_hash():
    exists = exists_for(["src/a/z.h"])
    assert include_uses("src/a/x.cpp", '#  include "z.h"\n', [], exists) == [
        (0, "src/a/z.h")
    ]


def test_include_in_comment_ignored():
    exists = exists_for(["src/a/y.hpp"])
    assert include_uses("src/a/x.cpp", '// #include "y.hpp"\n', [], exists) == []


def test_suffix_sets():
    assert isinstance(PYTHON_SUFFIXES, frozenset)
    assert ".py" in PYTHON_SUFFIXES
    assert isinstance(CPP_SUFFIXES, frozenset)
    assert {".c", ".cpp", ".h", ".hpp"} <= CPP_SUFFIXES
