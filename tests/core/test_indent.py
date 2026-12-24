import pytest

from candide.core.indent import Indent, editorconfig, indent_of, matches


@pytest.mark.parametrize(
    "pattern, path, same",
    [
        ("*", "a/b.py", True),
        ("*.py", "a/b.py", True),
        ("*.{js,py}", "b.py", True),
        ("*.{js,py}", "b.pyi", False),
        ("{a,b{c,d}}.x", "bd.x", True),
        ("src/*.py", "src/b.py", True),
        ("src/*.py", "src/in/b.py", False),
        ("/b.py", "b.py", True),
        ("src/**/b.py", "src/b.py", True),
        ("src/**/b.py", "src/x/y/b.py", True),
        ("**/*.py", "b.py", True),
        ("Makefile", "sub/Makefile", True),
        ("v{1..9}.txt", "v7.txt", True),
        ("v{1..9}.txt", "v10.txt", False),
        ("v{2..-1}.{a,b}", "v-1.b", True),
        ("v{1..999999999}", "v1", False),  # too many names
        ("{a,b}" * 20, "a" * 20, False),  # a million names: none
        ("{" + "a," * 300 + "}", "a", False),
        ("a" * 2000, "a" * 2000, False),
    ],
)
def test_the_patterns_of_an_editorconfig(pattern, path, same):
    assert matches(pattern, path) is same


def test_the_nearest_editorconfig_wins_and_root_stops_there(tmp_path):
    (tmp_path / "in" / "deep").mkdir(parents=True)
    (tmp_path / ".editorconfig").write_text("[*]\nindent_size = 8\nindent_style = tab\n")
    (tmp_path / "in" / ".editorconfig").write_text("# ours\n[*]\nIndent_Size = 3\n[*.py]\nindent_size = 2\n")
    assert editorconfig(tmp_path, "in/deep/a.py") == {"indent_size": "2", "indent_style": "tab"}
    (tmp_path / "in" / ".editorconfig").write_text("root = true\n[*]\nindent_size = 3\n")
    assert editorconfig(tmp_path, "in/deep/a.py") == {"indent_size": "3"}
    (tmp_path / "in" / ".editorconfig").write_bytes(b"\xff\xfe")
    assert editorconfig(tmp_path, "in/a.py")["indent_size"] == "8"


def test_unset_forgets_what_the_files_above_say(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / ".editorconfig").write_text("[*]\nindent_size = 8\nindent_style = tab\n")
    (tmp_path / "in" / ".editorconfig").write_text("[*]\nindent_style = unset\nindent_size = 2\n[*.py]\nindent_size = UNSET\n")
    assert editorconfig(tmp_path, "in/a.py") == {}
    assert editorconfig(tmp_path, "in/a.c") == {"indent_size": "2"}


def test_what_the_project_says_then_what_the_file_does_then_the_users_width(tmp_path):
    by_two = "if a:\n  b\n"
    assert indent_of(tmp_path, "a.py", by_two, 4) == Indent(2)
    assert indent_of(tmp_path, "a.py", "", 3) == Indent(3)
    assert indent_of(tmp_path, "Makefile", "", 4) == Indent(4, tabs=True)
    assert indent_of(tmp_path, "a.go", "x\n\ty\n", 8) == Indent(8, tabs=True)
    (tmp_path / ".editorconfig").write_text("[*]\nindent_style = space\nindent_size = 6\n[*.c]\nindent_style=tab\ntab_width=8\n")
    assert indent_of(tmp_path, "a.py", by_two, 4) == Indent(6)
    assert indent_of(tmp_path, "a.c", by_two, 4) == Indent(8, tabs=True)
    (tmp_path / ".editorconfig").write_text("[*]\nindent_size = 99999999\n")
    assert indent_of(tmp_path, "a.py", by_two, 4) == Indent(2)
