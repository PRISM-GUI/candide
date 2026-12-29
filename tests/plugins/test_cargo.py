"""Rust projects, with the real cargo."""

import pathlib
import platform
import shutil
import sys
import time

import pytest

from candide.core import debug_adapters
from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import cargo
from candide.plugins.cargo import CargoPlugin
from candide.plugins.cargo_crates import keep_crate
from candide.plugins.toolchain import ToolError
from candide.plugins.debug import DebugPlugin
from conftest import PROGRAM
from tests_helpers_cargo import FILES, LIB, MANIFEST, looked_at, make_project, needs_cargo, needs_miri

WRITTEN = ["src/lib.rs::geo::tests::in_geo", "src/lib.rs::tests::adds", "src/lib.rs::tests::fails", "src/lib.rs::tests::later", "tests/whole.rs::adds"]
EXAMPLE = "src/lib.rs::doc::add (line 3)"

# A library whose second test reads past the end of what it allocated: Miri stops the whole program there.
MIRI_LIB = '''\
/// ```
/// assert_eq!(demo::add(1, 1), 2);
/// ```
pub fn add(a: i32, b: i32) -> i32 {
    a + b
}

pub fn past(n: usize) -> u8 {
    let block = vec![0u8; n];
    unsafe { *block.as_ptr().add(block.len()) }
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_fine() {
        assert_eq!(super::add(1, 1), 2);
    }

    #[test]
    fn b_reads_past() {
        assert_eq!(super::past(2), 0);
    }

    #[test]
    fn c_later() {
        assert_eq!(super::add(2, 2), 4);
    }
}
'''


def _a_miri_project(root):
    """A library only: a program would be another crate whose tests Miri runs too."""
    (root / "src").mkdir()
    (root / "Cargo.toml").write_text(MANIFEST)
    (root / "src/lib.rs").write_text(MIRI_LIB)
    Trust().trust(root)
    return root


def _runs_kept(core):
    return core.facts.query("select count(*) as n from runs where source = 'meson.test'")[0]["n"]


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def _until(asked, seconds=20):
    end = time.monotonic() + seconds
    while not asked():
        assert time.monotonic() < end
        time.sleep(0.02)


def _facts(core, kind):
    return core.facts.query(f"select path, start_line, start_char, end_char, message from facts where kind = '{kind}' order by path, start_line")


@pytest.mark.parametrize("other", ["meson.build", "CMakeLists.txt", "fpga.toml"])
def test_another_build_system_at_the_root_wins(opened, tmp_path, other):
    make_project(tmp_path, trusted=False, **{other: ""})
    assert build_system(opened(tmp_path)) != "cargo"


def test_nothing_runs_in_a_folder_that_is_not_trusted(opened, tmp_path, monkeypatch):
    from candide.core.runner import LocalRunner

    ran = []
    monkeypatch.setattr(LocalRunner, "run", lambda self, argv, *_args, **_how: ran.append(argv))
    core = opened(make_project(tmp_path, trusted=False))
    time.sleep(0.2)
    (tmp_path / "src/lib.rs").write_text("")
    for command, arguments in {
        "build": {}, "build_target": {"target": "demo"}, "test": {}, "test_one": {"name": WRITTEN[0]}, "wipe_rebuild": {}, "build_test": {"name": WRITTEN[0]}, "check": {},
    }.items():
        with pytest.raises(ToolError):
            core.commands.run(f"cargo.{command}", **arguments)
    assert ran == [] and core.commands.run("cargo.model").targets == ()


def test_everything_that_builds_asks(opened, tmp_path):
    commands = {info.name: info.mutating for info in opened(make_project(tmp_path, trusted=False)).commands.list() if info.name.startswith("cargo.")}
    assert {name.removeprefix("cargo.") for name, asks in commands.items() if not asks} == {"folders", "model", "tests", "cancel", "test_command"}
    assert "cargo.setup" not in commands and "cargo.reconfigure" not in commands


