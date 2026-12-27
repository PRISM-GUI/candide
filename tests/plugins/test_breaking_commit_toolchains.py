"""Finding the commit that broke a test of Cargo or Go: the test of each commit, run by its own tool in a copy of the repository."""

import pathlib

import pytest

import git_help
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import breaking_commit, breaking_toolchain, cargo_tests, go_tests
from tests_helpers_cargo import looked_at, needs_cargo
from tests_helpers_toolchain import needs_go, until

PASSES, FAILS, DOES_NOT_COMPILE, NOT_YET = "passes", "fails", "does not compile", "not yet"
FAILS_STILL = "compiles again, and fails"
UNRELATED = "an unrelated change"
NAME = {"cargo": "src/lib.rs::tests::ok", "go": "p/p_test.go::TestA"}
TEST_FILE = {"cargo": "src/lib.rs", "go": "p/p_test.go"}
BOTH = pytest.mark.parametrize("system", [pytest.param("cargo", marks=needs_cargo), pytest.param("go", marks=needs_go)])

_MANIFEST = '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n'
_ASSERTS_ONE = "    #[test]\n    fn ok() {\n        assert_eq!(super::ok(), 1);\n    }"
_ASSERTS_TWO = "    #[test]\n    fn ok() {\n        assert_eq!(super::ok(), 2);\n    }"
_GO_MOD = "module demo\n\ngo 1.21\n"
_GO_TEST = 'package p\n\nimport "testing"\n\nfunc TestA(t *testing.T) {\n\tif Area(2, 3) != 6 {\n\t\tt.Error("wrong")\n\t}\n}\n'
_GO_NO_TEST = "package p\n"
_AREA = {"right": "func Area(w, h int) int {\n\treturn w * h\n}\n", "wrong": "func Area(w, h int) int {\n\treturn w + h\n}\n"}
_AREA_UNBUILDABLE = "func Area(w, h int) int {\n\treturn nope\n}\n"


def _cargo_lib(body: str, test: str) -> str:
    """A library whose `ok()` is `body`, and the test `test` of it, if any."""
    said = f"pub fn ok() -> i32 {{\n{body}\n}}\n"
    return said if not test else f"{said}\n#[cfg(test)]\nmod tests {{\n{test}\n}}\n"


_CARGO = {
    PASSES: {"Cargo.toml": _MANIFEST, "src/lib.rs": _cargo_lib("    1", _ASSERTS_ONE)},
    FAILS: {"Cargo.toml": _MANIFEST, "src/lib.rs": _cargo_lib("    1", _ASSERTS_TWO)},
    FAILS_STILL: {"Cargo.toml": _MANIFEST, "src/lib.rs": _cargo_lib("    1", _ASSERTS_TWO)},
    DOES_NOT_COMPILE: {"Cargo.toml": _MANIFEST, "src/lib.rs": _cargo_lib("    nope", _ASSERTS_ONE)},
    NOT_YET: {"Cargo.toml": _MANIFEST, "src/lib.rs": _cargo_lib("    1", "")},
}
_GO = {
    PASSES: {"go.mod": _GO_MOD, "p/p.go": f"package p\n\n{_AREA['right']}", "p/p_test.go": _GO_TEST},
    FAILS: {"go.mod": _GO_MOD, "p/p.go": f"package p\n\n{_AREA['wrong']}", "p/p_test.go": _GO_TEST},
    FAILS_STILL: {"go.mod": _GO_MOD, "p/p.go": f"package p\n\n{_AREA['wrong']}", "p/p_test.go": _GO_TEST},
    DOES_NOT_COMPILE: {"go.mod": _GO_MOD, "p/p.go": f"package p\n\n{_AREA_UNBUILDABLE}", "p/p_test.go": _GO_TEST},
    NOT_YET: {"go.mod": _GO_MOD, "p/p.go": f"package p\n\n{_AREA['right']}", "p/p_test.go": _GO_NO_TEST},
}
_PROJECT = {"cargo": _CARGO, "go": _GO}
_WORKSPACE = '[workspace]\nmembers = ["a", "b"]\nresolver = "2"\n'
_CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'


def _files(system: str, what: str) -> dict[str, str]:
    """The files of one commit, by what its test says; anything else is a change of no import."""
    return _PROJECT[system].get(what, {"notes.txt": what})


