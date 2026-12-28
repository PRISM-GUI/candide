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
        extent=Range(Position(start, 0), Position(end + 1, 0)),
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


def test_a_range_ending_at_column_zero_stops_before_that_line():
    assert touched([Hunk("m.py", 10, 1, 10, 1)]) == []
    assert names(touched([Hunk("m.py", 9, 1, 9, 1)])) == [("put", False)]


def test_a_removed_line_that_looks_like_a_file_header_is_a_body_line():
    text = (
        "diff --git a/a.sql b/a.sql\n--- a/a.sql\n+++ b/a.sql\n"
        "@@ -1 +0,0 @@\n--- sql comment\n@@ -4,0 +4 @@\n+++ plus\n"
        "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n"
        "@@ -2 +2 @@\n-x\n+y\n"
        "@@ -5,0 +6 @@\n+z\n"
    )
    assert parse_hunks(text) == [
        Hunk("a.sql", 0, 0, 0, 1),
        Hunk("a.sql", 3, 1, 4, 0),
        Hunk("b.py", 1, 1, 1, 1),
        Hunk("b.py", 5, 1, 5, 0),
    ]


def test_a_path_with_a_space_loses_the_trailing_tab():
    text = "diff --git a/a b.py b/a b.py\n--- a/a b.py\t\n+++ b/a b.py\t\n@@ -1 +1 @@\n-x\n+y\n"
    assert [h.path for h in parse_hunks(text)] == ["a b.py"]


def test_a_path_that_git_quoted_is_read_back():
    text = 'diff --git "a/caf\\303\\251.c" "b/caf\\303\\251.c"\n--- "a/caf\\303\\251.c"\n+++ "b/caf\\303\\251.c"\n@@ -1 +1 @@\n-x\n+y\n'
    assert [h.path for h in parse_hunks(text)] == ["caf\u00e9.c"]


def test_deleted_definitions_names_the_headers_in_the_removed_lines():
    from candide.core.changed_symbols import deleted_definitions

    old = (
        "import os\n\n"
        "def gone(a):\n    return a\n\n"
        "class Old:\n    pass\n"
        "int Foo::bar(int x) const {\n  return x;\n}\n"
        "    if (x) {\n"
    )
    hunk = Hunk("a.py", 0, 0, 2, 9)
    assert deleted_definitions(old, hunk) == ["gone", "Old", "bar"]


def test_deleted_definitions_ignores_lines_outside_the_hunk():
    from candide.core.changed_symbols import deleted_definitions

    old = "def kept():\n    pass\ndef gone():\n    pass\n"
    assert deleted_definitions(old, Hunk("a.py", 2, 0, 2, 2)) == ["gone"]
    assert deleted_definitions(None, Hunk("a.py", 2, 0, 2, 2)) == []


def test_a_hostile_long_line_is_processed_quickly():
    import time

    from candide.core.changed_symbols import deleted_definitions

    for line in ("a " * 25000 + "(", "a " * 25000 + "(" + ")" * 100, "(" * 50000):
        started = time.process_time()
        assert deleted_definitions(line + "\n", Hunk("a.py", 0, 0, 0, 1)) == []
        assert time.process_time() - started < 0.5


def test_a_big_new_file_with_thousands_of_functions_maps_quickly():
    import time

    functions = [sym(f"f{i}", "function", 4 * i, 4 * i + 2) for i in range(5000)]
    started = time.process_time()
    found = symbols_touched([Hunk("m.py", 0, 20000, 0, 0)], lambda path: functions, lambda hunk: [])
    assert len(found) == 5000
    assert time.process_time() - started < 2


def test_many_small_hunks_in_a_big_file_map_quickly():
    import time

    functions = [sym(f"f{i}", "function", 4 * i, 4 * i + 2) for i in range(5000)]
    hunks = [Hunk("m.py", 4 * i + 1, 1, 4 * i + 1, 1) for i in range(5000)]
    started = time.process_time()
    found = symbols_touched(hunks, lambda path: functions, lambda hunk: [])
    assert len(found) == 5000
    assert time.process_time() - started < 2


def test_a_hunk_inside_a_nested_method_still_maps_to_the_method():
    found = touched([Hunk("m.py", 2, 1, 2, 1), Hunk("m.py", 13, 1, 13, 1)])
    assert [c.name for c in found] == ["get", "free"]


def test_symbols_touched_stops_when_told_and_keeps_what_it_has():
    hunks = [Hunk("m.py", 2, 1, 2, 1), Hunk("m.py", 13, 1, 13, 1)]
    calls = iter([False, True])
    found = symbols_touched(hunks, lambda path: SYMBOLS, lambda hunk: [], stop=lambda: next(calls))
    assert [c.name for c in found] == ["get"]
