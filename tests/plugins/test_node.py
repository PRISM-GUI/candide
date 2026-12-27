"""Node projects, with the real node and npm: Candide brings both. vitest and jest are played by a few lines."""

import json
import os
import threading
import time

import pytest
from tests_helpers_toolchain import NODE, facts, fake_framework, results, until, write

from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.plugins.toolchain import ToolError

T = "test/sum.test.mjs::"
posix = pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")

SCRIPTS_BESIDE = json.dumps({"scripts": {"where": "node -e \"console.log('in ' + process.cwd())\""}})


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
    return until(lambda: (model := core.commands.run("node.model")).targets and model.tests and model)


@pytest.mark.parametrize("other", ["meson.build", "CMakeLists.txt", "fpga.toml", "Cargo.toml", "go.mod"])
def test_another_build_system_at_the_root_wins(opened, tmp_path, other):
    assert build_system(opened(write(tmp_path, {**NODE, other: ""}, trusted=False))) != "node"


def test_nothing_runs_in_a_folder_that_is_not_trusted(opened, tmp_path, monkeypatch):
    from candide.core.runner import LocalRunner

    ran = []
    monkeypatch.setattr(LocalRunner, "run", lambda self, argv, *_args, **_how: ran.append(argv))
    core = opened(write(tmp_path, NODE, trusted=False))
    time.sleep(0.2)
    for command, about in {"build": {}, "build_target": {"target": "hello"}, "test": {}, "install": {}}.items():
        with pytest.raises(ToolError):
            core.commands.run(f"node.{command}", **about)
    core.workspace.active_build and core.commands.run("run.target", target="hello")
    assert ran == [] and core.commands.run("node.model").targets == () and core.commands.run("node.lacks") == ""


def test_what_runs_the_projects_code_asks(opened, tmp_path):
    asks = {info.name.removeprefix("node.") for info in opened(write(tmp_path, NODE, trusted=False)).commands.list() if info.name.startswith("node.") and info.mutating}
    assert asks == {"build", "build_target", "test", "test_one", "install"}


def test_an_option_given_to_a_script_is_not_npms(opened, tmp_path):
    core = opened(write(tmp_path, NODE))
    _looked_at(core)
    core.commands.run("run.target", target="hello", arguments="--loud x")
    assert "hello --loud x" in core.output.last("run")[1]


def test_its_scripts_are_run(opened, tmp_path):
    core = opened(write(tmp_path, NODE))
    model = _looked_at(core)
    assert [(target.name, target.type) for target in model.targets] == [("build", "script"), ("hello", "script"), ("test", "script")]
    assert core.commands.run("run.target", target="hello") == "exited with code 0"
    assert "hello " in "\n".join(core.output.last("run")[1])
    built = core.commands.run("node.build")
    assert (built.exit_code, built.errors, built.command) == (2, 1, "npm run build")
    [problem] = facts(core, "diagnostic")
    assert (problem["path"], problem["start_line"]) == ("src/a.ts", 2)
    with pytest.raises(ToolError):
        core.commands.run("node.build_target", target="nothing")


def test_nodes_own_tests(opened, tmp_path):
    core = opened(write(tmp_path, NODE))
    _looked_at(core)
    written = [T + name for name in ("sum::adds", "sum::fails (often)", "parent", "later")]
    assert core.commands.run("node.tests") == written
    tested = core.commands.run("node.test")
    assert tested.failed_tests == (written[1],) and tested.command.startswith("npm run test")
    found = results(core, "node")
    assert {name: result.result for name, result in found.items()} == {
        written[0]: "OK", written[1]: "FAIL", T + "parent::inner": "OK", written[2]: "OK", written[3]: "SKIP"}
    assert "2 == 3" in found[written[1]].output
    failed = next(fact for fact in facts(core, "test") if fact["message"] == "FAIL")
    assert (failed["path"], failed["start_line"]) == ("test/sum.test.mjs", 6)  # where it failed

    only = core.commands.run("node.test", names=[written[0]])
    assert only.exit_code == 0 and list(results(core, "node")) == [written[0]]
    assert core.commands.run("node.test", names=["test/sum.test.mjs"]).failed_tests == (written[1],)
    for wrong in ("--eval=1", "../other.mjs", "a::b"):
        with pytest.raises(ToolError):
            core.commands.run("node.test", names=[wrong])


