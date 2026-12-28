"""Go projects, with the real go."""

import json
import pathlib
import shutil
import subprocess
import time

import pytest
from tests_helpers_toolchain import GO, facts, needs_go, results, until, write

from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.plugins import go_tests
from candide.plugins.go import modules_of
from candide.plugins.go_messages import GoMessages, TestRun
from candide.plugins.go_project import packages_of, used_modules
from candide.plugins.go_races import WORDS as RACE_WORDS, races_of
from candide.plugins.run import target_made_of
from candide.plugins.go_tests import benchmarks_of, command_of, pattern_of, tests_of as read_tests
from candide.plugins.toolchain import ToolError

T = "geo/geo_test.go::"

# What go 1.27 printed, of one test of a project at /home/ann/demo, with the folder made up.
RACE = """==================
WARNING: DATA RACE
Read at 0x00c000018258 by goroutine 8:
  demo.(*Counter).Add()
      /home/ann/demo/count.go:7 +0x7e
  demo.Run.func1()
      /home/ann/demo/count.go:15 +0x79

Previous write at 0x00c000018258 by goroutine 9:
  demo.(*Counter).Add()
      /home/ann/demo/count.go:7 +0x90
  demo.Run.func1()
      /home/ann/demo/count.go:15 +0x79

Goroutine 8 (running) created at:
  demo.Run()
      /home/ann/demo/count.go:13 +0x64
  demo.TestRun()
      /home/ann/demo/count_test.go:5 +0x44
  testing.tRunner()
      /home/coder/opt/go/src/testing/testing.go:2195 +0x21c

Goroutine 9 (finished) created at:
  demo.Run()
      /home/ann/demo/count.go:13 +0x64
  demo.TestRun()
      /home/ann/demo/count_test.go:5 +0x44
==================
    testing.go:1867: race detected during execution of test
"""
RACING = '''package geo

import (
	"sync"
	"testing"
)

func TestRaces(t *testing.T) {
	count := 0
	var both sync.WaitGroup
	both.Add(2)
	for i := 0; i < 2; i++ {
		go func() {
			defer both.Done()
			count++
		}()
	}
	both.Wait()
}

func TestRacesAndFails(t *testing.T) {
	count := 0
	counted := make(chan bool)
	go func() {
		count++
		counted <- true
	}()
	count++
	t.Error("counted twice")
	<-counted
}
'''


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


def _looked_at(core):
    return until(lambda: (model := core.commands.run("go.model")).targets and model)


def _races_here() -> bool:
    """go finds races with a C compiler only: cgo needs one."""
    if shutil.which("go") is None:
        return False
    return subprocess.run(["go", "env", "CGO_ENABLED"], capture_output=True, text=True).stdout.strip() == "1"


def test_the_tests_are_read_from_the_sources():
    text = GO["geo/geo_test.go"] + '''
// func TestNo(t *testing.T) {}
const s = `
func TestNeither(t *testing.T) {}
`
func Testing(t *testing.T) {}
func TestMain(m *testing.M) {}
func FuzzIt(f *testing.F) {}
func ExampleArea() {
	fmt.Println(1)
	// Output: 1
}
func ExampleSilent() {
}
'''
    found = {test.name: test.line for test in read_tests("p", "a_test.go", text)}
    assert list(found) == ["TestArea", "TestBad", "TestCases", "TestLater", "FuzzIt", "ExampleArea"] and found["TestBad"] == 10


def test_a_choice_of_tests_and_what_a_user_types():
    assert pattern_of(["TestA", "TestB/one_(1)"]) == r"^TestA$|^TestB$/^one_\(1\)$"
    assert command_of(f"{T}TestArea") == "go test -run '^TestArea$' ./geo" and command_of("a_test.go") == "go test ."


def test_the_benchmarks_are_read_from_the_sources():
    text = GO["geo/geo_test.go"] + '''
// func BenchmarkNo(b *testing.B) {}
const s = `
func BenchmarkNeither(b *testing.B) {}
`
func Benchmarkjoin(b *testing.B) {}
const said = "func BenchmarkInAString(b *testing.B) {}"
func BenchmarkJoin(b *testing.B) {
	for i := 0; i < b.N; i++ {
		Area(2, 3)
	}
}
func BenchmarkÉté(b *testing.B) {}
'''
    found = {bench.name: bench.line for bench in benchmarks_of("p", "a_test.go", text)}
    assert list(found) == ["BenchmarkJoin", "BenchmarkÉté"] and found["BenchmarkJoin"] == 33
    assert found["BenchmarkÉté"] == 38


