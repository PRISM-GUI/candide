"""What Miri says of the tests it ran, read from what it printed: the place of the project, what it found, and its notes."""

from candide.plugins.failing_place import every_failure, what_failed
from candide.plugins.build_model import TestResult
from candide.plugins.meson_jobs import RunResult
from candide.plugins.miri import Found, errors_of, is_from_miri, leaks_of, stopped_at
from candide.plugins.miri_rounds import MiriMessages, in_rounds

# What Miri 0.1.0 printed, in a project at /home/ann/demo whose files are a library, `src/lib.rs`, and one test of its own
# in `tests/other.rs`. The numbers it gives the memory change at each run.
PAST = """\
running 1 test
test tests::reads_past ... error: Undefined Behavior: memory access failed: attempting to access 1 byte, but got alloc61+0x3 which is at or beyond the end of the allocation of size 3 bytes
 --> src/lib.rs:2:14
  |
2 |     unsafe { *v.as_ptr().add(v.len()) }
  |              ^^^^^^^^^^^^^^^^^^^^^^^^ Undefined Behavior occurred here
  |
  = help: this indicates a bug in the program: it performed an invalid operation, and caused Undefined Behavior
  = help: see https://doc.rust-lang.org/nightly/reference/behavior-considered-undefined.html for further information
  = note: this is on thread `tests::reads_pa`
  = note: stack backtrace:
          0: past
              at src/lib.rs:2:14: 2:38
          1: tests::reads_past
              at src/lib.rs:18:34: 18:57

note: some details are omitted, run with `MIRIFLAGS=-Zmiri-backtrace=full` for a verbose backtrace

error: aborting due to 1 previous error

error: test failed, to rerun pass `--lib`
"""
FREED = """\
running 1 test
test uses_freed ... error: Undefined Behavior: memory access failed: alloc38973 has been freed, so this pointer is dangling
 --> tests/other.rs:9:9
  |
9 |         *p
  |         ^^ memory access failed: alloc38973 has been freed, so this pointer is dangling
  |
help: alloc38973 was allocated here:
 --> tests/other.rs:6:14
  |
6 |     let p = Box::into_raw(Box::new(3));
  |              ^^^^^^^^^^^^^^^^^^^^^^^^
help: alloc38973 was deallocated here:
 --> tests/other.rs:8:23
  |
8 |         drop(Box::from_raw(p));
  |                       ^^^^^^
"""
RACE = """\
running 1 test
test tests::e_races ... error: Undefined Behavior: Data race detected between (1) non-atomic write on thread `tests::e_races` and (2) non-atomic read on thread `unnamed-2` at alloc4
  --> src/lib.rs:22:52
22 |         let other = std::thread::spawn(|| unsafe { super::COUNT += 1 });
   |                                                    ^^^^^^^^^^^^^^^^^ (2) just happened here
help: and (1) occurred earlier here
  --> src/lib.rs:23:18
23 |         unsafe { super::COUNT += 1 };
   |                  ^^^^^^^^^^^^^^^^^
   = help: this indicates a bug in the program: it performed an invalid operation, and caused Undefined Behavior
   = note: this is on thread `unnamed-2`
note: the current function got called indirectly due to this code
  --> src/lib.rs:22:21
22 |         let other = std::thread::spawn(|| unsafe { super::COUNT += 1 });
   |                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
"""
FOREIGN = """\
running 1 test
test tests::d_foreign ... error: unsupported operation: can't call foreign function `getlogin` on OS `linux`
  --> src/lib.rs:19:31
19 |     fn d_foreign() { unsafe { super::getlogin(); } }
   |                               ^^^^^^^^^^^^^^^^^ unsupported operation occurred here
   = help: this means the program tried to do something Miri does not support; it does not indicate a bug in the program
   = note: this is on thread `tests::d_foreig`
   = note: stack backtrace:

note: some details are omitted, run with `MIRIFLAGS=-Zmiri-backtrace=full` for a verbose backtrace

error: aborting due to 1 previous error
"""
LEAKED = """\
running 1 test
test tests::b_leaks ... ok

test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 6 filtered out; finished in 0.28s

error: memory leaked: alloc41162 (Rust heap, size: 4, align: 4), allocated here:
  --> src/lib.rs:15:37
15 |     fn b_leaks() { std::mem::forget(Box::new(5)); }
   |                                     ^^^^^^^^^^^
   = note: stack backtrace:

note: some details are omitted, run with `MIRIFLAGS=-Zmiri-backtrace=full` for a verbose backtrace

note: set `MIRIFLAGS=-Zmiri-ignore-leaks` to disable this check

error: aborting due to 1 previous error
"""
DOCUMENTED = """\
   Doc-tests demo

running 1 test
test src/lib.rs - past (line 1) ... FAILED

failures:

---- src/lib.rs - past (line 1) stdout ----
Test executable failed (exit status: 1).

stderr:
error: Undefined Behavior: memory access failed: attempting to access 1 byte, but got alloc2+0x2 which is at or beyond the end of the allocation of size 2 bytes
 --> src/lib.rs:5:14
5 |     unsafe { *v.as_ptr().add(v.len()) }
  |              ^^^^^^^^^^^^^^^^^^^^^^^^ Undefined Behavior occurred here
  = help: this indicates a bug in the program: it performed an invalid operation, and caused Undefined Behavior
  = help: see https://doc.rust-lang.org/nightly/reference/behavior-considered-undefined.html for further information
  = note: stack backtrace:

note: some details are omitted, run with `MIRIFLAGS=-Zmiri-backtrace=full` for a verbose backtrace

error: aborting due to 1 previous error

error: doctest failed, to rerun pass `--doc`
"""
IN_THE_LIBRARY = """\
running 5 tests
test tests::fine ... ok
test tests::leaks ... ok
test tests::reads_a_file ... error: unsupported operation: `open` not available when isolation is enabled
    --> /home/coder/.rustup/toolchains/nightly-x86_64-unknown-linux-gnu/lib/rustlib/src/rust/library/std/src/sys/fs/unix.rs:1291:36
     |
1291 |         let fd = cvt_r(|| unsafe { open64(path.as_ptr(), flags, opts.mode as c_int) })?;
     |                                    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ unsupported operation occurred here
     |
     = help: set `MIRIFLAGS=-Zmiri-disable-isolation` to disable isolation;
     = help: or set `MIRIFLAGS=-Zmiri-isolation-error=warn` to make Miri return an error code from isolated operations (if supported for that operation) and continue with a warning
     = note: this is on thread `tests::reads_a_`
     = note: stack backtrace:
             0: std::sys::fs::unix::File::open_c::{closure#0}
                 at /home/coder/.rustup/toolchains/nightly-x86_64-unknown-linux-gnu/lib/rustlib/src/rust/library/std/src/sys/fs/unix.rs:1291:36: 1291:84
             13: tests::reads_a_file
                 at src/lib.rs:24:25: 24:62
             14: tests::reads_a_file::{closure#0}
                 at src/lib.rs:24:22: 24:22
"""


