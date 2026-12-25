"""Go projects, with the real go."""

import pathlib
import time

import pytest
from tests_helpers_toolchain import GO, facts, needs_go, results, until, write

from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.plugins.go_messages import GoMessages
from candide.plugins.go_project import packages_of, used_modules
from candide.plugins.go_tests import command_of, pattern_of, tests_of as read_tests
from candide.plugins.toolchain import ToolError

T = "geo/geo_test.go::"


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


def test_what_go_list_says():
    said = '{"Dir": "/p/cmd/x", "ImportPath": "e.com/x/v2", "Name": "main", "GoFiles": ["a.go", "b.go"]}\n{"Dir": "/p", "ImportPath": "e.com/p", "Name": "p", "XTestGoFiles": ["p_test.go"]}'
    program, library = packages_of(said, lambda path: "func main() {}" if path.name == "b.go" else "")
    assert (program.program, program.main_file) == ("x", "b.go") and (library.program, library.test_files) == ("", ("p_test.go",))
    assert used_modules('{"Use": [{"DiskPath": "./a"}]}') == ["./a"]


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
