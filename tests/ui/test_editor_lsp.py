import concurrent.futures
import os
import time

from candide.core.code_model import CodeModel, Completion
from candide.core.documents import Documents
from candide.core.facts import Fact
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.workspace import Workspace
from candide.ui.editor_lsp import (
    EditorLsp,
    byte_position,
    completion_items,
    is_outside,
    location_at,
    mark_kind,
    marks_of,
)


def _range(line, start, end_line, end):
    return Range(Position(line, start), Position(end_line, end))


def _diagnostic(range_, severity, message):
    return Fact(
        kind="diagnostic",
        location=Location("a.py", range_),
        source="lsp:python",
        version=0,
        message=message,
        data={"severity": severity},
    )


def test_a_byte_offset_becomes_a_utf16_location():
    text = "x = 1\né = 2\n"

    assert location_at("a.py", text, 1, 2) == Location("a.py", _range(1, 1, 1, 1))


def test_a_position_past_the_last_line_reads_an_empty_line():
    assert location_at("a.py", "x", 5, 3) == Location("a.py", _range(5, 0, 5, 0))


def test_a_utf16_position_becomes_a_block_and_byte():
    assert byte_position("x\n😀y\n", Position(1, 2)) == (1, 4)


def test_severities_map_to_mark_kinds():
    assert mark_kind("error") == "error"
    assert mark_kind("warning") == "warning"
    assert mark_kind("hint") == "info"
    assert mark_kind("") == "info"


def test_diagnostics_become_byte_marks():
    text = "é = undefined\n"
    facts = [_diagnostic(_range(0, 4, 0, 13), "error", "undefined name")]

    assert marks_of(text, facts) == [(0, 5, 14, "error", "undefined name")]


def test_a_mark_spanning_lines_ends_with_its_first_line():
    text = "def f(\n    x):\n"
    facts = [_diagnostic(_range(0, 4, 1, 6), "warning", "odd")]

    assert marks_of(text, facts) == [(0, 4, 6, "warning", "odd")]


def test_the_worst_of_one_place_is_the_last():
    facts = [_diagnostic(_range(0, 0, 0, 1), severity, severity) for severity in ("error", "hint", "warning")]
    assert [mark[3] for mark in marks_of("x\n", facts)] == ["info", "warning", "error"]


def test_a_fact_without_data_is_info():
    fact = Fact(
        kind="diagnostic",
        location=Location("a.py", _range(0, 0, 0, 1)),
        source="s",
        version=0,
        message="m",
    )

    assert marks_of("x\n", [fact]) == [(0, 0, 1, "info", "m")]


def test_an_absolute_path_is_outside_the_workspace():
    assert is_outside(os.path.abspath("/usr/lib/python3/os.py"))
    assert not is_outside("src/a.py")


class _Provider:
    def __init__(self):
        self.hovers = []
        self.pending = []

    def hover_async(self, loc):
        self.hovers.append(loc)
        future = concurrent.futures.Future()
        self.pending.append(future)
        return future

    def completions_async(self, loc):
        future = concurrent.futures.Future()
        self.pending.append(future)
        return future


class _Document:
    def __init__(self):
        self.hover_refreshes = 0
        self.completion_refreshes = 0
        self.about_refreshes = 0

    def refresh_hover(self):
        self.hover_refreshes += 1

    def refresh_completion(self):
        self.completion_refreshes += 1

    def refresh_completion_about(self):
        self.about_refreshes += 1


def _lsp(tmp_path):
    (tmp_path / "a.py").write_text("import os\nos.pa\n", encoding="utf-8")
    documents = Documents(Languages.load_builtin(), Workspace(tmp_path))
    documents.open("a.py")
    model = CodeModel(documents)
    provider = _Provider()
    model.add_provider("python", provider)
    posted = []
    return EditorLsp(model, documents, posted.append), provider, documents, posted


def test_hover_asks_once_then_answers_from_the_cache(tmp_path):
    lsp, provider, _documents, posted = _lsp(tmp_path)
    document = _Document()

    assert lsp.hover("a.py", document, 1, 1) is None
    assert lsp.hover("a.py", document, 1, 1) is None
    assert len(provider.hovers) == 1
    assert provider.hovers[0] == Location("a.py", _range(1, 1, 1, 1))

    provider.pending[0].set_result("module os")
    assert document.hover_refreshes == 0
    for call in posted:
        call()

    assert document.hover_refreshes == 1
    assert lsp.hover("a.py", document, 1, 1) == "module os"
    assert len(provider.hovers) == 1