def _place_of(file, line):
    path = file.removeprefix("/home/ann/demo/")
    return (path, line - 1) if path in ("src/lib.rs", "tests/other.rs") else None


def test_where_it_read_past_the_end_of_the_memory():
    said = "memory access failed: attempting to access 1 byte, but got byte 3 of it, which is at or beyond the end of the allocation of size 3 bytes"
    assert errors_of(PAST.splitlines(), _place_of) == [Found(("src/lib.rs", 1), said, [])]
    stopped = stopped_at(PAST.splitlines())
    assert (stopped.test, stopped.said, stopped.unsupported) == ("tests::reads_past", said, False)
    assert stopped.output.startswith("error: Undefined Behavior: ") and "aborting" not in stopped.output


def test_memory_that_was_freed_and_used():
    [found] = errors_of(FREED.splitlines(), _place_of)
    assert found == Found(
        ("tests/other.rs", 8), "memory access failed: that memory has been freed, so this pointer is dangling",
        ["tests/other.rs:6:1: it was allocated here", "tests/other.rs:8:1: it was deallocated here"],
    )


def test_a_race_says_where_the_other_access_was():
    [found] = errors_of(RACE.splitlines(), _place_of)
    assert found.place == ("src/lib.rs", 21)
    assert found.notes == ["src/lib.rs:23:1: (1) occurred earlier here", "src/lib.rs:22:1: it was called from here"]


def test_what_miri_cannot_run_is_no_fault_of_the_program():
    assert errors_of(FOREIGN.splitlines(), _place_of) == []
    stopped = stopped_at(FOREIGN.splitlines())
    assert (stopped.test, stopped.unsupported) == ("tests::d_foreign", True)
    assert stopped.said == "can't call foreign function `getlogin` on OS `linux`"


def test_memory_that_was_never_freed_belongs_to_no_test():
    [found] = leaks_of(LEAKED.splitlines(), _place_of)
    assert found == Found(("src/lib.rs", 14), "memory never freed (Rust heap, size: 4, align: 4)", [])
    assert stopped_at(LEAKED.splitlines()) is None  # they all ran
    assert leaks_of(PAST.splitlines(), _place_of) == []


def test_a_test_of_the_documentation():
    [found] = errors_of(DOCUMENTED.splitlines(), _place_of)
    assert found.place == ("src/lib.rs", 4)
    assert stopped_at(DOCUMENTED.splitlines()) is None  # each is a program of its own


