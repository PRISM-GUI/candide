import pathlib

from candide.plugins.build_model import BuildModel, Compiler, Library, Option
from candide.ui.meson_panel import Items, OptionsTable, folder_summary, library_rows

OPTIONS = (
    Option("prefix", "directory", "string", "/usr/local"),
    Option("b_lto", "base", "boolean", False),
    Option("docs", "user", "feature", "auto", ("enabled", "disabled", "auto"), "Build the docs"),
    Option("buildtype", "core", "combo", "debug", ("plain", "debug", "release")),
    Option("cpp_args", "compiler", "array", ("-O1", "-g")),
)


def _table(options=OPTIONS):
    told = []
    table = OptionsTable(lambda: told.append(dict(table.pending)))
    table.show(options)
    return table, told


def _column(table, title):
    return [table.header(col) for col in range(table.column_count())].index(title)


def _rows(table, title):
    col = _column(table, title)
    return [table.cell_text(row, col) for row in range(table.row_count())]


def test_options_are_listed_by_section_the_project_s_own_first():
    table, _ = _table()

    assert _rows(table, "Option") == ["docs", "buildtype", "b_lto", "cpp_args", "prefix"]
    assert _rows(table, "Value") == ["auto", "debug", "false", "-O1,-g", "/usr/local"]
    assert table.about(0) == "docs: Build the docs"
    assert table.about(1) == "" and table.about(99) == ""


def test_only_the_value_is_editable():
    table, _ = _table()

    assert [table.editable(col) for col in range(table.column_count())] == [
        title == "Value" for title in (table.header(col) for col in range(table.column_count()))
    ]


def test_a_boolean_is_a_checkbox():
    table, calls = _table()
    value = _column(table, "Value")
    lto = _rows(table, "Option").index("b_lto")

    assert table.cell_check(lto, value) is False
    assert table.cell_check(0, value) is None
    assert table.cell_check(lto, _column(table, "Option")) is None

    assert table.set_cell(lto, value, "true") is True
    assert calls == [{"b_lto": "true"}] and table.cell_check(lto, value) is True


def test_edits_wait_until_they_are_applied():
    table, told = _table()
    value, names = _column(table, "Value"), _rows(table, "Option")
    flags, kind = names.index("cpp_args"), names.index("buildtype")

    assert table.set_cell(flags, value, "-O2") and table.set_cell(kind, value, "release")
    assert told[-1] == {"cpp_args": "-O2", "buildtype": "release"} and table.cell_text(flags, value) == "-O2"
    assert table.cell_fill(kind, value) and table.cell_fill(names.index("docs"), value) is None and table.cell_fill(kind, 0) is None
    assert table.set_cell(kind, value, "debug") and told[-1] == {"cpp_args": "-O2"}  # back to what it was

    table.show([Option("cpp_args", "compiler", "array", ("-O2",)), OPTIONS[3]])  # it was applied
    assert table.pending == {}
    table.set_cell(0, value, "release")
    table.forget()
    assert table.pending == {} and table.cell_text(0, value) == "debug"


def test_what_somebody_set_is_told_from_the_project_s_defaults():
    table, _ = _table()
    assert table.set_here == []
    table.know_defaults([Option("docs", "user", "feature", "disabled"), Option("buildtype", "core", "combo", "debug"), Option("prefix", "directory", "string", ""), Option("cpp_args", "compiler", "string", "${FLAGS}")])
    assert table.set_here == ["docs", "prefix"]
    assert table.about(0) == "docs: Build the docs. The project\u2019s default is disabled"
    assert table.cell_tooltip(4, 1) == "prefix. The project\u2019s default is empty" and table.cell_fill(0, 1) and not table.cell_fill(1, 1)


def test_a_value_not_among_the_choices_is_refused():
    table, calls = _table()
    value = _column(table, "Value")
    buildtype = _rows(table, "Option").index("buildtype")

    assert table.set_cell(buildtype, value, "fast") is False
    assert table.set_cell(_rows(table, "Option").index("b_lto"), value, "yes") is False
    assert calls == []
    assert table.set_cell(buildtype, value, "release") is True
    assert calls == [{"buildtype": "release"}]


def test_items_run_their_action_when_activated():
    ran = []
    items = Items()
    items.show(["a", "b"], [lambda: ran.append("a"), lambda: ran.append("b")])

    assert [items.label(items.root_at(i)) for i in range(items.root_count())] == ["a", "b"]
    assert not items.has_children(items.root_at(0))
    items.activate(items.root_at(1))
    assert ran == ["b"]


def test_the_summary_tells_how_the_folder_is_set_up():
    model = BuildModel(
        folder=pathlib.Path("/p/builddir"),
        native_files=("/x/gcc.ini", "/x/ccache.ini"),
        cross_files=("/x/arm.ini",),
        options=OPTIONS,
        compilers=(Compiler("C", "gcc", "16.2.1"), Compiler("C++", "gcc", "16.2.1")),
    )

    assert folder_summary(model) == "debug  \u00b7  gcc 16.2.1  \u00b7  native: gcc.ini, ccache.ini  \u00b7  cross: arm.ini"
    assert folder_summary(BuildModel(folder=pathlib.Path("/p/b"))) == ""
    assert folder_summary(None) == "No build folder yet"


def test_libraries_say_where_they_were_found():
    rows = library_rows([Library("fmt", "11.2.0", "pkgconfig"), Library("threads", "", "system"), Library("odd", "", "qmake")])
    assert [(name, note) for name, note, _icon in rows] == [("fmt 11.2.0", "pkg-config"), ("threads", "of the system"), ("odd", "qmake")]


def test_subproject_options_come_after_the_project_s_own():
    table, _ = _table(
        (
            Option("fmt:tests", "user", "boolean", False),
            Option("benchmarks", "user", "boolean", True),
            Option("buildtype", "core", "combo", "debug", ("debug", "release")),
        )
    )

    assert _rows(table, "Option") == ["benchmarks", "buildtype", "fmt:tests"]


def test_the_options_of_a_library_kept_in_a_cmake_project_come_last():
    table, _ = _table([Option(name, "user", "boolean", False) for name in ("BENCHMARK_LTO", "WITH_GPU")])
    assert _rows(table, "Option") == ["BENCHMARK_LTO", "WITH_GPU"]
    table.know_defaults([Option("WITH_GPU", "user", "boolean", False)])
    assert _rows(table, "Option") == ["WITH_GPU", "BENCHMARK_LTO"]


def _choices(table, name):
    row = _rows(table, "Option").index(name)
    return table.cell_choices(row, _column(table, "Value"))


def test_combo_and_feature_values_are_picked_from_a_list():
    table, _ = _table()

    assert _choices(table, "buildtype") == ["plain", "debug", "release"]
    assert _choices(table, "docs") == ["enabled", "disabled", "auto"]


def test_a_boolean_or_a_string_option_has_no_list():
    table, _ = _table()

    assert _choices(table, "b_lto") is None
    assert _choices(table, "prefix") is None


def test_an_array_option_with_choices_has_no_list():
    table, _ = _table((Option("c_args", "compiler", "array", ("-O1",), ("-O1", "-g")),))

    assert _choices(table, "c_args") is None


def test_only_the_value_column_has_a_list():
    table, _ = _table()
    row = _rows(table, "Option").index("buildtype")

    assert table.cell_choices(row, _column(table, "Option")) is None