def test_a_file_that_does_not_load(opened, tmp_path):
    core = opened(write(tmp_path, {**NODE, "test/bad.test.mjs": "import { test } from 'node:test';\ntest('one', () => {});\nlet a = ;\n"}))
    _looked_at(core)
    core.commands.run("node.test")
    assert results(core, "node")["test/bad.test.mjs"].result == "ERROR" and results(core, "node")[T + "sum::adds"].result == "OK"
    (tmp_path / "test/bad.test.mjs").write_text("import { test } from 'node:test';\ntest('one', () => {});\n")
    assert core.commands.run("node.test", names=["test/bad.test.mjs"]).exit_code == 0
    assert "test/bad.test.mjs" not in core.commands.run("node.tests")


def test_a_script_it_does_not_know_is_one_test(opened, tmp_path):
    package = {"scripts": {"test": "node check.mjs"}}
    core = opened(write(tmp_path, {"package.json": json.dumps(package, indent=1), "check.mjs": 'console.log("it is bad"); process.exit(1);'}))
    [test] = _looked_at(core).tests
    assert (test.name, test.path, test.line) == ("package.json::test", "package.json", 2)
    assert core.commands.run("node.test").failed_tests == ("package.json::test",)
    assert "it is bad" in results(core, "node")["package.json::test"].output


FAKE = """
import fs from 'node:fs';
const args = process.argv.slice(2);
fs.writeFileSync('args.json', JSON.stringify(args));
const out = args.find((a) => a.startsWith('--outputFile')).split('=').slice(1).join('=');
const one = (title, status) => ({ ancestorTitles: ['sum'], title, status, duration: 5, failureMessages: status === 'failed' ? ['Error: no\\n at ' + process.cwd() + '/a.test.ts:3:1'] : [] });
fs.writeFileSync(out, JSON.stringify({ testResults: [{ name: process.cwd() + '/a.test.ts', status: 'failed', assertionResults: [one('adds', 'failed'), one('waits', args.includes('-t') ? 'skipped' : 'passed')] }] }));
process.exit(1);
"""


@posix
@pytest.mark.parametrize("name, script, start", [("vitest", "vitest --config v.ts", ["run", "a.test.ts"]), ("jest", "jest --config v.ts", ["--runTestsByPath", "a.test.ts"])])
def test_vitest_and_jest(opened, tmp_path, name, script, start):
    files = {"package.json": json.dumps({"scripts": {"test": script}, "devDependencies": {name: "1"}}), "a.test.ts": "describe('sum', () => {\n  it('adds', () => {});\n  it('waits', () => {});\n});\n"}
    fake_framework(write(tmp_path, files), name, FAKE)
    core = opened(tmp_path)
    _looked_at(core)
    asked = lambda: json.loads((tmp_path / "args.json").read_text())
    assert core.commands.run("node.test").failed_tests == ("a.test.ts::sum::adds",)
    assert asked()[:2] == ["--config", "v.ts"] and {name: result.result for name, result in results(core, "node").items()} == {"a.test.ts::sum::adds": "FAIL", "a.test.ts::sum::waits": "OK"}
    core.commands.run("node.test_one", name="a.test.ts::sum::adds")
    assert asked()[:2] == start and asked()[2:6] == ["--config", "v.ts", "-t", "^(?:sum(?: >)? adds)$"]
    assert list(results(core, "node")) == ["a.test.ts::sum::adds"]  # what was not chosen keeps its result
    core.commands.run("node.test", names=["a.test.ts"])
    assert "-t" not in asked()


@posix
def test_a_test_alone_has_the_variables_its_script_gives(opened, tmp_path, monkeypatch):
    """jest cannot read a module in the ES form without its option of node."""
    monkeypatch.setenv("MY_KEY", "a secret")
    script = "NODE_OPTIONS=--experimental-vm-modules TZ=UTC KEY=$MY_KEY jest"
    files = {"package.json": json.dumps({"scripts": {"test": script}, "devDependencies": {"jest": "1"}}), "a.test.ts": "it('adds', () => {});\nit('waits', () => {});\n"}
    fake_framework(write(tmp_path, files), "jest", "import fs from 'node:fs';\nfs.writeFileSync('env.json', JSON.stringify([process.env.NODE_OPTIONS, process.env.TZ, process.env.KEY]));")
    core = opened(tmp_path)
    _looked_at(core)
    core.commands.run("node.test_one", name="a.test.ts::adds")
    assert json.loads((tmp_path / "env.json").read_text()) == ["--experimental-vm-modules", "UTC", "a secret"]
    for asked in (core.commands.run("node.test_command", name="a.test.ts::adds"), core.commands.run("node.test_reported", name="a.test.ts::adds", report="r")):
        assert dict(asked.environment) == {"NODE_OPTIONS": "--experimental-vm-modules", "TZ": "UTC", "KEY": ""}  # any agent may read it