def test_completions_are_converted_to_editor_items(tmp_path):
    lsp, provider, _documents, posted = _lsp(tmp_path)
    document = _Document()

    assert lsp.completions("a.py", document, 1, 5) == []
    provider.pending[0].set_result(
        [Completion("path", "", "module"), Completion("join", "join($1)$0", "str", snippet=True, replaces=_range(1, 2, 1, 5))]
    )
    for call in posted:
        call()

    assert document.completion_refreshes == 1
    assert lsp.completions("a.py", document, 1, 5) == [
        ("path", "path", "module", False, None, False),
        ("join", "join($1)$0", "str", True, (3, 0), False),
    ]


def test_what_a_completion_is_is_asked_for_once(tmp_path):
    lsp, provider, _documents, posted = _lsp(tmp_path)
    document, asked = _Document(), []

    def about(path, completion):
        asked.append((path, completion.label))
        provider.pending.append(concurrent.futures.Future())
        return provider.pending[-1]

    def run():
        while posted:
            posted.pop(0)()

    provider.completion_about_async = about
    lsp.completions("a.py", document, 1, 5)
    provider.pending[0].set_result([Completion("path", about="A *module*."), Completion("join", about_later=1), Completion("sep")])
    run()
    lsp.completions("a.py", document, 1, 5)
    said = lambda label: lsp.about("a.py", document, (label, label, "", False))  # noqa: E731
    assert (said("path"), said("sep"), said("a snippet"), asked) == ("A *module*.", "", "", [])
    assert said("join") == said("join") == "" and asked == [("a.py", "join")]
    provider.pending[-1].set_result("Joins.")
    run()
    assert document.about_refreshes == 1 and said("join") == "Joins." and len(asked) == 1


def test_what_a_completion_replaces_is_counted_in_bytes_from_the_caret():
    def around(*places):
        return completion_items([Completion("a", replaces=_range(*places))], '\nd["é𝄞k"]', 1, 10)[0][4]

    assert around(1, 2, 1, 8) == (8, 1)
    assert around(1, 7, 1, 7) == (0, 0)
    assert around(1, 8, 1, 8) is None  # not at the caret
    assert around(0, 0, 1, 8) is None  # two lines


def test_forget_drops_the_cache(tmp_path):
    lsp, provider, _documents, posted = _lsp(tmp_path)
    document = _Document()
    lsp.hover("a.py", document, 0, 0)
    provider.pending[0].set_result("import")
    for call in posted:
        call()

    lsp.forget()

    assert lsp.hover("a.py", document, 0, 0) is None
    assert len(provider.hovers) == 2


def test_a_new_version_asks_again(tmp_path):
    lsp, provider, documents, posted = _lsp(tmp_path)
    document = _Document()
    lsp.hover("a.py", document, 0, 0)
    provider.pending[0].set_result("import")
    for call in posted:
        call()

    documents.change("a.py", "import os\nos.pat\n")

    assert lsp.hover("a.py", document, 0, 0) is None
    assert len(provider.hovers) == 2


def test_a_failed_request_answers_nothing(tmp_path):
    lsp, provider, _documents, posted = _lsp(tmp_path)
    document = _Document()
    lsp.hover("a.py", document, 0, 0)
    provider.pending[0].set_exception(RuntimeError("server died"))
    for call in posted:
        call()

    assert lsp.hover("a.py", document, 0, 0) is None
    assert len(provider.hovers) == 1


def test_a_closed_file_answers_nothing(tmp_path):
    lsp, provider, documents, _posted = _lsp(tmp_path)
    documents.close("a.py")

    assert lsp.hover("a.py", _Document(), 0, 0) is None
    assert provider.hovers == []


def test_a_path_climbing_out_with_dotdot_is_outside_the_workspace():
    # A server's URI like file:///project/../etc/x becomes "../etc/x": never written, never opened.
    assert is_outside("../etc/x")
    assert is_outside("a/../../x")
    assert not is_outside("a/../b.py")
    assert not is_outside("src/a.py")


def test_the_marks_of_a_long_text_with_many_problems_come_at_once():
    """Each cut the whole text into lines: 5 s."""
    text = "a = 1  # a line of a usual length, more or less\n" * 8000
    facts = [_diagnostic(_range(line, 0, line, 1), "warning", "no") for line in range(0, 8000, 2)]
    started = time.process_time()
    assert len(marks_of(text, facts)) == 4000
    assert time.process_time() - started < 0.5