def test_what_go_list_says():
    said = '{"Dir": "/p/cmd/x", "ImportPath": "e.com/x/v2", "Name": "main", "GoFiles": ["a.go", "b.go"]}\n{"Dir": "/p", "ImportPath": "e.com/p", "Name": "p", "XTestGoFiles": ["p_test.go"]}'
    program, library = packages_of(said, lambda path: "func main() {}" if path.name == "b.go" else "")
    assert (program.program, program.main_file) == ("x", "b.go") and (library.program, library.test_files) == ("", ("p_test.go",))
    assert used_modules('{"Use": [{"DiskPath": "./a"}]}') == ["./a"]


def _place_of(file, line):
    path = file.removeprefix("/home/ann/demo/")
    return (path, line - 1) if path in ("count.go", "count_test.go") else None


def test_the_races_of_one_test():
    [(place, said, notes)] = races_of([*RACE.splitlines(), *RACE.splitlines()], _place_of)  # the same line is said once
    assert (place, said) == (("count.go", 6), RACE_WORDS)
    assert notes == [
        "count.go:7:1: written before by goroutine 9",
        "count.go:13:1: goroutine 8 started here",
        "count.go:13:1: goroutine 9 started here",
    ]
    main = RACE.replace("goroutine 9:", "main goroutine:")
    assert races_of(main.splitlines(), _place_of)[0][2][0] == "count.go:7:1: written before by main goroutine"


def test_what_is_no_race_of_the_project():
    assert races_of(["    geo_test.go:5: wrong", "==================", "FAIL"], _place_of) == []
    assert races_of(RACE.replace("/home/ann/demo", "/opt/other").splitlines(), _place_of) == []
    assert races_of(["WARNING: DATA RACE"], _place_of) == []
    assert races_of(RACE.splitlines()[:6], _place_of) == [(("count.go", 6), RACE_WORDS, [])]  # the program ended there


def test_go_refuses_to_look_for_races(tmp_path):
    for said, why in (
        ("go: -race requires cgo; enable cgo by setting CGO_ENABLED=1", "C compiler"), ('cgo: C compiler "gcc" not found: exec: "gcc"', "C compiler"),
        ("-race is not supported on linux/386", "linux/386"), ("FAIL", None),
    ):
        messages = GoMessages(tmp_path)
        messages.read(said)
        assert (why in messages.no_races) if why else not messages.no_races


def test_the_colours_that_go_breaks_are_whole_again(tmp_path):
    """go 1.25 takes the escape letter out of what a test writes straight to its output."""
    messages = GoMessages(tmp_path)
    event = {"Action": "output", "Package": "p", "Test": "TestE2e"}
    shown = [messages.read(json.dumps({**event, "Output": said})) for said in ("  [38;5;9m[FAILED] no\x1b[0m\n", "[0m[1mx[0m\n", "a[12] = b[3m] [m\n")]
    assert shown == [["  \x1b[38;5;9m[FAILED] no\x1b[0m"], ["\x1b[0m\x1b[1mx\x1b[0m"], ["a[12] = b\x1b[3m] [m"]]
    assert messages.tests["p", "TestE2e"].lines == [line for lines in shown for line in lines]


def test_what_the_c_compiler_says_for_cgo(tmp_path):
    messages = GoMessages(tmp_path)
    for line in ("a.h:3:9: note: declared here", "a.go:4:2: warning: 'old' is deprecated [-W]", "a.c:5:1: fatal error: b.h: No such file", "a.go:6:1: undefined: x"):
        messages.read(line)
    told = [(fact.location.path, fact.data["severity"], fact.message) for fact in messages.problems(True, [])]
    assert told == [("a.go", "warning", "'old' is deprecated [-W]"), ("a.c", "error", "b.h: No such file"), ("a.go", "error", "undefined: x")]


def test_a_program_that_prints_json_is_shown_as_it_is(tmp_path):
    messages = GoMessages(tmp_path)
    for line in ('{"Action": 3}', '{"Action": "output"', "{}", '{"Action": "output", "Test": "T"}'):
        messages.read(line)
    assert messages.problems(True, []) == []


@pytest.mark.parametrize("other", ["meson.build", "CMakeLists.txt", "fpga.toml", "Cargo.toml"])
def test_another_build_system_at_the_root_wins(opened, tmp_path, other):
    assert build_system(opened(write(tmp_path, {**GO, other: ""}, trusted=False))) != "go"