@posix
def test_the_packages_are_installed_when_asked(opened, tmp_path):
    files = {"package.json": json.dumps({"scripts": {"test": "vitest"}, "dependencies": {"near": "file:./near"}}), "near/package.json": '{"name": "near", "version": "1.0.0"}', "a.test.ts": "it('a', () => {})"}
    core = opened(write(tmp_path, files))
    _looked_at(core)
    assert core.commands.run("node.lacks") == "npm install"
    with pytest.raises(ToolError, match="vitest is not installed: npm install"):
        core.commands.run("node.test", names=["a.test.ts"])
    assert core.commands.run("node.install").exit_code == 0
    assert core.commands.run("node.lacks") == ""
    assert (tmp_path / "node_modules/near").exists()


def test_a_package_manager_that_is_not_there(opened, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None)
    core = opened(write(tmp_path, {**NODE, "pnpm-lock.yaml": ""}))
    _looked_at(core)
    with pytest.raises(ToolError, match="for pnpm, which is not installed"):
        core.commands.run("node.build")


def test_the_scripts_are_run_by_the_manager_of_the_lock_file(opened, tmp_path, monkeypatch):
    shown = tmp_path / "bin/pnpm"
    core = opened(write(tmp_path / "p", {**NODE, "pnpm-lock.yaml": ""}))
    write(tmp_path, {"bin/pnpm": '#!/bin/sh\necho "pnpm got $@"\n'}, trusted=False)
    shown.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shown.parent}{os.pathsep}{os.environ['PATH']}")
    _looked_at(core)
    assert core.commands.run("node.build").command == "pnpm run build"
    assert "pnpm got run build" in "\n".join(core.output.last("build")[1])


def _lines(core):
    return {fact.location.path: (fact.data["covered"], fact.data["missed"]) for fact in core.facts.all("coverage")}


def test_the_lines_that_nodes_tests_run(opened, tmp_path):
    files = {
        "package.json": NODE["package.json"], "sign.mjs": "export function sign(n) {\n  if (n < 0) {\n    return -1;\n  }\n\n  // else\n  return 1;\n}\n",
        "test/sign.test.mjs": "import { test } from 'node:test';\nimport { sign } from '../sign.mjs';\ntest('less', () => { sign(-1); });\ntest('more', () => { sign(1); });\n",
    }
    core = opened(write(tmp_path, files))
    _looked_at(core)
    tested = core.commands.run("node.test", names=["test/sign.test.mjs::less"], coverage=True)
    assert tested.coverage.endswith("% of the lines run") and _lines(core)["sign.mjs"] == ([0, 1, 2], [6])
    whole = core.commands.run("node.test", coverage=True)
    assert whole.exit_code == 0 and set(results(core, "node")) == {"test/sign.test.mjs::less", "test/sign.test.mjs::more"} and _lines(core)["sign.mjs"][1] == []


COUNTS = """
import fs from 'node:fs';
const args = process.argv.slice(2), said = (name) => args.find((each) => each.startsWith(name))?.slice(name.length);
fs.writeFileSync('args.json', JSON.stringify(args));
const folder = said('--coverage.reportsDirectory=') ?? said('--coverageDirectory=');
if (folder) { fs.mkdirSync(folder, { recursive: true }); fs.writeFileSync(folder + '/lcov.info', 'SF:a.ts\\nDA:1,1\\nDA:2,0\\nend_of_record\\nSF:/etc/passwd\\nDA:1,1\\n'); }
fs.writeFileSync(said('--outputFile.json=') ?? said('--outputFile='), JSON.stringify({ testResults: [{ name: process.cwd() + '/a.test.ts', status: 'passed', assertionResults: [{ ancestorTitles: [], title: 'one', status: 'passed', duration: 1, failureMessages: [] }] }] }));
"""


def test_closing_ends_tests_that_never_do(tmp_path):
    core = open_workspace(write(tmp_path, {"package.json": json.dumps({"scripts": {"test": "node wait.mjs"}}), "wait.mjs": "console.log('here');\nsetInterval(() => {}, 1000);\n"}))
    _looked_at(core)
    running = core.builder.submit(core.commands.run, "node.test")
    until(lambda: any("here" in line for line in (core.output.last("build") or core.output.last("tests") or (None, []))[1]))
    started = time.monotonic()
    threading.Timer(20, lambda: core.commands.run("node.cancel")).start()  # a test that fails must end too
    core.close()
    assert time.monotonic() - started < 10 and running.done()


