import json
import pathlib

import pytest

from candide.core.build_progress import how_far
from candide.core.location import Position, Range
from candide.plugins.cargo_messages import Messages

ROOT = pathlib.Path("/work/demo")


def _span(file="src/lib.rs", line=5, start=9, end=15, text="    let x = 1;", **more):
    return {"file_name": file, "line_start": line, "line_end": line, "column_start": start, "column_end": end, "is_primary": True,
            "text": [{"text": text}], "label": None, "expansion": None, "suggested_replacement": None, **more}


def _message(message="unused variable: `x`", level="warning", spans=(), children=(), code="unused_variables"):
    return json.dumps({"reason": "compiler-message", "message": {
        "message": message, "level": level, "spans": list(spans), "children": list(children),
        "code": {"code": code} if code else None, "rendered": f"\x1b[33m{level}\x1b[0m: {message}\n --> here\n\n"}})


def _read(*lines, failed=False):
    messages = Messages(ROOT, ROOT)
    shown = [each for line in lines for each in messages.read(line)]
    return messages, shown, messages.problems(failed, shown)


def test_a_problem_shows_as_rustc_prints_it_and_is_kept_once():
    help = {"message": "try this", "spans": [_span(suggested_replacement="_x")]}
    line = _message(spans=[_span()], children=[{"message": "on by default", "spans": []}, help])
    _messages, shown, [fact] = _read(line, line)  # the library, and again for its tests
    assert shown[0] == "\x1b[33mwarning\x1b[0m: unused variable: `x`"
    assert (fact.location.path, fact.location.range) == ("src/lib.rs", Range(Position(4, 8), Position(4, 14)))
    assert fact.message == "unused variable: `x` [unused_variables]"
    assert fact.data == {"severity": "warning", "column": 8, "notes": ["on by default", "src/lib.rs:5:9: try this: `_x`"]}


def test_rustc_counts_letters_and_the_editor_not():
    _messages, _shown, [fact] = _read(_message(spans=[_span(start=6, end=7, text='"\U0001F680é" + x')]))
    assert fact.location.range.start == Position(4, 6)


def test_a_macro_of_somebody_else_is_shown_where_the_project_calls_it():
    ours = _span(line=9)
    theirs = _span("/home/me/.cargo/registry/src/x/lib.rs", 100, expansion={"span": ours})
    _messages, _shown, [fact] = _read(_message("bad", "error", [theirs], code=None))
    assert (fact.location.path, fact.location.range.start.line) == ("src/lib.rs", 8)


def test_the_last_words_of_rustc_are_no_problem():
    assert _read(_message("aborting due to 1 previous error", "error", code=None), _message("1 warning emitted", code=None))[2] == []
    assert _read(_message("For more information about this error", "failure-note", code=None))[2] == []


def test_what_cargo_itself_says_counts_when_it_failed():
    text = ["error: failed to parse manifest", " --> Cargo.toml:5:3"]
    assert _read(*text)[2] == []
    [fact] = _read(*text, failed=True)[2]
    assert (fact.location.path, fact.location.range.start, fact.message) == ("Cargo.toml", Position(4, 2), "failed to parse manifest")
    [fact] = _read("error: failed to run custom build command for `x v1`", failed=True)[2]
    assert (fact.location.path, fact.location.range.start.line) == ("Cargo.toml", 0)
    assert _read("error: test failed, to rerun pass `--lib`", "error: 1 target failed:", failed=True)[2] == []


FAILED = "error: failed to run custom build command for `x v1 (/p)`"


@pytest.mark.parametrize(("said", "path", "line", "message"), [
    (["  --- stderr", "", "  thread 'main' (42) panicked at build.rs:43:29:", "  no protoc here", "  note: run"], "build.rs", 42, "no protoc here"),
    (["  thread 'main' panicked at 'no protoc', crates/a/build.rs:2:5"], "crates/a/build.rs", 1, "no protoc"),
    (["  thread 'main' (4) panicked at /home/me/.cargo/registry/src/x/build.rs:4:2:", "  no lib"], "Cargo.toml", 0, "the build script of x failed: no lib"),
    (["  --- stdout", "  cargo:rerun", "  --- stderr", "  error occurred in cc-rs: no compiler"], "Cargo.toml", 0, "the build script of x failed: error occurred in cc-rs: no compiler"),
])
def test_what_a_build_script_says_is_the_problem(said, path, line, message):
    [fact] = _read(FAILED, "", "Caused by:", *said, failed=True)[2]
    assert (fact.location.path, fact.location.range.start.line, fact.message) == (path, line, message)


def test_a_test_that_prints_the_same_is_only_text():
    for line in ('{"reason": 1', '{"reason":"compiler-message","message":3}', '{"reason":"compiler-message"}'):
        assert _read(line)[1] == [line]


def test_what_was_made_is_known():
    made = json.dumps({"reason": "compiler-artifact", "fresh": False, "executable": "/t/debug/demo", "target": {}})
    messages, shown, _found = _read(made, json.dumps({"reason": "build-finished", "success": True}))
    assert shown == [] and messages.compiled and list(messages.programs) == [pathlib.Path("/t/debug/demo")]


def _bar(done):
    return f"\x1b[1m\x1b[96m    Building\x1b[0m [====>      ] {done}/80: serde, tokio…\r"


def test_cargos_count_is_before_the_line_of_a_crate_that_starts():
    compiling = "\x1b[1m\x1b[92m   Compiling\x1b[0m serde v1.0"
    made = json.dumps({"reason": "compiler-artifact", "fresh": False, "executable": None})
    messages, shown, _ = _read(compiling, _bar(11) + _bar(12) + "\x1b[K" + made, _bar(12) + "\x1b[K" + compiling, compiling, "a\rprinted by a test")
    assert messages.compiled
    assert shown == [compiling, "[12/80] " + compiling, "[12/80] " + compiling, "a\rprinted by a test"]
    assert how_far(shown).text == "12 of 80"


def test_a_message_behind_a_bar_drawn_in_another_way_is_read():
    messages = Messages(ROOT, ROOT)
    made = json.dumps({"reason": "compiler-artifact", "fresh": False, "executable": "/p/demo"}, separators=(",", ":"))
    assert messages.read("\x1b[?25l   Building [=>  ] 1/2\x1b[K" + made) == [] and messages.compiled and messages.programs


@pytest.mark.parametrize("line", ['retry: {"reason":"timeout"}', 'x {"reason":"build-finished"', 'said {"reason":"compiler-message","message":3}'])
def test_what_a_program_prints_alike_is_shown_whole(line):
    assert Messages(ROOT, ROOT).read(line) == [line]