def _commit(root: pathlib.Path, files: dict[str, str], message: str) -> None:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git_help.git(root, "add", "-A")
    git_help.git(root, "commit", "--allow-empty", "-m", message)


def _repository(root: pathlib.Path, system: str, said: list[str], folder: str = "") -> pathlib.Path:
    """A repository at `root` whose commits say, oldest first, what `said` names; `folder`, the project, is returned."""
    root.mkdir(parents=True)
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    for what in said:
        files = _files(system, what)
        _commit(root, {path if not folder else f"{folder}/{path}": text for path, text in files.items()}, what)
    return root / folder if folder else root


@pytest.fixture
def opened():
    """The core of a folder, with the plugin even when the installed metadata does not name it yet; closed at the end."""
    cores = []

    def open_it(root):
        core = open_workspace(root)
        if core.breaking is None:
            breaking_commit.activate(core)
        cores.append(core)
        return core

    yield open_it
    for core in cores:
        core.close()


def _asked(core, system: str):
    """The project's model, once its tool was asked about it."""
    if system == "cargo":
        return looked_at(core)
    return until(lambda: (model := core.commands.run("go.model")).tests and model)


def _built(core, system: str) -> None:
    """What the user ran of their own, which the search must leave alone."""
    _asked(core, system)
    made = core.commands.run(f"{system}.build")
    assert made.exit_code == 0, made


def _state(folder: pathlib.Path, system: str) -> dict:
    """What the user's folder is: its entries, its test's file, HEAD, its status, and what it built."""
    built = folder / "target" / "debug"  # cargo's own; go keeps what it compiles in its cache
    return {
        "entries": sorted(path.name for path in folder.iterdir()),
        "test": (folder / TEST_FILE[system]).read_text(encoding="utf-8"),
        "head": git_help.git(folder, "rev-parse", "HEAD"),
        "status": git_help.git(folder, "status", "--porcelain"),
        "built": sorted(path.name for path in built.iterdir()) if built.is_dir() else [],
    }


@BOTH
def test_the_commit_that_broke_the_test_is_found_and_the_folder_is_left_alone(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [PASSES, PASSES, FAILS, DOES_NOT_COMPILE, FAILS_STILL, UNRELATED])
    Trust().trust(root)
    core = opened(root)
    _built(core, system)
    (root / "notes.txt").write_text("not committed\n", encoding="utf-8")
    before = _state(root, system)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME[system])

    name, found = core.breaking.found
    assert name == NAME[system] and answer == found.said
    assert [commit.subject for commit in found.broke] == [FAILS]
    assert found.passes.subject == PASSES
    assert found.tried >= 4
    assert answer == f"{found.broke[0].sha[:8]} of {found.broke[0].date} broke it: {FAILS}"
    assert (root / "notes.txt").read_text(encoding="utf-8") == "not committed\n"
    assert _state(root, system) == before


@BOTH
def test_a_last_commit_that_does_not_compile_gives_its_reason_and_no_commit(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [PASSES, PASSES, FAILS, DOES_NOT_COMPILE])
    Trust().trust(root)
    core = opened(root)
    _asked(core, system)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME[system])

    assert answer.startswith("It could not run in a copy of the last commit: ") and "nope" in answer
    assert core.breaking.found[1].broke == ()


@BOTH
def test_a_commit_that_does_not_have_the_test_yet_does_not_tell(opened, tmp_path, system):
    root = _repository(tmp_path / "repo", system, [PASSES, NOT_YET, FAILS])
    Trust().trust(root)
    core = opened(root)
    _asked(core, system)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME[system])

    found = core.breaking.found[1]
    assert [commit.subject for commit in found.broke] == [FAILS, NOT_YET] and found.tried == 3
    assert answer.startswith("One of 2 commits broke it, those between could not run it")


@BOTH
def test_the_project_in_a_folder_below_the_top_of_its_repository_is_tried_there(opened, tmp_path, system):
    folder = _repository(tmp_path / "repo", system, [PASSES, PASSES, FAILS], folder="pkg")
    Trust().trust(folder)
    core = opened(folder)
    _asked(core, system)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME[system])

    assert answer.endswith(f"broke it: {FAILS}") and [commit.subject for commit in core.breaking.found[1].broke] == [FAILS]


