import pathlib

from candide.plugins.build_model import BuildModel, Option, Target, Test, TestResult
from candide.ui.meson_panel import Items, OptionsTable, folder_summary, target_labels, result_labels

OPTIONS = (
    Option("prefix", "directory", "string", "/usr/local"),
    Option("b_lto", "base", "boolean", False),
    Option("docs", "user", "feature", "auto", ("enabled", "disabled", "auto"), "Build the docs"),
    Option("buildtype", "core", "combo", "debug", ("plain", "debug", "release")),
    Option("cpp_args", "compiler", "array", ("-O1", "-g")),
)


def _table(options=OPTIONS):
    calls = []
    table = OptionsTable(lambda name, value: calls.append((name, value)))
    table.show(options)
    return table, calls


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
    assert calls == [("b_lto", "true")]


def test_an_edit_configures_the_option():
    table, calls = _table()
    value = _column(table, "Value")

    assert table.set_cell(_rows(table, "Option").index("cpp_args"), value, "-O2") is True
    assert calls == [("cpp_args", "-O2")]


def test_a_value_not_among_the_choices_is_refused():
    table, calls = _table()
    value = _column(table, "Value")
    buildtype = _rows(table, "Option").index("buildtype")

    assert table.set_cell(buildtype, value, "fast") is False
    assert table.set_cell(_rows(table, "Option").index("b_lto"), value, "yes") is False
    assert calls == []
    assert table.set_cell(buildtype, value, "release") is True
    assert calls == [("buildtype", "release")]


def test_items_run_their_action_when_activated():
    ran = []
    items = Items()
    items.show(["a", "b"], [lambda: ran.append("a"), lambda: ran.append("b")])

    assert [items.label(items.root_at(i)) for i in range(items.root_count())] == ["a", "b"]
    assert not items.has_children(items.root_at(0))
    items.activate(items.root_at(1))
    assert ran == ["b"]


def test_labels_show_the_target_type_and_the_last_result():
    model = BuildModel(
        folder=pathlib.Path("/p/builddir"),
        targets=(Target("app", "executable", "app@exe", ("app",)),),
        tests=(Test("basic", ()), Test("slow", ())),
        results=(TestResult("basic", "FAIL", 1.25),),
    )

    assert target_labels(model) == ["app  (executable)"]
    assert result_labels(model) == ["basic  FAIL 1.25 s", "slow"]


def test_the_summary_names_the_folder_and_its_machine_files():
    model = BuildModel(
        folder=pathlib.Path("/p/builddir"),
        native_files=("/x/gcc.ini", "/x/ccache.ini"),
        cross_files=("/x/arm.ini",),
    )

    assert folder_summary(model) == "builddir  ·  native: gcc.ini, ccache.ini  ·  cross: arm.ini"
    assert folder_summary(BuildModel(folder=pathlib.Path("/p/b"))) == "b"
    assert folder_summary(None) == "No Meson build folder"


def test_subproject_options_come_after_the_project_s_own():
    table, _ = _table(
        (
            Option("fmt:tests", "user", "boolean", False),
            Option("benchmarks", "user", "boolean", True),
            Option("buildtype", "core", "combo", "debug", ("debug", "release")),
        )
    )

    assert _rows(table, "Option") == ["benchmarks", "buildtype", "fmt:tests"]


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


def test_an_executable_target_gets_a_run_item_and_the_others_none():
    from candide.ui.meson_panel import target_menu

    targets = (
        Target("hello", "executable", "id1", ("hello",)),
        Target("lib", "static library", "id2", ("liblib.a",)),
    )
    assert target_menu(targets, 0) == ["Run"]
    assert target_menu(targets, 1) is None
    assert target_menu(targets, None) is None
