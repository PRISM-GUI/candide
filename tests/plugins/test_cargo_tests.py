import pathlib

import pytest

from candide.plugins.build_model import TestResult
from candide.plugins.cargo_project import Crate
from candide.plugins.cargo_tests import doc_filter, doc_place, results_of
from candide.plugins.cargo_tests import tests_of as read_tests

LIB = '''\
//! #[test] fn not_this() {}
mod geo;
mod odd { mod inner; #[test] fn in_odd() {} }
#[path = "elsewhere/other.rs"]
mod other;
fn plain<'a>(x: &'a str) -> char { let _ = "#[test] fn nor_this() {}"; '}' }
#[cfg(test)]
mod tests {
    use super::*;
    /* #[test] fn neither() {} */
    #[test]
    #[should_panic(expected = "[")]
    fn adds() { let raw = r#"}"}"#; }

    #[tokio::test]
    async fn waits() {}
    fn helper() {}
}
#[test]
fn last() {}
'''


def _crate(root, source="src/lib.rs"):
    return Crate("demo", "lib", "demo", root / source, root, True)


def _read(path):
    return path.read_text() if path.is_file() else None


def _write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def test_the_tests_are_read_from_the_sources(tmp_path):
    one = "#[test] fn {}() {{}}\n"
    _write(tmp_path, {
        "src/lib.rs": LIB, "src/geo/mod.rs": "mod shape;" + one.format("in_geo"), "src/geo/shape.rs": "mod round;\n" + one.format("in_shape"),
        "src/geo/shape/round.rs": one.format("in_round"), "src/odd/inner.rs": one.format("in_inner"), "src/elsewhere/other.rs": one.format("in_other"),
    })
    found = {test.name.removeprefix("src/lib.rs::"): (test.path.relative_to(tmp_path).as_posix(), test.line) for test in read_tests(_crate(tmp_path), tmp_path, "src/lib.rs", _read)}
    assert found == {
        "tests::adds": ("src/lib.rs", 12), "tests::waits": ("src/lib.rs", 15), "last": ("src/lib.rs", 19), "odd::in_odd": ("src/lib.rs", 2),
        "geo::in_geo": ("src/geo/mod.rs", 0), "geo::shape::in_shape": ("src/geo/shape.rs", 1), "geo::shape::round::in_round": ("src/geo/shape/round.rs", 0),
        "odd::inner::in_inner": ("src/odd/inner.rs", 0), "other::in_other": ("src/elsewhere/other.rs", 0),
    }


def test_a_module_that_leads_out_of_the_project_or_to_itself_is_left(tmp_path):
    root = tmp_path / "project"
    _write(root, {"src/lib.rs": '#[path = "../../out.rs"] mod out;\n#[path = "lib.rs"] mod again;\n#[test] fn here() {}\n'})
    _write(tmp_path, {"out.rs": "#[test] fn there() {}"})
    assert [test.name for test in read_tests(_crate(root), root, "src/lib.rs", _read)] == ["src/lib.rs::here"]


OUTPUT = """\
     Running unittests src/lib.rs (target/debug/deps/demo-1)

running 4 tests
test tests::later ... ignored, slow
test tests::adds ... ok
test tests::panics - should panic ... ok
test tests::fails ... FAILED

failures:

---- tests::fails stdout ----
said it

thread 'tests::fails' (1530228) panicked at src/lib.rs:12:61:
assertion failed

failures:
    tests::fails

test result: FAILED. 2 passed; 1 failed; 1 ignored; 0 measured; 0 filtered out; finished in 0.00s

     Running tests/it.rs (target/debug/deps/it-1)
test adds ... ok
   Doc-tests demo
test src/lib.rs - geo::add (line 2) ... ok
test src/lib.rs - (line 9) - compile ... ok
"""


def test_what_a_run_says():
    crates = {"demo-1": "src/lib.rs", "it-1": "tests/it.rs"}
    results = {result.name: result for result in results_of(OUTPUT.splitlines(), lambda program: crates[program.name], str)}
    assert {name: result.result for name, result in results.items()} == {
        "src/lib.rs::tests::later": "SKIP", "src/lib.rs::tests::adds": "OK", "src/lib.rs::tests::panics": "OK", "src/lib.rs::tests::fails": "FAIL",
        "tests/it.rs::adds": "OK", "src/lib.rs::doc::geo::add (line 2)": "OK", "src/lib.rs::doc::(line 9)": "OK",
    }
    assert results["src/lib.rs::tests::fails"] == TestResult(
        "src/lib.rs::tests::fails", "FAIL", 0.0, "said it\n\nthread 'tests::fails' (1530228) panicked at src/lib.rs:12:61:\nassertion failed")


@pytest.mark.parametrize("name, place, word", [
    ("src/lib.rs::doc::geo::add (line 2)", ("src/lib.rs", 1), "geo::add"),
    ("src/lib.rs::doc::(line 9)", ("src/lib.rs", 8), "lib.rs"),
])
def test_an_example_of_the_documentation(name, place, word):
    assert doc_place(name) == place and doc_filter(name) == word
    assert doc_place("src/lib.rs::tests::adds") is None