def test_nothing_runs_in_a_folder_that_is_not_trusted(opened, tmp_path, monkeypatch):
    from candide.core.runner import LocalRunner

    ran = []
    monkeypatch.setattr(LocalRunner, "run", lambda self, argv, *_args, **_how: ran.append(argv))
    core = opened(write(tmp_path, GO, trusted=False))
    time.sleep(0.2)
    for command in ("build", "check", "test"):
        with pytest.raises(ToolError):
            core.commands.run(f"go.{command}")
    assert ran == [] and core.commands.run("go.model").targets == ()


@needs_go
def test_it_is_known_built_and_run(opened, tmp_path):
    core = opened(write(tmp_path, GO))
    model = _looked_at(core)
    assert [(target.name, target.type, target.source) for target in model.targets] == [("hello", "executable", "cmd/hello/main.go")]
    assert core.commands.run("go.tests") == [T + name for name in ("TestArea", "TestBad", "TestCases", "TestLater")]
    built = core.commands.run("go.build")
    assert (built.exit_code, built.command) == (0, "go build -v ./...")
    assert pathlib.Path(model.targets[0].filenames[0]).is_file() and not list(tmp_path.glob("hello*"))
    for command, about in (("run.target", {"target": "hello"}), ("run.file", {"path": "cmd/hello/main.go"})):
        assert core.commands.run(command, **about) == "exited with code 0"
        assert "area 6" in "\n".join(core.output.last("run")[1])
    (tmp_path / "geo/geo.go").write_text("package geo\n\nfunc Area(w, h int) int { return x }\n")
    assert core.commands.run("go.build").errors == 1
    [problem] = facts(core, "diagnostic")
    assert (problem["path"], problem["start_line"], problem["message"]) == ("geo/geo.go", 2, "undefined: x")


@needs_go
def test_it_is_checked(opened, tmp_path):
    core = opened(write(tmp_path, {**GO, "geo/more.go": 'package geo\n\nimport "fmt"\n\nfunc Say() { fmt.Printf("%d\\n", "a") }\n'}))
    _looked_at(core)
    said = core.commands.run("go.check")
    assert said.exit_code != 0 and said.warnings == 1 and said.command == "go vet ./..."
    core.commands.run("go.build")
    [problem] = facts(core, "diagnostic")
    assert (problem["path"], problem["start_line"]) == ("geo/more.go", 4) and "Printf" in problem["message"]


@needs_go
def test_it_is_tested(opened, tmp_path):
    core = opened(write(tmp_path, GO))
    _looked_at(core)
    tested = core.commands.run("go.test")
    cases = [f"{T}TestCases::one_side", f"{T}TestCases::two"]
    assert set(tested.failed_tests) == {T + "TestBad", cases[1]}
    found = results(core, "go")
    assert {name: result.result for name, result in found.items()} == {T + "TestArea": "OK", T + "TestBad": "FAIL", cases[0]: "OK", cases[1]: "FAIL", T + "TestLater": "SKIP"}
    assert found[T + "TestBad"].failed_at[0] == "geo/geo_test.go" and "got 1" in found[T + "TestBad"].output
    assert (found[cases[1]].message, found[cases[1]].failed_at) == ("no two", ("geo/geo_test.go", 19))
    assert T + "TestCases" not in core.commands.run("go.tests") and cases[0] in core.commands.run("go.tests")

    only = core.commands.run("go.test", names=[cases[0], T + "TestArea"])
    assert only.exit_code == 0 and set(results(core, "go")) == {cases[0], T + "TestArea", T + "TestCases"}
    assert core.commands.run("go.test", names=["geo"]).failed_tests == tested.failed_tests
    with pytest.raises(ToolError):
        core.commands.run("go.test", names=["-exec=sh"])


def _runs_kept(core):
    return core.facts.query("select count(*) as n from runs where source = 'meson.test'")[0]["n"]