@needs_cargo
def test_the_project_is_known_before_it_is_built(opened, tmp_path):
    core = opened(make_project(tmp_path))
    model = looked_at(core)
    assert {target.name: (target.type, target.source) for target in model.targets} == {
        "demo (library)": ("library", ""), "demo": ("executable", "src/main.rs"), "hello (example)": ("executable", "examples/hello.rs")}
    assert core.commands.run("cargo.tests") == WRITTEN and core.commands.run("cargo.folders") == ["debug", "release"]
    assert [(test.path, test.line) for test in model.tests[:2]] == [("src/geo.rs", 3), ("src/lib.rs", 14)]
    assert {option.name: option.value for option in model.options} == {"profile": "debug", "default": True, "fast": True, "slow": False}
    assert not (tmp_path / "target").exists()


@needs_cargo
def test_it_builds_and_its_problems_are_known(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    built = core.commands.run("cargo.build")
    assert (built.exit_code, built.errors, built.warnings) == (0, 0, 1) and built.command == "cargo build"
    [problem] = _facts(core, "diagnostic")
    assert (problem["path"], problem["start_line"], problem["start_char"], problem["end_char"]) == ("src/main.rs", 1, 8, 14)
    assert problem["message"] == "unused variable: `unused` [unused_variables]"
    assert core.commands.run("run.target", target="demo") == "exited with code 0"
    assert "3 = 3, slow: false" in "\n".join(core.output.last("run")[1])
    assert core.commands.run("run.file", path="examples/hello.rs") == "exited with code 0"
    (tmp_path / "src/main.rs").write_text('fn main() { let a: String = 1; }')
    failed = core.commands.run("cargo.build_target", target="demo")
    assert failed.errors == 1 and "expected `String`" in _facts(core, "diagnostic")[0]["message"]
    printed = "\n".join(core.output.last("build")[1])
    assert "mismatched types" in printed and '"reason"' not in printed


@needs_cargo
def test_it_is_tested(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    tested = core.commands.run("cargo.test")
    assert tested.failed_tests == (WRITTEN[2],) and tested.exit_code != 0 and tested.errors == 0
    model = core.commands.run("cargo.model")
    results = {result.name: result for result in model.results}
    assert {name: result.result for name, result in results.items()} == dict(zip([*WRITTEN, EXAMPLE], ["OK", "OK", "FAIL", "SKIP", "OK", "OK"]))
    assert results[WRITTEN[2]].output.startswith("said it")
    places = {test.name: (test.path, test.line) for test in model.tests}
    assert places[EXAMPLE] == ("src/lib.rs", 2)
    failed = next(fact for fact in _facts(core, "test") if fact["start_line"] == 21)
    assert failed["path"] == "src/lib.rs"  # where it failed, not where it is written

    only = core.commands.run("cargo.test", names=["src/lib.rs::tests"])
    assert only.failed_tests == (WRITTEN[2],) and "--exact" in only.command
    assert {result.name: result.result for result in core.commands.run("cargo.model").results} == dict(zip(WRITTEN[1:4], ["OK", "FAIL", "OK"]))
    assert core.commands.run("cargo.test_one", name=EXAMPLE).exit_code == 0
    assert [result.name for result in core.commands.run("cargo.model").results] == [EXAMPLE]
    both = core.commands.run("cargo.test", names=[WRITTEN[4], EXAMPLE])
    assert both.exit_code == 0 and len(core.commands.run("cargo.model").results) == 2


@needs_cargo
def test_a_mistake_in_the_sources_keeps_the_last_results(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    core.commands.run("cargo.test_one", name=WRITTEN[1])
    (tmp_path / "src/lib.rs").write_text(LIB + "fn wrong() -> i32 { \"\" }\n")
    tested = core.commands.run("cargo.test")
    assert tested.errors == 1 and tested.failed_tests == ()
    assert [result.name for result in core.commands.run("cargo.model").results] == [WRITTEN[1]]


@needs_cargo
def test_the_profile_and_the_features_are_chosen_and_kept(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    run = core.commands.run
    assert run("cargo.configure", name="profile", value="release").exit_code == 0
    run("cargo.configure", name="slow", value="true")
    with pytest.raises(ToolError, match="on by default"):
        run("cargo.configure", name="fast", value="false")
    with pytest.raises(ToolError, match="no feature"):
        run("cargo.configure", name="nope", value="true")
    assert run("run.target", target="demo") == "exited with code 0"
    assert "slow: true" in "\n".join(core.output.last("run")[1])
    assert (tmp_path / "target/release").is_dir() and not (tmp_path / "target/debug").exists()
    core.close()
    core = opened(tmp_path)
    looked_at(core)
    options = {option.name: option.value for option in core.commands.run("cargo.model").options}
    assert options == {"profile": "release", "default": True, "fast": True, "slow": True}
    core.commands.run("cargo.configure", name="default", value="false")
    assert {option.name: option.value for option in core.commands.run("cargo.model").options}["fast"] is False
    assert core.commands.run("cargo.wipe_rebuild").exit_code == 0
    assert "--no-default-features --features demo/slow" in core.output.last("build")[0].title


@needs_cargo
def test_several_packages(opened, tmp_path):
    util = '[package]\nname = "util"\nversion = "0.1.0"\nedition = "2021"\n[features]\nmore = []\n'
    make_project(tmp_path, **{
        "Cargo.toml": MANIFEST + '[workspace]\nmembers = ["crates/util"]\n', "crates/util/Cargo.toml": util,
        "crates/util/src/lib.rs": "#[test]\nfn one() {\n    panic!(\"no\");\n}\n",
    })
    core = opened(tmp_path)
    looked_at(core)
    assert "crates/util/src/lib.rs::one" in core.commands.run("cargo.tests")
    assert {"demo/slow", "util/more"} <= {option.name for option in core.commands.run("cargo.model").options}
    core.commands.run("cargo.configure", name="util/more", value="true")
    assert set(core.commands.run("cargo.test").failed_tests) == {WRITTEN[2], "crates/util/src/lib.rs::one"}
    assert [fact["start_line"] for fact in _facts(core, "test") if fact["path"] == "crates/util/src/lib.rs"] == [2]
    assert core.commands.run("cargo.build_target", target="util (library)").exit_code == 0
    assert core.commands.run("cargo.test", names=[WRITTEN[1], "crates/util/src/lib.rs::one"]).failed_tests == ("crates/util/src/lib.rs::one",)


@needs_cargo
def test_what_changes_in_the_sources_is_seen(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    core.workspace.watch()
    restarts = []
    core.workspace.observe_build(restarts.append)
    (tmp_path / "tests/more.rs").write_text("#[test]\nfn new() {}\n")
    _until(lambda: "tests/more.rs::new" in core.commands.run("cargo.tests"))
    assert restarts == []  # the language servers follow the build folder


@needs_cargo
def test_a_manifest_that_is_wrong_is_a_problem_of_the_build(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    (tmp_path / "Cargo.toml").write_text("[package\n")
    assert core.commands.run("cargo.build").errors == 1
    assert _facts(core, "diagnostic")[0]["path"] == "Cargo.toml"


@needs_cargo
def test_the_crate_that_maturin_builds(opened, tmp_path):
    make_project(tmp_path, trusted=False, **{"pyproject.toml": '[tool.maturin]\nmanifest-path = "rust/Cargo.toml"\n'})
    (tmp_path / "rust").mkdir()
    for name in {name.split("/")[0] for name in FILES}:
        (tmp_path / name).rename(tmp_path / "rust" / name)
    from candide.core.trust import Trust

    Trust().trust(tmp_path)
    core = opened(tmp_path)
    looked_at(core)
    assert core.commands.run("cargo.tests")[0] == f"rust/{WRITTEN[0]}"
    assert core.commands.run("cargo.test").failed_tests == (f"rust/{WRITTEN[2]}",)
    assert _facts(core, "test")[-1]["path"] == "rust/tests/whole.rs"


@needs_cargo
@pytest.mark.parametrize("beside", [{}, {"pyproject.toml": '[project]\nname = "x"\n'}, {"web/package.json": '{"scripts": {"build": "vite"}}', "Makefile": "all:\n"}])
def test_a_crate_in_a_folder_of_a_project_that_nothing_else_builds(opened, tmp_path, beside):
    core = opened(_moved_to(tmp_path, "native/core", beside))
    assert build_system(core) == "cargo"
    looked_at(core)
    assert core.commands.run("cargo.tests")[0] == f"native/core/{WRITTEN[0]}"
    assert core.server_settings["rust"]()["linkedProjects"] == [str(tmp_path / "native/core/Cargo.toml")]


@pytest.mark.parametrize(
    ("others", "system"),
    [
        ({"package.json": '{"scripts": {"build": "vite"}}'}, "node"),
        ({"api/go.mod": "module x\n"}, "go"),
        ({"Makefile": "all:\n\tcc a.c\n", "a.c": ""}, "make"),
        ({"other/Cargo.toml": '[package]\nname = "other"\n'}, None),
    ],
)
def test_what_else_builds_the_project_wins_over_a_crate_below(opened, tmp_path, others, system):
    assert build_system(opened(_moved_to(tmp_path, "rust", others))) == system


@pytest.mark.parametrize(("file", "text"), [("Cargo.toml", '[package]\nname = "x"\n'), ("go.mod", "module x\n"), ("package.json", '{"scripts": {"build": "vite"}}')])
def test_a_clone_put_in_a_trusted_folder_is_not_its_project(opened, tmp_path, file, text):
    (tmp_path / "clone").mkdir()
    (tmp_path / "clone" / file).write_text(text)
    Trust().trust(tmp_path)
    Trust().ask_about(tmp_path / "clone")
    assert build_system(opened(tmp_path)) is None


def _moved_to(root, folder, others):
    make_project(root)
    (root / folder).mkdir(parents=True)
    for name in {name.split("/")[0] for name in FILES}:
        (root / name).rename(root / folder / name)
    for name, text in others.items():
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(text)
    return root


TWO_CRATES = {
    "a/Cargo.toml": '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n',
    "a/src/main.rs": 'fn main() {\n    println!("a");\n}\n',
    "ex/x/Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n\n[[bench]]\nname = "speed"\nharness = false\n',
    "ex/x/src/main.rs": 'fn main() {\n    println!("x");\n}\n',
    "ex/x/benches/speed.rs": 'fn main() {\n    println!("bench ran");\n}\n',
}
RUNNER = '[target.x86_64-unknown-linux-gnu]\nrunner = "echo RUNNER"\n'


def _two_crates(root, trusted=True, **more):
    """A folder of two crates side by side, and no Cargo.toml at its top."""
    return _written(root, {**TWO_CRATES, **more}, trusted)


def _written(root, files, trusted=True):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    if trusted:
        Trust().trust(root)
    return root


def _chosen(root, path):
    """The folder as it is once `path` was chosen, as the window keeps it, before a core opens it."""
    (folder := root / ".candide").mkdir(exist_ok=True)
    keep_crate(folder, path)
    return root


@needs_cargo
def test_of_several_crates_none_is_built_until_one_is_chosen(opened, tmp_path):
    core = opened(_two_crates(tmp_path))
    assert build_system(core) is None and "cargo.model" not in {info.name for info in core.commands.list()}
    assert core.commands.run("cargo.crates") == ["a/Cargo.toml", "ex/x/Cargo.toml"]
    assert core.commands.run("cargo.use_crate", path="ex/x/Cargo.toml") == "ex/x/Cargo.toml is built from now on: open the project again"
    core.close()
    core = opened(tmp_path)
    assert build_system(core) == "cargo"
    assert [target.name for target in looked_at(core).targets] == ["x", "speed (benchmark)"]


@needs_cargo
@pytest.mark.parametrize("folder", ["examples/x", "tests/fixtures/x", "a/b/c"])
def test_a_crate_that_only_tests_or_examples_have_makes_no_rust_project(opened, tmp_path, folder):
    core = opened(_written(tmp_path, {"pyproject.toml": '[project]\nname = "x"\n', f"{folder}/Cargo.toml": '[package]\nname = "x"\n', f"{folder}/src/main.rs": "fn main() {}\n"}))
    assert build_system(core) is None and "cargo.crates" not in {info.name for info in core.commands.list()}


@needs_cargo
def test_the_only_crate_beside_those_of_examples_is_built_and_another_may_be_chosen(opened, tmp_path):
    crate = '[package]\nname = "one"\n'
    core = opened(_written(tmp_path, {"rust/Cargo.toml": crate, "rust/src/main.rs": "fn main() {}\n", "examples/one/Cargo.toml": crate, "examples/one/src/main.rs": "fn main() {}\n"}))
    assert build_system(core) == "cargo" and core.commands.run("cargo.crates") == ["rust/Cargo.toml", "examples/one/Cargo.toml"]


@needs_cargo
def test_a_crate_below_names_its_files_by_their_whole_path(opened, tmp_path):
    core = opened(_chosen(_two_crates(tmp_path), "ex/x/Cargo.toml"))
    looked_at(core)
    (tmp_path / "ex/x/src/main.rs").write_text('fn main() { let a: String = 1; }')
    assert core.commands.run("cargo.build").errors == 1
    assert {fact["path"] for fact in _facts(core, "diagnostic")} == {"ex/x/src/main.rs"}


@needs_cargo
@pytest.mark.skipif(platform.machine() != "x86_64" or platform.system() != "Linux", reason="needs a runner for the machine that builds it")
def test_a_crate_below_is_built_in_its_own_folder(opened, tmp_path):
    """cargo is started in the folder of the manifest: the crate's own .cargo/config.toml is read, and its runner used."""
    root = _chosen(_two_crates(tmp_path), "ex/x/Cargo.toml")
    (root / "ex/x/.cargo").mkdir()
    (root / "ex/x/.cargo/config.toml").write_text(RUNNER)
    core = opened(root)
    bench = next(target for target in looked_at(core).targets if target.type == "benchmark")
    assert bench.folder == str(root / "ex/x")
    assert core.commands.run("run.target", target="speed (benchmark)") == "exited with code 0"
    assert "RUNNER" in "\n".join(core.output.last("run")[1])


@needs_cargo
def test_a_kept_crate_that_is_gone_builds_nothing(opened, tmp_path):
    core = opened(_two_crates(tmp_path, **{"ex/y/Cargo.toml": '[package]\nname = "y"\nversion = "0.1.0"\nedition = "2021"\n', "ex/y/src/main.rs": "fn main() {}\n"}))
    core.commands.run("cargo.use_crate", path="ex/x/Cargo.toml")
    core.close()
    shutil.rmtree(tmp_path / "ex/x")
    core = opened(tmp_path)
    assert build_system(core) is None and core.commands.run("cargo.crates") == ["a/Cargo.toml", "ex/y/Cargo.toml"]


def test_a_crate_that_comes_while_the_folder_is_open_can_be_chosen(opened, tmp_path):
    core = opened(_two_crates(tmp_path))
    _written(tmp_path, {"b/Cargo.toml": '[package]\nname = "b"\n'})
    until = time.monotonic() + 20
    while "b/Cargo.toml" not in core.commands.run("cargo.crates") and time.monotonic() < until:
        time.sleep(0.05)
    assert "is built from now on" in core.commands.run("cargo.use_crate", path="b/Cargo.toml")


def test_a_choice_that_cannot_be_kept_says_so(opened, tmp_path, monkeypatch):
    core = opened(_two_crates(tmp_path))
    monkeypatch.setattr(core, "persist_dir", None)
    with pytest.raises(ToolError, match="nothing can be kept"):
        core.commands.run("cargo.use_crate", path="a/Cargo.toml")


def test_a_crate_that_is_not_one_of_the_project_is_refused(opened, tmp_path):
    core = opened(_two_crates(tmp_path))
    with pytest.raises(ToolError, match="is no crate of the project"):
        core.commands.run("cargo.use_crate", path="ex/x/src/main.rs")


def test_the_crate_of_a_folder_that_is_not_trusted_is_not_chosen(opened, tmp_path):
    core = opened(_two_crates(tmp_path, trusted=False))
    with pytest.raises(ToolError, match="trust this folder first"):
        core.commands.run("cargo.use_crate", path="a/Cargo.toml")


@needs_cargo
def test_a_test_knows_its_program_once_built(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    assert core.commands.run("cargo.model").tests[1].command == ()
    assert core.commands.run("cargo.build_test", name=WRITTEN[1]).exit_code == 0
    test = next(test for test in core.commands.run("cargo.model").tests if test.name == WRITTEN[1])
    assert pathlib.Path(test.command[0]).is_file() and test.command[1:3] == ("--exact", "tests::adds")
    with pytest.raises(ToolError, match="documentation"):
        core.commands.run("cargo.build_test", name=EXAMPLE)




@needs_cargo
def test_programs_and_tests_are_debugged_once_built(opened, tmp_path, monkeypatch):
    began = []
    monkeypatch.setattr(debug_adapters, "resolve", lambda _adapter: ["rust-gdb"])
    monkeypatch.setattr(DebugPlugin, "_begin", lambda self, adapter, launch, cwd, title, tab="": began.append((adapter.name, launch, str(cwd))))
    core = opened(make_project(tmp_path))
    looked_at(core)
    program, folder = str(tmp_path / f"target/debug/demo{PROGRAM}"), str(tmp_path)
    for command, arguments in (("debug.target", {"target": "demo"}), ("debug.file", {"path": "src/main.rs"})):
        assert core.commands.run(command, **arguments) is None
        name, launch, cwd = began.pop()
        assert (name, launch["program"], cwd) == ("lldb-dap" if sys.platform == "darwin" else "rust-gdb", program, folder) and pathlib.Path(program).is_file()
    assert core.commands.run("debug.build_test", name=WRITTEN[1]) is None
    _name, launch, cwd = began.pop()
    assert pathlib.Path(launch["program"]).name.startswith("demo-") and launch["args"][:2] == ["--exact", "tests::adds"] and cwd == folder
    assert "debugged through a target" in core.commands.run("debug.file", path="src/geo.rs")


@needs_cargo
def test_a_program_for_a_board_is_started_by_cargo(opened, tmp_path):
    """Which knows the program that the project names for it, as probe-rs."""
    root = make_project(tmp_path)
    (root / ".cargo").mkdir()
    (root / ".cargo/config.toml").write_text('[build]\ntarget = "thumbv6m-none-eabi"\n\n[target.thumbv6m-none-eabi]\nrunner = "probe-rs run"\n')
    core = opened(root)
    looked_at(core)
    program = next(each for each in core.commands.run("cargo.model").targets if each.name == "demo")
    assert program.type == "executable" and program.command[1:] == ("run", "-p", "demo", "--bin", "demo", "--") and program.folder == str(root)
    assert "another machine" in core.commands.run("debug.target", target="demo")
    (root / ".cargo/config.toml").write_text("[build]\njobs = 2\n")
    assert not any(each.command for each in core.commands.run("cargo.model").targets if each.type == "executable")


OWN = MANIFEST + """
[[test]]
name = "own"
harness = false

[[bench]]
name = "speed"
harness = false
"""
OWN_FILES = {
    "Cargo.toml": OWN, "tests/own.rs": 'fn main() {\n    println!("own ran");\n    if std::path::Path::new("bad").exists() { panic!("it is bad"); }\n}\n',
    "benches/speed.rs": 'fn main() {\n    println!("bench ran {:?}", std::env::args().nth(1));\n}\n',
}


@needs_cargo
def test_a_test_with_a_harness_of_its_own_and_a_benchmark(opened, tmp_path):
    core = opened(make_project(tmp_path, **OWN_FILES))
    model = looked_at(core)
    own = "tests/own.rs::its own harness"
    assert [target.name for target in model.targets if target.type == "benchmark"] == ["speed (benchmark)"]
    assert own in core.commands.run("cargo.tests") and not any("benches" in test for test in core.commands.run("cargo.tests"))
    assert core.commands.run("run.target", target="speed (benchmark)") == "exited with code 0"
    assert "bench ran" in "\n".join(core.output.last("run")[1])

    results = lambda: {result.name: result for result in core.commands.run("cargo.model").results}
    core.commands.run("cargo.test")
    assert results()[own].result == "OK" and results()[WRITTEN[2]].result == "FAIL"
    (tmp_path / "bad").touch()
    failed = core.commands.run("cargo.test_one", name=own)
    assert failed.failed_tests == (own,) and list(results()) == [own]
    assert "it is bad" in results()[own].output
    assert next(iter(_facts(core, "test")))["path"] == "tests/own.rs"
    core.commands.run("cargo.test")
    assert results()[own].result == "FAIL" and results()[WRITTEN[4]].result == "OK"


@pytest.mark.skipif(shutil.which("cargo-clippy") is None, reason="needs clippy")
@needs_cargo
def test_clippy_reads_the_project_beside_the_build(opened, tmp_path):
    core = opened(make_project(tmp_path, **{"src/geo.rs": "pub fn yes(a: bool) -> bool {\n    a == true\n}\n"}))
    looked_at(core)
    core.commands.run("cargo.build")
    said = core.commands.run("cargo.check")
    assert said.exit_code == 0 and said.command == "cargo clippy --all-targets"
    found = [(fact["path"], fact["start_line"]) for fact in _facts(core, "diagnostic") if "bool_comparison" in fact["message"]]
    assert found == [("src/geo.rs", 1)]
    core.commands.run("cargo.build")
    assert any("bool_comparison" in fact["message"] for fact in _facts(core, "diagnostic"))  # a build does not take it back


@needs_cargo
def test_rust_analyzer_is_told_the_features(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    told = core.server_settings["rust"]
    assert told() == {"cargo": {"features": [], "noDefaultFeatures": False}}
    restarted = []
    core.code_model.provider_of("rust").restart = lambda: restarted.append(told())
    core.commands.run("cargo.configure", name="slow", value="true")
    core.commands.run("cargo.configure", name="default", value="false")
    _until(lambda: restarted)
    assert restarted[-1] == {"cargo": {"features": ["slow"], "noDefaultFeatures": True}}


@needs_cargo
def test_without_what_counts_the_lines_the_tests_run_all_the_same(opened, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.rust_coverage.find", lambda *_args, **_how: None)
    core = opened(make_project(tmp_path))
    looked_at(core)
    tested = core.commands.run("cargo.test", names=["src/lib.rs::tests::adds"], coverage=True)
    assert tested.exit_code == 0 and "cargo-llvm-cov is not installed" in tested.coverage and "llvm-cov" not in tested.command


@needs_cargo
@pytest.mark.skipif(shutil.which("cargo-llvm-cov") is None, reason="needs cargo-llvm-cov")
def test_the_lines_its_tests_run(opened, tmp_path):
    core = opened(make_project(tmp_path))
    looked_at(core)
    one = core.commands.run("cargo.test", names=["src/lib.rs::tests::adds"], coverage=True)
    [lines] = [fact.data for fact in core.facts.all("coverage") if fact.location.path == "src/lib.rs"]
    assert one.coverage.endswith("% of the lines run") and lines["missed"] and not (tmp_path / "target/debug").exists()
    whole = core.commands.run("cargo.test", coverage=True)
    assert EXAMPLE in core.commands.run("cargo.tests") and whole.failed_tests == ("src/lib.rs::tests::fails",)
    [after] = [fact.data for fact in core.facts.all("coverage") if fact.location.path == "src/lib.rs"]
    assert len(after["missed"]) < len(lines["missed"])


@needs_cargo
def test_miri_that_is_not_there_says_what_to_type(opened, tmp_path, monkeypatch):
    core = opened(_a_miri_project(tmp_path))
    looked_at(core)
    beside = tmp_path / "bin/rustup"
    monkeypatch.setattr(cargo.rustup, "beside", lambda _program: beside)
    with pytest.raises(ToolError, match="rustup.rs"):
        core.commands.run("cargo.find_errors")
    beside.parent.mkdir()
    beside.write_text("")
    asked = []
    monkeypatch.setattr(CargoPlugin, "_answered", lambda _self, argv, env, folder=None: asked.append((argv[1:], env)) or (1, []))
    with pytest.raises(ToolError, match="rustup toolchain install nightly --component miri --component rust-src"):
        core.commands.run("cargo.find_errors")
    assert asked == [(["which", "--toolchain", "nightly", "cargo-miri"], {"RUSTUP_AUTO_INSTALL": "0"})]


@needs_miri
def test_the_tests_run_in_miri_until_none_stops(opened, tmp_path):
    core = opened(_a_miri_project(tmp_path))
    looked_at(core)
    said = core.commands.run("cargo.find_errors")
    stopped = "src/lib.rs::tests::b_reads_past"
    results = {result.name: result for result in core.commands.run("cargo.model").results}
    assert said.failed_tests == (stopped,) and said.command == "cargo +nightly miri test"
    assert "at or beyond the end of the allocation" in results[stopped].message
    assert {name: result.result for name, result in results.items() if name != stopped} == {
        "src/lib.rs::tests::a_fine": "OK", "src/lib.rs::tests::c_later": "OK", "src/lib.rs::doc::add (line 1)": "OK",
    }
    assert _runs_kept(core) == 0  # a time under Miri compares with nothing
    line = MIRI_LIB.splitlines().index("    unsafe { *block.as_ptr().add(block.len()) }")
    assert [(fact.location.path, fact.location.range.start.line) for fact in core.facts.all("diagnostic") if "allocation" in fact.message] == [("src/lib.rs", line)]
