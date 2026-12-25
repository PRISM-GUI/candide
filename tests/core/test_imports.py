import warnings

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


def test_invalid_escape_emits_no_warning_and_still_finds_imports():
    exists = exists_for(["src/pkg/mod.py"])
    text = 'import pkg.mod\npattern = "\\d"\n'
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        uses = python_uses("src/pkg/a.py", text, ["", "src"], exists)
    assert uses == [(0, "src/pkg/mod.py")]
    assert not [w for w in caught if issubclass(w.category, (SyntaxWarning, DeprecationWarning))]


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


def test_import_directive_resolves():
    exists = exists_for(["src/a/b.h"])
    assert include_uses("src/a/x.m", '#import "b.h"\n', [], exists) == [(0, "src/a/b.h")]
    assert include_uses("src/a/x.m", "#import <b.h>\n", ["src/a"], exists) == [
        (0, "src/a/b.h")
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
    assert PYTHON_SUFFIXES == frozenset({".py", ".pyi"})
    assert CPP_SUFFIXES == frozenset(
        {
            ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
            ".ipp", ".inl", ".tcc", ".tpp", ".txx", ".inc", ".ixx", ".cppm",
        }
    )
    assert ".def" not in CPP_SUFFIXES


def test_tcc_include_resolves():
    exists = exists_for(["src/a/impl.tcc"])
    assert include_uses("src/a/x.cpp", '#include "impl.tcc"\n', [], exists) == [
        (0, "src/a/impl.tcc")
    ]


def test_root_folder_quoted_include():
    exists = exists_for(["util.h"])
    assert include_uses("main.c", '#include "util.h"\n', [], exists) == [(0, "util.h")]


def test_include_normalised():
    exists = exists_for(["src/util.h"])
    assert include_uses("src/a/x.cpp", '#include "../util.h"\n', [], exists) == [
        (0, "src/util.h")
    ]


def test_include_backslash_normalised():
    exists = exists_for(["src/a/sub/z.h"])
    assert include_uses("src/a/x.cpp", '#include "sub\\z.h"\n', [], exists) == [
        (0, "src/a/sub/z.h")
    ]


def test_include_escaping_workspace_dropped():
    text = '#include "../../../x.h"\n#include "/abs/x.h"\n'
    assert include_uses("src/a/x.cpp", text, ["include"], exists_for(["x.h"])) == []


def test_from_import_multiple_modules():
    exists = exists_for(["src/pkg/mod.py", "src/pkg/other.py", "src/pkg/__init__.py"])
    assert python_uses("src/pkg/a.py", "from pkg import mod, other\n", ["", "src"], exists) == [
        (0, "src/pkg/mod.py"),
        (0, "src/pkg/other.py"),
    ]


def test_from_import_mixed_adds_package_init():
    exists = exists_for(["src/pkg/mod.py", "src/pkg/__init__.py"])
    assert python_uses("src/pkg/a.py", "from pkg import mod, func\n", ["", "src"], exists) == [
        (0, "src/pkg/__init__.py"),
        (0, "src/pkg/mod.py"),
    ]


def test_from_module_file_falls_back_to_module():
    exists = exists_for(["pkg/mod.py"])
    assert python_uses("pkg/a.py", "from pkg.mod import f\n", [""], exists) == [
        (0, "pkg/mod.py")
    ]


def test_relative_from_module_file():
    exists = exists_for(["src/mod.py"])
    assert python_uses("src/a.py", "from .mod import f\n", [""], exists) == [
        (0, "src/mod.py")
    ]


def test_star_import_counts_module():
    exists = exists_for(["pkg/mod.py", "pkg/__init__.py"])
    assert python_uses("pkg/a.py", "from pkg.mod import *\n", [""], exists) == [
        (0, "pkg/mod.py")
    ]
    assert python_uses("pkg/a.py", "from pkg import *\n", [""], exists) == [
        (0, "pkg/__init__.py")
    ]


def test_relative_import_above_workspace():
    exists = exists_for(["x.py"])
    assert python_uses("src/a.py", "from .... import x\n", ["", "src"], exists) == []


def test_include_line_number_ignores_form_feed():
    exists = exists_for(["u.h"])
    text = 'a = 1\n\f#include "u.h"\n'
    assert include_uses("u.cpp", text, [], exists) == [(1, "u.h")]


def test_include_in_block_comment_ignored():
    exists = exists_for(["src/a/y.hpp"])
    text = "/*\n#include \"y.hpp\"\n*/\n"
    assert include_uses("src/a/x.cpp", text, [], exists) == []


def test_include_after_block_comment_on_one_line_counts():
    exists = exists_for(["src/a/y.hpp"])
    text = '/* dead */ #include "y.hpp"\n'
    assert include_uses("src/a/x.cpp", text, [], exists) == [(0, "src/a/y.hpp")]


def test_if0_in_block_comment_is_not_dead():
    exists = exists_for(["src/a/y.hpp"])
    text = "/* #if 0 */\n#include \"y.hpp\"\n"
    assert include_uses("src/a/x.cpp", text, [], exists) == [(1, "src/a/y.hpp")]


def test_include_in_if0_with_nested_ifdef_ignored():
    exists = exists_for(["src/a/y.hpp", "src/a/z.hpp"])
    text = (
        "#if 0\n"
        '#include "y.hpp"\n'
        "#ifdef X\n"
        '#include "z.hpp"\n'
        "#endif\n"
        "#endif\n"
        '#include "z.hpp"\n'
    )
    assert include_uses("src/a/x.cpp", text, [], exists) == [(6, "src/a/z.hpp")]


def test_include_after_if0_else_counts():
    exists = exists_for(["src/a/y.hpp"])
    text = (
        "#if 0\n"
        "int dead = 1;\n"
        "#else\n"
        '#include "y.hpp"\n'
        "#endif\n"
    )
    assert include_uses("src/a/x.cpp", text, [], exists) == [(3, "src/a/y.hpp")]


def test_include_in_if0_with_nested_ifndef_ignored():
    exists = exists_for(["src/a/y.hpp", "src/a/z.hpp"])
    text = (
        "#if 0\n"
        "#ifndef X\n"
        "#endif\n"
        '#include "y.hpp"\n'
        "#endif\n"
        '#include "z.hpp"\n'
    )
    assert include_uses("src/a/x.cpp", text, [], exists) == [(5, "src/a/z.hpp")]


def test_a_line_comment_holding_a_block_opener_hides_nothing():
    exists = exists_for(["src/a/y.hpp"])
    text = '// matches src/*.cpp\n#include "y.hpp"\n'
    assert include_uses("src/a/x.cpp", text, [], exists) == [(1, "src/a/y.hpp")]


def test_if0_joined_to_a_condition_is_live():
    exists = exists_for(["src/a/y.hpp"])
    text = '#if 0 || defined(X)\n#include "y.hpp"\n#endif\n'
    assert include_uses("src/a/x.cpp", text, [], exists) == [(1, "src/a/y.hpp")]


def test_a_comment_mark_inside_a_string_hides_nothing():
    text = 'auto glob = "src/*.cpp"; char q = \'"\'; auto s = "\\"/*";\n#include "a.h"\n/* "\n#include "b.h"\n" */\n#include "c.h"\n'
    exists = {"a.h", "b.h", "c.h"}.__contains__
    assert [target for _line, target in include_uses("x.cpp", text, [], exists)] == ["a.h", "c.h"]


def test_a_line_made_of_broken_strings_is_read_once():
    import time

    before = time.process_time()
    for piece in ('\\"', '"\\', "'", "\\'"):
        include_uses("x.cpp", piece * 200_000 + "\n", [], set().__contains__)
    assert time.process_time() - before < 3
    text = "int n = 1'000; /* \n*/\n#include \"a.h\"\n"
    assert include_uses("x.cpp", text, [], {"a.h"}.__contains__) == [(2, "a.h")]


def test_a_raw_string_is_text_whatever_it_holds():
    exists = {"a.h", "b.h", "c.h"}.__contains__
    text = 'auto a = R"(/*)";\nauto b = u8R"x(\n#include "b.h"\n)" */ )x";\n#include "a.h"\n// \\\n#include "b.h"\n#include "c.h"\n'
    assert include_uses("x.cpp", text, [], exists) == [(4, "a.h"), (7, "c.h")]


def test_many_unfinished_raw_strings_and_comments_are_read_once():
    import time

    before = time.process_time()
    for piece in ('R"(', 'R"abc(\n', "/*", '/* " */', "//\\\n"):
        include_uses("x.cpp", piece * 100_000, [], set().__contains__)
    assert time.process_time() - before < 3