def _crate(name: str, passes: bool) -> dict[str, str]:
    """One crate of the workspace, whose test of its own name passes or does not."""
    wanted = 1 if passes else 2
    lib = f"pub fn one() -> i32 {{\n    1\n}}\n\n#[cfg(test)]\nmod tests {{\n    #[test]\n    fn same() {{\n        assert_eq!(super::one(), {wanted});\n    }}\n}}\n"
    return {f"{name}/Cargo.toml": _CRATE.format(name=name), f"{name}/src/lib.rs": lib}


@needs_cargo
def test_a_workspace_of_two_crates_of_one_test_name_tries_only_the_crate_asked_for(opened, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    _commit(root, {"Cargo.toml": _WORKSPACE, **_crate("a", True), **_crate("b", True)}, "both pass")
    _commit(root, _crate("b", False), "b breaks")
    Trust().trust(root)
    core = opened(root)
    _asked(core, "cargo")

    assert core.commands.run("tests.find_breaking_commit", name="a/src/lib.rs::tests::same") == (
        "It passes in a copy of the last commit: what breaks it is not committed yet"
    )
    core.commands.run("tests.find_breaking_commit", name="b/src/lib.rs::tests::same")

    assert [commit.subject for commit in core.breaking.found[1].broke] == ["b breaks"]


@needs_go
def test_a_go_work_file_of_the_user_s_does_not_lead_the_copy_to_the_folders_of_today(opened, tmp_path, monkeypatch):
    root = _repository(tmp_path / "repo", "go", [PASSES, PASSES, FAILS])
    (tmp_path / "go.work").write_text("go 1.21\n\nuse ./repo\n", encoding="utf-8")
    monkeypatch.setenv("GOWORK", str(tmp_path / "go.work"))
    Trust().trust(root)
    core = opened(root)
    _asked(core, "go")

    assert core.commands.run("tests.find_breaking_commit", name=NAME["go"]).endswith(f"broke it: {FAILS}")


def test_the_go_work_file_of_the_copy_is_the_one_used(tmp_path):
    where = tmp_path / "copy/a/b"
    where.mkdir(parents=True)
    (tmp_path / "go.work").write_text("")
    assert breaking_toolchain.work_file(tmp_path / "copy", where) == "off"
    (tmp_path / "copy/go.work").write_text("")
    assert breaking_toolchain.work_file(tmp_path / "copy", where) == str(tmp_path / "copy/go.work")


def test_a_lock_file_that_is_not_committed_goes_into_the_copy(tmp_path):
    (tmp_path / "user").mkdir()
    (tmp_path / "copy").mkdir()
    breaking_toolchain.lend_lock(tmp_path / "user", tmp_path / "copy")
    assert list((tmp_path / "copy").iterdir()) == []
    (tmp_path / "user/Cargo.lock").write_text("the user's")
    breaking_toolchain.lend_lock(tmp_path / "user", tmp_path / "copy")
    assert (tmp_path / "copy/Cargo.lock").read_text() == "the user's"
    (tmp_path / "copy/Cargo.lock").write_text("the commit's")
    breaking_toolchain.lend_lock(tmp_path / "user", tmp_path / "copy")
    assert (tmp_path / "copy/Cargo.lock").read_text() == "the commit's"


@pytest.mark.parametrize(
    "name, exit_code, lines, answer",
    [
        (
            "src/lib.rs::tests::ok",
            0,
            ["running 1 test", "test tests::ok ... ok", "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 4 filtered out"],
            True,
        ),
        (
            "src/lib.rs::tests::ok",
            101,
            ["test tests::ok ... FAILED", "test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 4 filtered out"],
            False,
        ),
        (
            "src/lib.rs::tests::ok",
            0,
            ["test tests::ok ... ignored", "test result: ok. 0 passed; 0 failed; 1 ignored; 0 measured; 4 filtered out"],
            None,
        ),
        ("src/lib.rs::tests::ok", 0, ["running 0 tests", "", "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 4 filtered out"], None),
        (
            "src/lib.rs::tests::boom",
            0,
            ["test tests::boom - should panic ... ok", "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 4 filtered out"],
            True,
        ),
        ("src/lib.rs::tests::ok", 101, ["error: no test target named `nope`"], None),
        ("src/lib.rs::tests::ok", 101, ["error: could not compile `demo` (lib) due to 1 previous error"], None),
        # what a program that the test runs prints comes between, or before
        (
            "src/lib.rs::tests::ok",
            101,
            ["running 1 test", "ok", "test tests::ok ... FAILED", "test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 4 filtered out"],
            False,
        ),
        (
            "src/lib.rs::tests::ok",
            101,
            ["running 1 test", "test tests::ok ... ok", "FAILED", "test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 4 filtered out"],
            False,
        ),
        (
            "src/lib.rs::tests::ok",
            0,
            ["running 1 test", "test tests::ok ... hello", "ok", "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 4 filtered out"],
            True,
        ),
        ("src/lib.rs::tests::ok", -1, ["running 1 test", "test tests::ok has been running for over 60 seconds"], None),
        ("src/lib.rs::tests::ok", 0, ["test result: \x1b[32mok\x1b[0m. 1 passed; 0 failed; 0 ignored"], True),
        ("tests/whole.rs::its own harness", 0, ["     Running tests/whole.rs (target/debug/deps/whole-1a2b)", "own ran"], True),
        ("tests/whole.rs::its own harness", 101, ["     Running tests/whole.rs (target/debug/deps/whole-1a2b)", "it is bad"], False),
        ("tests/whole.rs::its own harness", -1, ["     Running tests/whole.rs (target/debug/deps/whole-1a2b)", "it never ends"], None),
        ("tests/whole.rs::its own harness", 101, ['error: could not compile `demo` (test "whole")'], None),
    ],
)
def test_what_cargo_said_of_one_test_is_read_from_its_plain_lines(name, exit_code, lines, answer):
    assert cargo_tests.answer_of(name, exit_code, lines) is answer


@pytest.mark.parametrize(
    "name, lines, answer",
    [
        ("p/p_test.go::TestA", ["=== RUN   TestA", "--- PASS: TestA (0.00s)", "PASS", "ok  \tdemo/p\t0.005s"], True),
        ("p/p_test.go::TestA", ["=== RUN   TestA", "--- FAIL: TestA (0.00s)", "FAIL"], False),
        ("p/p_test.go::TestA", ["=== RUN   TestA", "--- PASS: TestA (0.00s)", "    p_test.go:4: wrong", "--- FAIL: TestA (0.00s)", "FAIL"], False),
        ("p/p_test.go::TestA", ["=== RUN   TestA", "printed without its end--- PASS: TestA (0.00s)", "PASS"], True),
        ("p/p_test.go::TestA", ["=== RUN   TestA", "panic: test timed out after 10m0s", "FAIL\tdemo/p\t600.037s", "FAIL"], None),
        ("p/p_test.go::TestA", ["=== RUN   TestS", "--- SKIP: TestS (0.00s)", "PASS", "ok  \tdemo/p\t0.005s"], None),
        ("p/p_test.go::TestA", ["testing: warning: no tests to run", "PASS", "ok  \tdemo/p\t0.005s"], None),
        ("p/p_test.go::TestA", ["# demo/p [demo/p.test]", "p/p.go:3:1: syntax error: unexpected x", "FAIL\tdemo/p [build failed]"], None),
        ("p/p_test.go::TestA", ["FAIL\tdemo/p [setup failed]", "FAIL"], None),
        ("p/p_test.go::TestA", ["=== RUN   TestA", "panic: boom", "FAIL\tdemo/p\t0.005s", "FAIL"], False),
        ("p/p_test.go::TestA", ["FAIL\tdemo/p\t0.005s", "FAIL"], None),
        ("p/p_test.go::TestA", ["\x1b[32m--- PASS: TestA (0.00s)\x1b[0m"], True),
        ("p/p_test.go::TestCases::one_case", ["=== RUN   TestCases", "    --- PASS: TestCases/one_case (0.00s)"], True),
        ("p/p_test.go::TestCases::one_case", ["    --- PASS: TestCases/one_cases (0.00s)"], None),
        ("p/p_test.go::TestCases::one_case", ["    --- FAIL: TestCases/one_case (0.00s)"], False),
    ],
)
def test_what_go_said_of_one_test_is_read_from_its_plain_lines(name, lines, answer):
    assert go_tests.answer_of(name, lines) is answer