@needs_go
def test_the_tests_run_for_races_between_goroutines(opened, tmp_path):
    if not _races_here():
        pytest.skip("go finds races with a C compiler only")
    core = opened(write(tmp_path, {**GO, "geo/race_test.go": RACING}))
    _looked_at(core)
    said = core.commands.run("go.find_races")
    raced, both = (f"geo/race_test.go::{name}" for name in ("TestRaces", "TestRacesAndFails"))
    assert said.exit_code != 0 and "-race" in said.command and {raced, both} <= set(said.failed_tests)
    told = results(core, "go")
    assert (told[raced].message, told[raced].failed_at[0]) == (RACE_WORDS, "geo/race_test.go")
    assert told[both].message == "counted twice"  # its own error first
    failure = next(fact for fact in core.facts.all("diagnostic") if fact.message == f"{raced}: {RACE_WORDS}")
    assert any("written before by" in note for note in failure.data["notes"])
    assert _runs_kept(core) == 0  # no time of it compares with the others
    assert "-race" in core.commands.run("go.test", names=[raced]).command  # it would pass without
    (tmp_path / "geo/race_test.go").write_text(RACING.replace("count++", "_ = count"))
    assert "-race" in core.commands.run("go.test", names=[raced]).command
    assert "-race" not in core.commands.run("go.test", names=[raced]).command and _runs_kept(core) == 1


@needs_go
def test_a_race_while_no_test_runs(opened, tmp_path):
    if not _races_here():
        pytest.skip("go finds races with a C compiler only")
    main = 'package geo\n\nimport (\n\t"os"\n\t"testing"\n)\n\nfunc TestMain(m *testing.M) {\n\tn, done := 0, make(chan bool)\n\tgo func() {\n\t\tn++\n\t\tdone <- true\n\t}()\n\tn++\n\t<-done\n\tos.Exit(m.Run())\n}\n'
    core = opened(write(tmp_path, {**GO, "geo/main_test.go": main}))
    _looked_at(core)
    said = core.commands.run("go.find_races")
    assert said.exit_code != 0 and said.errors == 1
    [race] = [fact for fact in core.facts.all("diagnostic") if fact.message == RACE_WORDS]
    assert race.location.path == "geo/main_test.go" and race.data["notes"] and "_testmain" not in str(race.data["notes"])


@needs_go
def test_a_test_that_logs_and_panics_says_the_panic(opened, tmp_path):
    core = opened(write(tmp_path, {**GO, "geo/log_test.go": 'package geo\n\nimport "testing"\n\nfunc TestLogs(t *testing.T) {\n\tt.Log("a note")\n\tpanic("oh no")\n}\n'}))
    _looked_at(core)
    core.commands.run("go.test")
    assert results(core, "go")["geo/log_test.go::TestLogs"].message.startswith("panic: oh no")


@needs_go
def test_go_says_it_needs_a_compiler_for_races(opened, tmp_path, monkeypatch):
    monkeypatch.setenv("CGO_ENABLED", "0")
    core = opened(write(tmp_path, GO))
    _looked_at(core)
    with pytest.raises(ToolError) as said:
        core.commands.run("go.find_races")
    assert str(said.value) == "go finds races only with a C compiler, and there is none: File > Set Up Tools says how to get one"


@needs_go
def test_a_panic_and_a_mistake_in_the_sources(opened, tmp_path):
    core = opened(write(tmp_path, {**GO, "geo/panic_test.go": 'package geo\n\nimport "testing"\n\nfunc TestPanics(t *testing.T) {\n\tpanic("oh no")\n}\n'}))
    _looked_at(core)
    core.commands.run("go.test_one", name="geo/panic_test.go::TestPanics")
    result = results(core, "go")["geo/panic_test.go::TestPanics"]
    assert result.result == "FAIL" and "oh no" in result.message and result.failed_at == ("geo/panic_test.go", 5)
    (tmp_path / "geo/panic_test.go").write_text("package geo\n\nvar a int = \"\"\n")
    tested = core.commands.run("go.test")
    assert tested.errors == 1 and tested.failed_tests == ()
    assert facts(core, "diagnostic")[0]["path"] == "geo/panic_test.go"


@needs_go
def test_a_test_knows_its_program_once_built(opened, tmp_path):
    core = opened(write(tmp_path, GO))
    _looked_at(core)
    assert core.commands.run("go.build_test", name=T + "TestArea", for_debugger=True).exit_code == 0
    test = next(test for test in core.commands.run("go.model").tests if test.name == T + "TestArea")
    assert test.command[1:] == ("-test.run=^TestArea$", "-test.v") and test.folder == str(tmp_path / "geo")


BENCH_AT_THE_TOP = '''package demo

import "testing"

func BenchmarkDouble(b *testing.B) {
	for i := 0; i < b.N; i++ {
		Double(2)
	}
}
'''
BENCH_IN_GEO = '''package geo

import "testing"

func BenchmarkArea(b *testing.B) {
	for i := 0; i < b.N; i++ {
		Area(2, 3)
	}
}
'''


