from candide.core.changed_symbols import Changed, Hunk, parse_hunks, symbols_touched
from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range

DIFF = """\
diff --git a/a.py b/a.py
index 111..222 100644
--- a/a.py
+++ b/a.py
@@ -3 +3 @@ def f():
-    old
+    new
@@ -10,0 +11,2 @@ def g():
+    x
+    y
diff --git a/b.py b/b.py
index 111..222 100644
--- a/b.py
+++ b/b.py
@@ -5,3 +4,0 @@ def h():
-    a
-    b
-    c
"""


def test_parse_hunks_two_files_add_and_delete():
    assert parse_hunks(DIFF) == [
        Hunk("a.py", 2, 1, 2, 1),
        Hunk("a.py", 10, 2, 10, 0),
        Hunk("b.py", 4, 0, 4, 3),
    ]


def test_parse_hunks_of_a_deleted_file_uses_the_old_path():
    text = "diff --git a/x.py b/x.py\ndeleted file mode 100644\n--- a/x.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
    assert parse_hunks(text) == [Hunk("x.py", 0, 0, 0, 2)]


def sym(name, kind, start, end, container=""):
    where = Range(Position(start, 4), Position(start, 4 + len(name)))
    return Symbol(
        name,
        kind,
        Location("m.py", where),
        container,
        extent=Range(Position(start, 0), Position(end, 0)),
    )


SYMBOLS = [
    sym("Box", "class", 0, 9),
    sym("get", "method", 1, 4, "Box"),
    sym("put", "method", 5, 9, "Box"),
    sym("free", "function", 12, 15),
]


def touched(hunks, old=lambda hunk: []):
    return symbols_touched(hunks, lambda path: SYMBOLS, old)


def names(changes):
    return [(c.name, c.deleted) for c in changes]


def test_a_change_inside_a_method_maps_to_the_method_not_the_class():
    assert names(touched([Hunk("m.py", 2, 1, 2, 1)])) == [("get", False)]


def test_a_change_between_two_functions_maps_to_none():
    assert touched([Hunk("m.py", 10, 1, 10, 1)]) == []


def test_a_new_file_maps_to_its_top_level_symbols():
    assert names(touched([Hunk("m.py", 0, 16, 0, 0)])) == [
        ("Box", False),
        ("free", False),
    ]


def test_a_deleted_function_is_reported_by_name():
    changes = touched([Hunk("m.py", 11, 0, 11, 4)], old=lambda hunk: ["gone"])
    assert changes == [Changed(None, "m.py", True, "gone")]


def test_a_deletion_inside_a_body_maps_to_the_enclosing_symbol():
    assert names(touched([Hunk("m.py", 3, 0, 3, 1)])) == [("get", False)]


def test_two_hunks_in_one_symbol_collapse():
    hunks = [Hunk("m.py", 2, 1, 2, 1), Hunk("m.py", 3, 1, 3, 1)]
    assert names(touched(hunks)) == [("get", False)]
