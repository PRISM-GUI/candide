import pathlib

from candide.core.output import OutputEvent
from candide.ui.console_log import MAX_LINES, ConsoleLog


class FakeDocument:
    def __init__(self):
        self.calls = []

    def append(self, lines, max_lines=0):
        self.calls.append(("append", list(lines), max_lines))

    def clear(self):
        self.calls.append(("clear",))

    @property
    def appended(self):
        return [line for call in self.calls if call[0] == "append" for line in call[1]]


def make(tmp_path: pathlib.Path):
    (tmp_path / "a.c").write_text("x")
    doc = FakeDocument()
    return doc, ConsoleLog(doc, lambda: [tmp_path], tmp_path)


def event(kind, **fields):
    return OutputEvent(1, kind, **fields)


def test_start_clears_and_writes_the_command_dim(tmp_path):
    doc, log = make(tmp_path)
    log.apply(event("start", title="ninja"))
    assert doc.calls == [("clear",), ("append", [("$ ninja", [(0, 7, "dim")])], MAX_LINES)]


def test_a_batch_is_one_append(tmp_path):
    doc, log = make(tmp_path)
    log.apply(event("lines", lines=("a", "b", "c")))
    assert [c[0] for c in doc.calls] == ["append"]
    assert [text for text, _ in doc.appended] == ["a", "b", "c"]
    assert doc.calls[0][2] == MAX_LINES


def test_colour_carries_across_batches_of_one_run(tmp_path):
    doc, log = make(tmp_path)
    log.apply(event("start", title="t"))
    log.apply(event("lines", lines=("\x1b[31mred",)))
    log.apply(event("lines", lines=("still",)))
    assert doc.appended[-1][1] == [(0, 5, "ansi_red")]


def test_a_new_run_resets_colour(tmp_path):
    doc, log = make(tmp_path)
    log.apply(event("start", title="t"))
    log.apply(event("lines", lines=("\x1b[31mred",)))
    log.apply(event("start", title="t"))
    log.apply(event("lines", lines=("plain",)))
    assert doc.appended[-1][1] == []


def test_link_offsets_are_utf8_bytes(tmp_path):
    doc, log = make(tmp_path)
    log.write(["é a.c:1:1: error: x"])
    links = [s for s in doc.appended[0][1] if s[2] == "link"]
    assert links and links[0][0] == 3 and links[0][3].endswith("a.c:0:0")


def test_finish_tone_styles_the_summary(tmp_path):
    doc, log = make(tmp_path)
    log.apply(event("finish", summary="failed", tone="error"))
    assert doc.appended == [("failed", [(0, 6, "ansi_bright_red")])]


def test_error_tone_does_not_override_own_colours(tmp_path):
    doc, log = make(tmp_path)
    log.write(["\x1b[32mok"], tone="error")
    assert doc.appended == [("ok", [(0, 2, "ansi_green")])]


def osc8(url, text):
    return f"\x1b]8;;{url}\x1b\\{text}\x1b]8;;\x1b\\"


def test_a_file_url_link_becomes_a_path_link(tmp_path):
    doc, log = make(tmp_path)
    log.write([osc8((tmp_path / "a.c").as_uri(), "a.c")])
    assert doc.appended == [("a.c", [(0, 3, "link", "a.c:0:0")])]


def test_a_file_url_outside_the_workspace_keeps_its_absolute_path(tmp_path):
    (tmp_path / "workspace").mkdir()
    outside = tmp_path / "hostname"
    outside.write_text("me\n")
    doc, log = make(tmp_path / "workspace")
    log.write([osc8(outside.as_uri(), "host")])
    assert doc.appended == [("host", [(0, 4, "link", f"{outside.as_posix()}:0:0")])]


def test_a_file_url_to_a_missing_file_is_no_link(tmp_path):
    doc, log = make(tmp_path)
    log.write([osc8("file:///nope/missing.c", "x")])
    assert doc.appended == [("x", [])]


def test_another_url_is_dropped_and_the_found_link_stays(tmp_path):
    doc, log = make(tmp_path)
    log.write([osc8("http://x", "a.c:1:1")])
    assert doc.appended == [("a.c:1:1", [(0, 7, "link", "a.c:0:0")])]


def test_rows_past_the_cap_are_never_styled(tmp_path, monkeypatch):
    doc, log = make(tmp_path)
    styled = []
    monkeypatch.setattr("candide.ui.console_log.find_links", lambda text, *args: styled.append(text) or [])
    log.write_rows([(str(i), "normal") for i in range(MAX_LINES * 4)])
    assert len(styled) == MAX_LINES
    assert doc.appended[-1][0] == str(MAX_LINES * 4 - 1)


def test_clear_clears(tmp_path):
    doc, log = make(tmp_path)
    log.clear()
    assert doc.calls == [("clear",)]


def test_late_lines_of_an_old_run_are_dropped(tmp_path):
    doc, log = make(tmp_path)
    log.apply(OutputEvent(1, "start", title="a"))
    log.apply(OutputEvent(2, "start", title="b"))
    before = len(doc.calls)
    log.apply(OutputEvent(1, "lines", lines=("late",)))
    log.apply(OutputEvent(1, "finish", summary="late", tone="error"))
    assert len(doc.calls) == before


def test_concurrent_writes_and_starts_append_whole_batches(tmp_path):
    import threading

    doc, log = make(tmp_path)
    batch = ["\x1b[31ma.c:1:1: x"] * 20
    errors = []

    def hammer(action):
        try:
            for i in range(200):
                action(i)
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=hammer, args=(lambda i: log.write(batch),)),
        threading.Thread(target=hammer, args=(lambda i: log.write(batch),)),
        threading.Thread(target=hammer, args=(lambda i: log.apply(OutputEvent(i, "start", title="t")),)),
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    writes = [c[1] for c in doc.calls if c[0] == "append" and len(c[1]) == 20]
    assert len(writes) == 400
    assert all(len(spans) == 2 for b in writes for _, spans in b)


def test_bases_is_called_once_per_batch(tmp_path):
    doc = FakeDocument()
    calls = []
    log = ConsoleLog(doc, lambda: calls.append(1) or [tmp_path], tmp_path)
    log.write(["a", "b", "c"])
    assert len(calls) == 1


def test_link_offsets_after_an_astral_character(tmp_path):
    doc, log = make(tmp_path)
    log.write(["😀 a.c:1:1: error: x"])
    assert [s[0] for s in doc.appended[0][1] if s[2] == "link"] == [5]


def test_link_offsets_after_a_combining_character(tmp_path):
    doc, log = make(tmp_path)
    log.write(["é a.c:1:1: error: x"])
    assert [s[0] for s in doc.appended[0][1] if s[2] == "link"] == [4]


def test_tone_on_empty_text_adds_no_span(tmp_path):
    doc, log = make(tmp_path)
    log.write([""], tone="error")
    assert doc.appended == [("", [])]


def test_write_rows_groups_equal_tones_into_one_append(tmp_path):
    doc, log = make(tmp_path)
    log.write_rows([("a", "normal"), ("b", "normal"), ("c", "error")])
    assert [len(call[1]) for call in doc.calls] == [2, 1]
    assert doc.appended[2][1] == [(0, 1, "ansi_bright_red")]


def test_a_colour_opened_before_the_lines_shown_goes_on(tmp_path):
    doc, log = make(tmp_path)
    log.write(["\x1b[31mred", *["plain"] * MAX_LINES])
    assert doc.appended[0] == ("plain", [(0, 5, "ansi_red")])
    log.write(["\x1b[0mdone", *["plain"] * MAX_LINES])
    assert doc.appended[-1] == ("plain", [])
