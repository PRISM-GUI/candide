"""The name a Rust file or folder has in the code, and where the code still says it after a server's edits."""

import pytest

from candide.core.code_model import TextEdit
from candide.core.location import Position, Range
from candide.core.rust_moves import module_of, still_named

MAIN = "mod shapes;\n\nfn main() {\n    shapes::area(&c);\n}\n"


@pytest.mark.parametrize(
    "path, folder, name",
    [
        ("src/shapes.rs", "src", "shapes"),
        ("shapes.rs", "", "shapes"),
        ("src/deep", "src", "deep"),
        ("src/deep/", "src", "deep"),
        ("src/deep/inner.rs", "src/deep", "inner"),
        ("src/deep/mod.rs", "src", "deep"),
        ("src/r#type.rs", "src", "type"),
        ("src/main.rs", "src", ""),
        ("lib.rs", "", ""),
        ("build.rs", "", ""),
        ("src/my-shapes.rs", "src", ""),
        ("src/2d.rs", "src", ""),
    ],
)
def test_the_name_of_a_file_or_a_folder(path, folder, name):
    assert module_of(path) == (folder, name)


def _edit(line, start, end, text, path="src/main.rs"):
    return TextEdit(path, Range(Position(line, start), Position(line, end)), text)


def _still(files, edits=(), old="src/shapes.rs", new="src/forms.rs"):
    return still_named(files, files.get, edits, old, new)


def test_a_name_the_edits_left_is_named():
    assert _still({"src/main.rs": MAIN}, [_edit(0, 4, 10, "forms")]) == ["src/main.rs"]
    assert _still({"src/main.rs": MAIN}, [_edit(0, 4, 10, "forms"), _edit(3, 4, 10, "forms")]) == []


def test_a_name_twice_on_a_line_of_which_one_is_edited():
    text = "fn f() { shapes::area(&shapes::C); }\n"
    assert _still({"src/main.rs": text}, [_edit(0, 9, 15, "forms")]) == ["src/main.rs"]
    assert _still({"src/main.rs": text}, [_edit(0, 9, 15, "forms"), _edit(0, 23, 29, "forms")]) == []


def test_a_place_after_an_emoji_counts_in_utf16_units():
    text = "let x = '\U0001f980'; shapes::area(&c);\n"
    assert _still({"src/main.rs": text}, [_edit(0, 14, 20, "shapes")]) == ["src/main.rs"]  # the emoji is two units
    assert _still({"src/main.rs": text}, [_edit(0, 14, 20, "forms")]) == []


@pytest.mark.parametrize(
    "line",
    [
        "my_shapes::area();",
        "// shapes::area();",
        "/* mod shapes;\n shapes::area() */",
        'let a = "shapes::area";',
        "mod shapes { }",
        'let a = r#"a " shapes::area()"#;',
        'let a = r#"a " shapes::area() // x"#;',
    ],
)
def test_what_is_no_use_of_it(line):
    assert _still({"src/main.rs": f"mod other;\n{line}\n"}, [_edit(0, 4, 9, "forms")]) == []


@pytest.mark.parametrize("line", ['println!("see http://x {}", shapes::area());', "let quote = '\"'; shapes::area(); // \"", "r#shapes::area();", "pub(crate) mod shapes;"])
def test_what_is_one(line):
    assert _still({"src/main.rs": f"mod other;\n{line}\n"}, [_edit(0, 4, 9, "forms")]) == ["src/main.rs"]


def test_a_file_without_an_edit_that_names_it_through_the_module_above():
    files = {"src/main.rs": 'mod deep;\nfn main() { println!("{}", deep::inner::one()); }\n', "src/deep/mod.rs": "pub mod core;\n", "src/other.rs": "inner::b();\n"}
    assert _still(files, old="src/deep/inner.rs", new="src/deep/core.rs") == ["src/main.rs"]


def test_without_a_server_the_lines_that_declare_it():
    files = {"src/main.rs": MAIN, "src/README.md": MAIN, "src/deep.rs": "mod shapes;\n", "src/deep/a.rs": "mod shapes;\n", "other/src/main.rs": MAIN}
    assert _still(files) == ["src/deep.rs", "src/main.rs"]
    assert _still(files, old="src/deep/shapes.rs", new="src/deep/forms.rs") == ["src/deep.rs", "src/deep/a.rs"]


def test_to_another_folder():
    assert _still({"src/main.rs": MAIN}, new="src/deep/shapes.rs") == ["src/main.rs"]
    assert _still({"src/main.rs": MAIN}, new="src/shapes/mod.rs") == []  # the same module


def test_a_file_that_is_no_module_of_its_own_is_not_looked_for():
    assert _still({"src/main.rs": "mod lib;\n"}, old="src/lib.rs") == []


def test_a_file_that_cannot_be_read_is_passed_over():
    assert still_named(["src/main.rs"], lambda _path: None, [], "src/shapes.rs", "src/forms.rs") == []