def test_a_place_in_the_library_of_rust_is_the_line_that_called_it():
    in_the_library = IN_THE_LIBRARY.replace("unsupported operation: ", "Undefined Behavior: ")
    [found] = errors_of(in_the_library.splitlines(), _place_of)
    assert found.place == ("src/lib.rs", 23)


def test_a_test_that_prints_before_it_stops_and_one_that_should_panic():
    printed = ["test tests::a - should panic ... error: Undefined Behavior: it is wrong", "--> src/lib.rs:3:1"]
    assert stopped_at(printed).test == "tests::a"


def test_what_a_test_wrote_itself_may_stand_before_it():
    printed = ["test a ... ok", "test prints ... direct", "error: Undefined Behavior: it is wrong", "--> src/lib.rs:3:1"]
    assert stopped_at(printed).test == "prints"
    assert stopped_at(["test a ... ok", *printed[2:]]) is None
    assert stopped_at(["test a ... said", "error: what the test wrote", "ok"]) is None


def test_the_error_of_a_crate_stays_when_the_next_one_is_fine(tmp_path):
    messages = MiriMessages(tmp_path, tmp_path)
    [broken] = messages.problems(True, ["error[E0308]: mismatched types", " --> a/src/lib.rs:1:21", "error: aborting due to 1 previous error"])
    assert (broken.location.path, broken.message) == ("a/src/lib.rs", "mismatched types")
    assert messages.problems(False, ["test b ... ok"]) == [broken]


def test_what_the_compiler_and_cargo_say_is_not_miri_s():
    compiled = ["error: cannot find value `x` in this scope", "--> src/lib.rs:3:1", "error: could not compile `demo` (lib test) due to 1 previous error"]
    assert errors_of(compiled, _place_of) == [] and stopped_at(compiled) is None and not is_from_miri(compiled)
    failed = ["running 1 test", "test tests::wrong ... FAILED", "error: test failed, to rerun pass `--lib`"]
    assert errors_of(failed, _place_of) == [] and stopped_at(failed) is None and not is_from_miri(failed)
    assert all(map(is_from_miri, (PAST.splitlines(), FOREIGN.splitlines(), LEAKED.splitlines())))


def test_the_failure_of_a_test_has_miri_s_words_and_notes(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/other.rs").write_text("\n" * 12)
    result = TestResult("tests/other.rs::uses_freed", "FAIL", 0.0, stopped_at(FREED.splitlines()).output)
    [(place, said, notes)] = every_failure(result, tmp_path, tmp_path)
    assert place == ("tests/other.rs", 8) and said.startswith("memory access failed: that memory has been freed") and len(notes) == 2
    assert what_failed(result.output) == said


class _Rounds:
    """Tests that run in this order; those of `stops` stop the program."""

    def __init__(self, tests, stops=(), wrong=()):
        self._tests, self._stops, self._wrong, self.asked = tests, stops, wrong, []

    def ran(self, words):
        self.asked.append(words)
        lines = []
        for test in self._tests:
            if test in words:
                continue
            if test in self._stops:
                return self._result(1), [*lines, f"test {test} ... error: Undefined Behavior: {test} is wrong", "--> src/lib.rs:3:1"]
            lines.append(f"test {test} ... {'FAILED' if test in self._wrong else 'ok'}")
        return self._result(int(bool(self._wrong))), lines

    def read(self, lines):
        words = {"ok": "OK", "FAILED": "FAIL"}
        said = (line.split() for line in lines)
        return [TestResult(f"lib::{line[1]}", words[line[3]], 0.0) for line in said if len(line) == 4 and line[3] in words]

    def _result(self, code):
        return RunResult("cargo", code, False, 0.1)


def test_the_tests_run_again_without_the_one_that_stopped_them():
    rounds = _Rounds(["a", "b", "c", "d", "e"], stops=("b", "d"), wrong=("a",))
    results, runs = in_rounds(rounds.ran, rounds.read, "lib")
    assert {result.name: result.result for result in results} == {"lib::a": "FAIL", "lib::b": "FAIL", "lib::c": "OK", "lib::d": "FAIL", "lib::e": "OK"}
    assert rounds.asked == [[], ["--", "--exact", "--skip", "b"], ["--", "--exact", "--skip", "b", "--skip", "c", "--skip", "d"]]  # why "a" failed is told by the last
    assert len(runs) == 3


def test_a_test_that_stops_though_it_is_left_out_ends_it():
    rounds = _Rounds(["a"], stops=("a",))
    ran = lambda words: rounds.ran([])  # noqa: E731
    results, runs = in_rounds(ran, rounds.read, "lib")
    assert [result.result for result in results] == ["FAIL"] and len(runs) == 2