def _benchmarks(core):
    """The model's benchmarks, once those of the two packages are read."""

    def read():
        found = [target for target in core.commands.run("go.model").targets if target.type == "benchmark"]
        return found if len(found) == 2 else None

    return until(read)


@needs_go
def test_a_benchmark_is_a_target_which_runs(opened, tmp_path):
    double = "package demo\n\nfunc Double(n int) int {\n\treturn 2 * n\n}\n"
    core = opened(write(tmp_path, {**GO, "demo.go": double, "demo_test.go": BENCH_AT_THE_TOP, "geo/area_bench_test.go": BENCH_IN_GEO}))
    top, geo = _benchmarks(core)
    assert [target.name for target in core.commands.run("go.model").targets] == ["hello", "BenchmarkDouble", "BenchmarkArea (geo)"]
    assert (top.source, top.line, top.folder) == ("demo_test.go", 4, str(tmp_path))
    assert (geo.source, geo.line, geo.folder) == ("geo/area_bench_test.go", 4, str(tmp_path))
    assert top.command[1:] == ("test", "-run=^$", "-bench=^BenchmarkDouble$", "-benchmem", ".")
    assert geo.command[1:] == ("test", "-run=^$", "-bench=^BenchmarkArea$", "-benchmem", "./geo")
    assert top.id != geo.id and not any("Benchmark" in name for name in core.commands.run("go.tests"))
    assert core.commands.run("run.target", target="BenchmarkArea (geo)") == "exited with code 0"
    assert "ns/op" in "\n".join(core.output.last("run")[1])
    assert core.commands.run("go.build_target", target="BenchmarkArea (geo)").exit_code == 0
    assert "-gcflags=all=-N -l" in core.commands.run("go.build_target", target="BenchmarkArea (geo)", for_debugger=True).command
    assert target_made_of(core, "geo/area_bench_test.go") is None  # "Run File" on a file of tests is about the tests


@needs_go
def test_two_programs_of_one_name_are_both_built(opened, tmp_path):
    twin = 'package main\n\nfunc main() { println("twin") }\n'
    core = opened(write(tmp_path, {**GO, "tools/hello/main.go": twin}))
    targets = until(lambda: (found := core.commands.run("go.model").targets) if len(found) == 2 else None)
    assert [target.name for target in targets] == ["example.com/demo/cmd/hello", "example.com/demo/tools/hello"]
    assert core.commands.run("go.build").exit_code == 0
    assert [pathlib.Path(target.filenames[0]).is_file() for target in targets] == [True, True]


@needs_go
def test_the_modules_that_go_work_puts_together(opened, tmp_path):
    files = {f"one/{name}": text for name, text in GO.items()} | {"go.work": "go 1.21\n\nuse ./one\n"}
    core = opened(write(tmp_path, files))
    assert [target.source for target in _looked_at(core).targets] == ["one/cmd/hello/main.go"]
    assert core.commands.run("go.test", names=[f"one/{T}TestArea"]).exit_code == 0


@needs_go
def test_the_lines_its_tests_run(opened, tmp_path):
    more = {"geo/geo.go": GO["geo/geo.go"] + "\nfunc Sign(n int) int {\n\tif n < 0 {\n\t\treturn -1\n\t}\n\treturn 1\n}\n"}
    core = opened(write(tmp_path, {**GO, **more}))
    _looked_at(core)
    assert core.commands.run("go.test").coverage == ""
    tested = core.commands.run("go.test", names=[T + "TestArea"], coverage=True)
    assert tested.coverage == "25 % of the lines run" and "cover" not in tested.command.replace("-coverpkg", "")
    found = {fact.location.path: (fact.data["covered"], fact.data["missed"]) for fact in core.facts.all("coverage")}
    assert found == {"geo/geo.go": ([3], [7, 8, 10])}


@pytest.mark.parametrize("files, modules", [
    ({"go.mod"}, [""]), ({"go.work", "a/go.mod"}, [""]), ({"go.mod", "tools/go.mod"}, ["", "tools"]),
    ({"b/go.mod", "a/x/go.mod", "a/x/y/go.mod", "vendor/c/go.mod", "testdata/go.mod", ".hidden/go.mod"}, ["a/x", "b"]),
    ({"api/go.work", "api/one/go.mod", "web/go.mod"}, ["api", "web"]),
])
def test_where_the_modules_are(tmp_path, files, modules):
    assert modules_of(write(tmp_path, dict.fromkeys(files, ""), trusted=False)) == modules


