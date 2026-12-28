from candide.ui.diagnostic_hover import diagnostic_rows, hover_text, line_text


def _row(
    start_line, start_char, end_line, end_char, message, severity="warning", source=""
):
    return {
        "start_line": start_line,
        "start_char": start_char,
        "end_line": end_line,
        "end_char": end_char,
        "message": message,
        "severity": severity,
        "source": source,
    }


def test_a_position_inside_a_range_shows_the_message_then_the_server_hover():
    rows = [_row(0, 4, 0, 9, "unused name", "warning", "lsp:python")]

    assert hover_text(rows, 0, 5, "(variable) m: int") == (
        "**Warning** (lsp:python): unused name\n\n---\n\n(variable) m: int"
    )


def test_a_position_outside_every_range_shows_the_server_hover_only():
    rows = [_row(0, 4, 0, 9, "unused name")]

    assert hover_text(rows, 0, 9, "server") == "server"
    assert hover_text(rows, 0, 3, "server") == "server"


def test_the_end_of_a_range_is_exclusive():
    rows = [_row(0, 4, 0, 9, "unused name")]

    assert hover_text(rows, 0, 9, None) is None


def test_a_zero_width_range_counts_at_its_position():
    rows = [_row(2, 3, 2, 3, "missing colon", "error")]

    assert hover_text(rows, 2, 3, None) == "**Error**: missing colon"
    assert hover_text(rows, 2, 4, None) is None


def test_two_diagnostics_on_one_span_both_show():
    rows = [
        _row(0, 0, 0, 3, "first", "warning", "a"),
        _row(0, 0, 0, 3, "second", "hint", "b"),
    ]

    assert hover_text(rows, 0, 1, None) == (
        "**Warning** (a): first\n\n**Hint** (b): second"
    )


def test_a_multi_line_range_covers_its_middle_line():
    rows = [_row(0, 4, 2, 2, "spans lines")]

    assert hover_text(rows, 1, 0, None) == "**Warning**: spans lines"
    assert hover_text(rows, 2, 2, None) is None
    assert hover_text(rows, 2, 1, None) == "**Warning**: spans lines"


def test_each_severity_has_its_word():
    rows = [
        _row(0, 0, 0, 1, "e", "error"),
        _row(0, 0, 0, 1, "w", "warning"),
        _row(0, 0, 0, 1, "i", "information"),
        _row(0, 0, 0, 1, "h", "hint"),
    ]

    assert hover_text(rows, 0, 0, None).split("\n\n") == [
        "**Error**: e",
        "**Warning**: w",
        "**Information**: i",
        "**Hint**: h",
    ]


def test_a_message_is_markdown_escaped():
    rows = [_row(0, 0, 0, 1, "use *star* and _under_ and `tick`")]

    assert hover_text(rows, 0, 0, None) == (
        r"**Warning**: use \*star\* and \_under\_ and \`tick\`"
    )


def test_no_diagnostics_and_no_hover_is_none():
    assert hover_text([], 0, 0, None) is None


def test_a_line_shows_every_diagnostic_touching_it():
    rows = [
        _row(0, 4, 0, 9, "on the line", "warning"),
        _row(0, 0, 2, 3, "spans it", "error"),
        _row(1, 5, 1, 6, "elsewhere", "warning"),
    ]

    assert line_text(rows, 0) == (
        "**Warning**: on the line\n\n**Error**: spans it"
    )
    assert line_text(rows, 2) == "**Error**: spans it"


def test_a_range_ending_at_the_start_of_a_line_does_not_touch_it():
    rows = [_row(0, 2, 1, 0, "first line only")]

    assert line_text(rows, 1) is None


def test_a_line_without_diagnostics_shows_nothing():
    assert line_text([_row(3, 0, 3, 1, "far")], 0) is None


def test_what_a_build_says_is_not_called_by_the_name_of_mesons_file():
    from candide.core.facts import Fact, Location, Position, Range

    at = Range(Position(0, 0), Position(0, 0))
    rows = diagnostic_rows([Fact("diagnostic", Location("a.go", at), source, None, source) for source in ("meson.build", "pytest.failures", "clangd")])
    assert [row["source"] for row in rows] == ["build", "test", "clangd"]