@posix
def test_the_tests_of_a_react_app_run_once_and_end(opened, tmp_path):
    """`react-scripts test` is jest that waits for a file to change, unless told not to."""
    files = {"package.json": json.dumps({"scripts": {"test": "react-scripts test --env=jsdom"}}), "a.test.ts": "describe('sum', () => {\n  it('adds', () => {});\n});\n"}
    fake_framework(write(tmp_path, files), "react-scripts", FAKE)
    core = opened(tmp_path)
    _looked_at(core)
    asked = lambda: json.loads((tmp_path / "args.json").read_text())
    assert core.commands.run("node.test").failed_tests == ("a.test.ts::sum::adds",)
    assert asked()[:2] == ["test", "--env=jsdom"] and asked().count("--watchAll=false") == 1
    core.commands.run("node.test_one", name="a.test.ts::sum::adds")
    assert asked()[:4] == ["test", "--runTestsByPath", "a.test.ts", "--env=jsdom"] and asked().count("--watchAll=false") == 1


@posix
@pytest.mark.parametrize("name", ["vitest", "jest", "react-scripts"])
def test_the_lines_that_vitest_and_jest_tell_of(opened, tmp_path, name):
    files = {"package.json": json.dumps({"scripts": {"test": f"{name} test" if name == "react-scripts" else name}}), "a.test.ts": "it('one', () => {});\n", "a.ts": "one();\ntwo();\n"}
    fake_framework(write(tmp_path, files), name, COUNTS)
    core = opened(tmp_path)
    _looked_at(core)
    if name == "vitest":
        assert "npm install -D @vitest/coverage-v8" in core.commands.run("node.test", coverage=True).coverage and results(core, "node")["a.test.ts::one"].result == "OK"
        (tmp_path / "node_modules/@vitest/coverage-v8").mkdir(parents=True)
    assert core.commands.run("node.test", coverage=True).coverage == "50 % of the lines run"
    assert _lines(core) == {"a.ts": ([0], [1])}


def test_a_script_nobody_knows_has_no_coverage(opened, tmp_path):
    core = opened(write(tmp_path, {"package.json": json.dumps({"scripts": {"test": "node hello.mjs"}}), "hello.mjs": ""}))
    _looked_at(core)
    assert "only vitest, jest and node" in core.commands.run("node.test", coverage=True).coverage


BELOW = {f"web/{name}": text for name, text in NODE.items()} | {
    "api/package.json": json.dumps({"scripts": {"test": "node --test", "start": "node start.mjs"}}),
    "api/one.test.mjs": "import { test } from 'node:test';\ntest('one', () => {});\n", "main.py": "",
}


def test_the_packages_of_the_folders_below(opened, tmp_path):
    core = opened(write(tmp_path, {**BELOW, "templates/x/package.json": NODE["package.json"], "a/b/c/package.json": NODE["package.json"]}))
    model = _looked_at(core)
    assert build_system(core) == "node"
    assert [target.name for target in model.targets] == ["api: test", "api: start", "web: build", "web: hello", "web: test"]
    assert core.commands.run("run.target", target="web: hello") == "exited with code 0"
    built = core.commands.run("node.build")
    assert (built.command, built.errors) == ("cd web && npm run build", 1) and facts(core, "diagnostic")[0]["path"] == "web/src/a.ts"

    adds, fails = (f"web/{T}{name}" for name in ("sum::adds", "sum::fails (often)"))
    tested = core.commands.run("node.test")
    assert tested.failed_tests == (fails,) and tested.command.startswith("(cd api && npm run test")
    assert {name: result.result for name, result in results(core, "node").items()}.items() >= {"api/one.test.mjs::one": "OK", adds: "OK", fails: "FAIL"}.items()
    assert core.commands.run("node.test", names=["web"]).failed_tests == (fails,)
    assert core.commands.run("node.test_one", name=adds).exit_code == 0 and list(results(core, "node")) == [adds]
    assert next(test.typed for test in core.commands.run("node.model").tests if test.name == adds) == "cd web && npm test -- test/sum.test.mjs"
    asked = core.commands.run("node.test_command", name=adds)
    assert asked.folder == str(tmp_path / "web") and asked.command[-1] == "test/sum.test.mjs"