def test_a_link_to_a_folder_elsewhere_is_no_module(tmp_path):
    write(tmp_path, {"out/go.mod": ""}, trusted=False)
    (tmp_path / "p").mkdir()
    (tmp_path / "p/api").symlink_to(tmp_path / "out", target_is_directory=True)
    assert modules_of(tmp_path / "p") == []


@pytest.mark.parametrize("other", ["meson.build", "package.json"])
def test_a_module_below_beside_another_build_system(opened, tmp_path, other):
    assert build_system(opened(write(tmp_path, {"api/go.mod": GO["go.mod"], other: "{}"}, trusted=False))) != "go"


@needs_go
def test_the_modules_of_the_folders_below_one_at_a_time(opened, tmp_path):
    other = {"web/go.mod": "module example.com/web\n\ngo 1.21\n", "web/main.go": "package main\n\nfunc main() { println(1) }\n", "web/w_test.go": 'package main\n\nimport "testing"\n\nfunc TestWeb(t *testing.T) {}\n'}
    core = opened(write(tmp_path, {f"api/{name}": text for name, text in GO.items()} | other))
    [target] = _looked_at(core).targets
    assert build_system(core) == "go" and core.commands.run("go.folders") == ["api", "web"] and target.source == "api/cmd/hello/main.go"
    assert core.commands.run("go.build").command == "cd api && go build -v ./..." and pathlib.Path(target.filenames[0]).is_file()
    assert core.commands.run("run.target", target="hello") == "exited with code 0"
    adds = f"api/{T}TestArea"
    assert core.commands.run("go.test", names=[adds]).exit_code == 0 and results(core, "go")[adds].result == "OK"
    assert next(test.typed for test in core.commands.run("go.model").tests if test.name == adds) == "cd api && go test -run '^TestArea$' ./geo"
    assert f"api/{T}TestBad" in core.commands.run("go.test", coverage=True).failed_tests and "api/geo/geo.go" in [fact.location.path for fact in core.facts.all("coverage")]
    (tmp_path / "api/geo/geo.go").write_text("package geo\n\nfunc Area(w, h int) int { return x }\n")
    core.commands.run("go.build")
    assert facts(core, "diagnostic")[0]["path"] == "api/geo/geo.go"

    core.commands.run("go.select", name="web")
    until(lambda: core.commands.run("go.tests") == ["web/w_test.go::TestWeb"])
    assert [target.name for target in core.commands.run("go.model").targets] == ["web"] and core.commands.run("go.model").results == ()
    assert core.commands.run("go.test").exit_code == 0
    with pytest.raises(ToolError, match="no test named"):
        core.commands.run("go.build_test", name=adds)


TESTIFY = """=== RUN   TestDiff
    diff_test.go:130: 
        \tError Trace:\t/p/cmd/diff_test.go:130
        \t            \t\t\t/p/cmd/other.go:3
        \tError:      \tNot equal: 
        \t            \texpected: 1
        \t            \tactual  : 2
        \t            \t
        \t            \tDiff:
        \t            \t--- Expected
        \tTest:       \tTestDiff
        \tMessages:   \tthe two sides
"""


@pytest.mark.parametrize(("said", "message"), [
    (TESTIFY, "Not equal: expected: 1 actual  : 2: the two sides"),
    ("    diff_test.go:130: \n        want 1\n        have 2\n", "want 1"),
    ("    diff_test.go:130: one line\n", "one line"),
])
def test_a_reason_on_the_lines_below_the_place(tmp_path, said, message):
    (tmp_path / "diff_test.go").write_text("")
    assert go_tests._told(TestRun("fail", 0.0, said.split("\n")), tmp_path, tmp_path) == (("diff_test.go", 129), message)


def test_a_test_that_ends_the_program_is_a_problem_at_its_own_line(tmp_path):
    run = TestRun("", 0.0, ["=== RUN   TestIt", "=== CONT  TestIt", "2026/12/28 08:58:22 Error in state.json!", ""])
    [(result, _test)] = go_tests.results_of({("p", "TestIt"): run}, [go_tests.Written("a_test.go::TestIt", "a_test.go", 4, "p", "TestIt")], {"p": tmp_path}, tmp_path)
    assert (result.failed_at, result.message) == (("a_test.go", 4), "the program ended in this test: 2026/12/28 08:58:22 Error in state.json!")