def test_the_lines_of_several_packages(opened, tmp_path):
    files = {f"{name}/{file}": text for name in ("one", "two") for file, text in {
        "package.json": NODE["package.json"], "a.mjs": "export const a = 1;\n", "a.test.mjs": "import { test } from 'node:test';\nimport './a.mjs';\ntest('a', () => {});\n",
    }.items()}
    core = opened(write(tmp_path, files))
    _looked_at(core)
    assert core.commands.run("node.test", coverage=True).coverage.endswith("% of the lines run")
    assert {name: of for name, of in _lines(core).items() if name.endswith("a.mjs")} == {"one/a.mjs": ([0], []), "two/a.mjs": ([0], [])}


def test_a_workspace_whose_tests_are_its_packages(opened, tmp_path):
    root = {"workspaces": ["far/down/below/*"], "scripts": {"test": "npm test --workspaces", "lint": "x"}}
    core = opened(write(tmp_path, {"package.json": json.dumps(root), "far/down/below/web/package.json": NODE["package.json"], f"far/down/below/web/{T[:-2]}": NODE[T[:-2]]}))
    model = _looked_at(core)
    assert [target.name for target in model.targets][:3] == ["test", "lint", "far/down/below/web: build"]
    assert all(test.name.startswith("far/down/below/web/test/") for test in model.tests)


@pytest.mark.parametrize("other", ["meson.build", "go.mod", "Cargo.toml", "api/go.mod"])
def test_a_package_below_beside_another_build_system(opened, tmp_path, other):
    assert build_system(opened(write(tmp_path, {**BELOW, other: ""}, trusted=False))) != "node"


def test_a_package_below_without_scripts_is_no_project(opened, tmp_path):
    assert build_system(opened(write(tmp_path, {"web/package.json": '{"type": "module"}', "docs/package.json": "nonsense"}, trusted=False))) is None


@posix
def test_the_packages_of_a_folder_below_are_installed_there(opened, tmp_path):
    needs = {"scripts": {"a": "b"}, "dependencies": {"near": "file:../near"}}
    core = opened(write(tmp_path, {"web/package.json": json.dumps(needs), "near/package.json": '{"name": "near", "version": "1.0.0"}'}))
    until(lambda: core.commands.run("node.lacks") == "cd web && npm install")
    assert core.commands.run("node.install").exit_code == 0 and core.commands.run("node.lacks") == ""
    assert (tmp_path / "web/node_modules/near").exists() and not (tmp_path / "node_modules").exists()


@posix
@pytest.mark.parametrize("name", ["vitest", "jest"])
def test_a_package_below_uses_what_its_workspace_installed(opened, tmp_path, name):
    files = {
        "package.json": json.dumps({"workspaces": ["web"], "devDependencies": {name: "1"}}), "web/package.json": json.dumps({"scripts": {"test": name}, "dependencies": {"x": "1"}}),
        "web/a.test.ts": "it('one', () => {});\n", "web/a.ts": "one();\ntwo();\n",
    }
    fake_framework(write(tmp_path, files), name, COUNTS)
    (tmp_path / "node_modules/@vitest/coverage-v8").mkdir(parents=True)
    core = opened(tmp_path)
    _looked_at(core)
    assert core.commands.run("node.lacks") == "" and core.commands.run("node.test", coverage=True).coverage == "50 % of the lines run"
    assert _lines(core) == {"web/a.ts": ([0], [1])} and list(results(core, "node")) == ["web/a.test.ts::one"]
    core.commands.run("node.test_one", name="web/a.test.ts::one")
    assert "a.test.ts" in json.loads((tmp_path / "web/args.json").read_text())


def test_beside_another_build_the_scripts_are_what_run_target_runs(opened, tmp_path):
    root = write(tmp_path, {"CMakeLists.txt": "project(a)\n", "package.json": SCRIPTS_BESIDE, "web/package.json": SCRIPTS_BESIDE})
    core = opened(root)
    assert build_system(core) == "cmake"
    assert core.commands.run("node.scripts") == ["package.json: where", "web: where"]
    for name, folder in {"package.json: where": root, "web: where": root / "web"}.items():
        assert core.commands.run("run.target", target=name) == "exited with code 0"
        assert f"in {folder.resolve()}" in "\n".join(core.output.last("run")[1])
    (root / "package.json").write_text("{")  # it is being written
    assert core.commands.run("node.scripts") == []


def test_beside_another_build_a_script_needs_a_trusted_folder(opened, tmp_path):
    core = opened(write(tmp_path, {"CMakeLists.txt": "project(a)\n", "web/package.json": SCRIPTS_BESIDE}, trusted=False))
    assert core.commands.run("node.scripts") == ["web: where"]
    assert "trust this folder first" in core.commands.run("run.target", target="web: where")
