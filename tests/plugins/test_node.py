"""Node projects, with the real node and npm: Candide brings both. vitest and jest are played by a few lines."""

import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

import pytest
from conftest import write_program
from tests_helpers_toolchain import NODE, facts, fake_framework, results, until, write

from candide.core import npm
from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.plugins import node as node_plugin
from candide.plugins.node import is_node_project
from candide.plugins.node_tests import of_report
from candide.plugins.toolchain import ToolError

T = "test/sum.test.mjs::"
posix = pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
REPORTER = pathlib.Path(node_plugin.__file__).with_name("mocha_reporter.cjs")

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
    assert asks == {"build", "build_target", "test", "test_one", "install", "install_manager", "allow_scripts"}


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


MOCHA_FAKE = """
import fs from 'node:fs';
const args = process.argv.slice(2);
fs.writeFileSync('args.json', JSON.stringify(args));
const out = args.find((each) => each.startsWith('output=')).slice('output='.length);
const grep = args.includes('-g') ? args[args.indexOf('-g') + 1] : '';
const one = (title, status) => ({ ancestorTitles: ['sum'], title, status, duration: 5, failureMessages: status === 'failed' ? ['Error: no\\n    at ' + process.cwd() + '/a.test.ts:3:1'] : [] });
const results = [one('adds', 'failed'), one('waits', 'passed')].filter((each) => new RegExp(grep).test('sum ' + each.title));
fs.writeFileSync(out, JSON.stringify({ testResults: [{ name: process.cwd() + '/a.test.ts', status: 'failed', assertionResults: results }] }));
process.exit(1);
"""


@posix
def test_mocha(opened, tmp_path):
    files = {
        "package.json": json.dumps({"scripts": {"test": "mocha --require test/support/env"}, "devDependencies": {"mocha": "1"}}),
        "test/support/env.js": "", "a.test.ts": "describe('sum', () => {\n  it('adds', () => {});\n  it('waits', () => {});\n});\n",
    }
    fake_framework(write(tmp_path, files), "mocha", MOCHA_FAKE)
    core = opened(tmp_path)
    _looked_at(core)
    asked = lambda: json.loads((tmp_path / "args.json").read_text())

    assert core.commands.run("node.test").failed_tests == ("a.test.ts::sum::adds",)
    assert asked()[:5] == ["--require", "test/support/env", "--reporter", str(REPORTER), "--reporter-option"]
    assert {name: result.result for name, result in results(core, "node").items()} == {"a.test.ts::sum::adds": "FAIL", "a.test.ts::sum::waits": "OK"}
    failed = next(fact for fact in facts(core, "test") if fact["message"] == "FAIL")
    assert (failed["path"], failed["start_line"]) == ("a.test.ts", 2)  # where the stack of the report says

    assert core.commands.run("node.test_one", name="a.test.ts::sum::adds").exit_code == 1
    said = asked()
    assert said == ["a.test.ts", "--require", "test/support/env", "-g", "^(?:sum(?: >)? adds)$", "--reporter", str(REPORTER), "--reporter-option", said[8]]
    assert said[8].startswith("output=") and list(results(core, "node")) == ["a.test.ts::sum::adds"]

    core.commands.run("node.test", names=["a.test.ts"])
    assert asked()[:5] == ["a.test.ts", "--require", "test/support/env", "-g", "^(?:sum(?: >)? adds|sum(?: >)? waits)$"]
    assert set(results(core, "node")) == {"a.test.ts::sum::adds", "a.test.ts::sum::waits"}

    debug = core.commands.run("node.test_command", name="a.test.ts::sum::adds")
    assert list(debug.command[-5:]) == ["-g", "^(?:sum(?: >)? adds)$", "--timeout", "0", "--no-parallel"] and debug.folder == str(tmp_path)

    assert "no coverage: mocha does not tell which lines ran" in core.commands.run("node.test", coverage=True).coverage


STAND_IN_SPEC = """
exports.reporters = {
  Spec: class Spec {
    constructor(runner, options) {
      this.runner = runner;
      this.options = options;
    }
  },
};
"""

STAND_IN_PROGRAM = """
const fs = require('node:fs');
const path = require('node:path');
const { EventEmitter } = require('node:events');

const args = process.argv.slice(2);
const after = (name) => args[args.indexOf(name) + 1];
const older = args.includes('--reporter-options');
const output = after(older ? '--reporter-options' : '--reporter-option').slice('output='.length);
const options = older ? { reporterOption: { output } } : { reporterOptions: { output } };
const Reporter = require(path.resolve(after('--reporter')));
const file = path.resolve(args[0]);
const test = (names, duration) => ({ type: 'test', file, titlePath: () => names, duration });
const error = new Error('expected 2 to be 3');
error.stack = `Error: expected 2 to be 3
    at Context.<anonymous> (${file}:2:9)`;

const runner = new EventEmitter();
new Reporter(runner, options);
const before = { type: 'hook', ctx: {}, parent: { eachTest: (one) => [test(['before', 'one']), test(['before', 'two'])].forEach(one) } };
const each = { type: 'hook', ctx: { currentTest: test(['beforeEach', 'three']) }, parent: {} };
runner.emit('pass', test(['sum', 'deep', 'adds'], 12));
runner.emit('fail', test(['sum', 'waits'], 3), error);
runner.emit('pending', test(['sum', 'later']));
runner.emit('fail', before, new Error('the before hook stopped'));
runner.emit('fail', each, new Error('the beforeEach hook stopped'));
const late = test(['after', 'four'], 1);
runner.emit('pass', late);
runner.emit('fail', { type: 'hook', ctx: { currentTest: late } }, { message: 'the afterEach hook stopped' });
runner.emit('fail', { type: 'hook', title: '"after each" hook', file, ctx: { currentTest: { title: 'of a worker' } } }, new Error('no names'));
runner.emit('end');
"""


def _stand_in_mocha(root):
    """A `mocha` package in a few lines: its program makes the reporter it is given and emits what a run of tests emits."""
    write(root, {
        "node_modules/mocha/package.json": '{"name": "mocha", "version": "1", "main": "index.js"}',
        "node_modules/mocha/index.js": STAND_IN_SPEC,
        "node_modules/mocha/bin/mocha.js": STAND_IN_PROGRAM,
    })


@pytest.mark.parametrize("option", ["--reporter-option", "--reporter-options"])
def test_the_reporter_of_mocha_leaves_what_jest_leaves(tmp_path, option):
    _stand_in_mocha(tmp_path)
    (tmp_path / "test").mkdir()
    (tmp_path / "test/a.test.js").write_text("describe('sum', () => {\n  it('adds', () => {});\n});\n", encoding="utf-8")
    report = tmp_path / "report.json"
    argv = [npm.node(), str(tmp_path / "node_modules/mocha/bin/mocha.js"), "test/a.test.js", "--reporter", str(REPORTER), option, f"output={report}"]
    run = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True)

    assert run.returncode == 0, run.stderr
    found = of_report(report.read_text(encoding="utf-8"), tmp_path)
    assert [(each.names, each.result) for each in found] == [
        (("sum", "deep", "adds"), "OK"), (("sum", "waits"), "FAIL"), (("sum", "later"), "SKIP"),
        (("before", "one"), "FAIL"), (("before", "two"), "FAIL"), (("beforeEach", "three"), "FAIL"), (("after", "four"), "FAIL"), (('"after each" hook',), "FAIL"),
    ]
    assert found[0].seconds == 0.012 and found[2].seconds == 0 and found[1].path == "test/a.test.js"
    assert found[1].said == "Error: expected 2 to be 3\n    at Context.<anonymous> (" + str(tmp_path / "test/a.test.js") + ":2:9)"
    assert found[6].said == "the afterEach hook stopped"
    assert [found[at].said.splitlines()[0] for at in (3, 5)] == ["Error: the before hook stopped", "Error: the beforeEach hook stopped"]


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


def test_a_package_manager_that_candide_does_not_know_is_only_named(opened, tmp_path):
    """Zod's: the package of that name on npm is another program."""
    said = json.dumps({**json.loads(NODE["package.json"]), "packageManager": "nubby@0.11.6", "dependencies": {"a": "1"}})
    core = opened(write(tmp_path, {**NODE, "package.json": said, "pnpm-lock.yaml": ""}))
    _looked_at(core)
    assert core.commands.run("node.lacks") == ""
    assert next(each for looks in core.tool_checks for each in looks() if each.title == "nubby").fix is None
    with pytest.raises(ToolError, match="for nubby, which is not installed$"):
        core.commands.run("node.install")


@posix
def test_a_yarn_from_2_up_that_is_not_installed_yet_never_runs_the_users_yarn_1(opened, tmp_path, monkeypatch):
    """The script waits for its own yarn: it fails as not found until Set Up Tools installs it, and then it runs."""
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    write(tmp_path, {"bin/yarn": '#!/bin/sh\necho "yarn 1 got $@"\n'}, trusted=False)
    (tmp_path / "bin/yarn").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    package = json.dumps({**json.loads(NODE["package.json"]), "packageManager": "yarn@4.6.0"})
    core = opened(write(tmp_path / "p", {**NODE, "package.json": package}))
    model = _looked_at(core)
    place = tmp_path / "tools" / "node-managers" / "yarn-4.6.0"
    entry = place / "node_modules" / ".bin" / "yarn"
    assert list(next(each for each in model.targets if each.name == "hello").command)[0] == str(entry)
    core.commands.run("run.target", target="hello")
    said = "\n".join(core.output.last("run")[1])
    assert "yarn is not installed" in said and "yarn 1 got" not in said

    write(place, {"node_modules/.bin/yarn": '#!/bin/sh\necho "yarn 4 got $@"\n'}, trusted=False)
    entry.chmod(0o755)
    core.commands.run("run.target", target="hello")
    assert "yarn 4 got run hello" in "\n".join(core.output.last("run")[1])


def test_a_missing_package_manager_is_installed_with_the_packages(opened, tmp_path, monkeypatch):
    """For Candide alone; a script that calls it by its name finds it too."""
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None)
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    asked = []

    def install(packages, _run=None, *, scripts=False, place=None):
        asked.append((packages, scripts))
        finds = "import shutil, sys; print('pnpm got ' + ' '.join(sys.argv[1:]) + ', node: ' + str(shutil.which('node')) + ', ' + str(shutil.which('pnpm')))"
        entry = place / "node_modules" / ".bin" / ("pnpm.cmd" if os.name == "nt" else "pnpm")
        entry.parent.mkdir(parents=True, exist_ok=True)
        # npm writes a batch file for a program on Windows, a script elsewhere
        entry.write_text(f'@echo off\n"{sys.executable}" -c "{finds}" %*\n' if os.name == "nt" else f"#!{sys.executable}\n{finds}\n")
        entry.chmod(0o755)

    monkeypatch.setattr("candide.core.npm.install", install)
    core = opened(write(tmp_path / "p", {**NODE, "pnpm-lock.yaml": ""}))
    _looked_at(core)
    check = next(each for looks in core.tool_checks for each in looks() if each.title == "pnpm")
    assert check.missing and check.needed and check.fix.name == "node.install_manager"
    done = core.commands.run("node.install")
    assert done.exit_code == 0 and done.command == "pnpm install" and asked == [(["pnpm"], True)]
    entry = tmp_path / "tools" / "node-managers" / "node_modules" / ".bin" / ("pnpm.cmd" if os.name == "nt" else "pnpm")
    said = "\n".join(core.output.last("build")[1])
    node = re.search(r"pnpm got install, node: (.*?), ", said)[1]
    assert pathlib.Path(node).is_absolute() and str(entry).lower() in said.lower()
    assert core.commands.run("node.build").command == "pnpm run build" and len(asked) == 1


def test_one_check_and_one_install_when_the_version_of_a_manager_names_nothing(opened, tmp_path, monkeypatch):
    """pnpm 9.1.0 is pnpm, which Candide installs whole: one row in Set Up Tools, and one install."""
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None)
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    asked = []

    def install(packages, _run=None, *, scripts=False, place=None):
        asked.append(packages)
        write(place, {"node_modules/.bin/pnpm": '#!/bin/sh\necho "pnpm got $@"\n'}, trusted=False)
        (place / "node_modules/.bin/pnpm").chmod(0o755)

    monkeypatch.setattr("candide.core.npm.install", install)
    files = {"package.json": json.dumps({**json.loads(NODE["package.json"]), "workspaces": ["a"]}), "pnpm-lock.yaml": ""}
    files |= {f"a/{name}": text for name, text in NODE.items()}
    files["a/package.json"] = json.dumps({**json.loads(NODE["package.json"]), "packageManager": "pnpm@9.1.0"})
    core = opened(write(tmp_path / "p", files))
    _looked_at(core)
    assert [(each.title, each.missing) for looks in core.tool_checks for each in looks() if each.title.startswith("pnpm")] == [("pnpm", True)]
    assert core.commands.run("node.install_manager") == "installed pnpm"
    assert asked == [["pnpm"]]


@posix
def test_a_yarn_from_2_up_is_installed_for_candide_and_runs_the_scripts(opened, tmp_path, monkeypatch):
    """The version the project asks for, from the package npm carries it in: that one runs the scripts, so a script that calls yarn finds it too."""
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None)
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    asked = []

    def install(packages, _run=None, *, scripts=False, place=None):
        asked.append((packages, scripts))
        says = 'case $1 in install) mkdir -p node_modules;; esac\necho "yarn $(command -v yarn) got $@"\n'
        write(place, {"node_modules/.bin/yarn": f"#!/bin/sh\n{says}"}, trusted=False)
        (place / "node_modules/.bin/yarn").chmod(0o755)

    monkeypatch.setattr("candide.core.npm.install", install)
    package = json.dumps({**json.loads(NODE["package.json"]), "packageManager": "yarn@4.6.0", "dependencies": {"a": "1"}})
    core = opened(write(tmp_path / "p", {**NODE, "package.json": package}))
    _looked_at(core)
    check = next(each for looks in core.tool_checks for each in looks() if each.title == "yarn 4.6.0")
    assert check.missing and check.needed and check.fix.name == "node.install_manager"
    done = core.commands.run("node.install")
    assert done.exit_code == 0 and done.command == "yarn install" and asked == [(["@yarnpkg/cli-dist@4.6.0"], False)]
    assert core.commands.run("node.lacks") == ""
    entry = tmp_path / "tools" / "node-managers" / "yarn-4.6.0" / "node_modules" / ".bin" / "yarn"
    assert f"yarn {entry} got install" in "\n".join(core.output.last("build")[1])  # what a script calls yarn finds that one
    assert core.commands.run("node.build").command == "yarn run build"
    assert f"yarn {entry} got run build" in "\n".join(core.output.last("build")[1])


@posix
def test_two_packages_that_ask_for_two_yarns(opened, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None)
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    asked = []

    def install(packages, _run=None, *, scripts=False, place=None):
        asked.append((packages, place.name))
        write(place, {"node_modules/.bin/yarn": '#!/bin/sh\necho "yarn $(dirname $0) got $@"\n'}, trusted=False)
        (place / "node_modules/.bin/yarn").chmod(0o755)

    monkeypatch.setattr("candide.core.npm.install", install)
    files = {"package.json": json.dumps({"workspaces": ["a", "b"]})}
    for folder, version in (("a", "2.4.3"), ("b", "4.6.0")):
        files |= {f"{folder}/{name}": text for name, text in NODE.items()}
        files[f"{folder}/package.json"] = json.dumps({**json.loads(NODE["package.json"]), "packageManager": f"yarn@{version}"})
    core = opened(write(tmp_path / "p", files))
    _looked_at(core)
    asked_for = [(each.title, each.missing, each.fix.name) for looks in core.tool_checks for each in looks() if each.title.startswith("yarn")]
    assert asked_for == [("yarn 2.4.3", True, "node.install_manager"), ("yarn 4.6.0", True, "node.install_manager")]
    assert core.commands.run("node.install_manager") == "installed yarn 2.4.3 and yarn 4.6.0"
    assert asked == [(["@yarnpkg/cli-dist@2.4.3"], "yarn-2.4.3"), (["@yarnpkg/cli-dist@4.6.0"], "yarn-4.6.0")]
    core.commands.run("node.build_target", target="a: build")
    assert "yarn-2.4.3/node_modules/.bin got run build" in "\n".join(core.output.last("build")[1])


@posix
def test_a_yarn_path_is_left_to_yarn_1_that_hands_over(opened, tmp_path, monkeypatch):
    shown = tmp_path / "bin/yarn"
    write(tmp_path, {"bin/yarn": '#!/bin/sh\necho "yarn 1 got $@"\n'}, trusted=False)
    shown.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shown.parent}{os.pathsep}{os.environ['PATH']}")
    package = json.dumps({**json.loads(NODE["package.json"]), "packageManager": "yarn@4.6.0"})
    core = opened(write(tmp_path / "p", {**NODE, "package.json": package, ".yarnrc.yml": "yarnPath: .yarn/releases/yarn-4.6.0.cjs\n"}))
    _looked_at(core)
    assert not next(each for looks in core.tool_checks for each in looks() if each.title == "yarn 4.6.0").missing
    assert core.commands.run("node.build").command == "yarn run build"
    assert "yarn 1 got run build" in "\n".join(core.output.last("build")[1])


@posix
def test_a_yarn_path_is_read_in_the_folder_the_packages_are_installed_from(opened, tmp_path, monkeypatch):
    """One home names a `yarnPath` and keeps yarn 1; the other names none and gets the yarn of the version it asks for."""
    shown = tmp_path / "bin/yarn"
    write(tmp_path, {"bin/yarn": '#!/bin/sh\necho "yarn 1 got $@"\n'}, trusted=False)
    shown.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shown.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    package = json.dumps({**json.loads(NODE["package.json"]), "packageManager": "yarn@4.6.0"})
    files = {"package.json": json.dumps({"workspaces": ["a", "b"]}), ".yarnrc.yml": "yarnPath: .yarn/releases/yarn-4.6.0.cjs\n", "a/yarn.lock": ""}
    files |= {f"a/{name}": text for name, text in NODE.items()}
    files |= {f"b/{name}": text for name, text in NODE.items() if name != "package.json"}
    files["a/package.json"] = files["b/package.json"] = package
    core = opened(write(tmp_path / "p", files))
    model = _looked_at(core)
    assert [(each.title, each.missing) for looks in core.tool_checks for each in looks() if each.title == "yarn 4.6.0"] == [("yarn 4.6.0", True), ("yarn 4.6.0", False)]
    commands = {target.name: list(target.command) for target in model.targets}
    entry = tmp_path / "tools" / "node-managers" / "yarn-4.6.0" / "node_modules" / ".bin" / "yarn"
    assert commands["a: hello"][0] == str(entry) and commands["b: hello"][0] == str(shown)


def test_the_install_scripts_that_pnpm_holds_back_are_run_once_allowed(opened, tmp_path, monkeypatch):
    core = opened(write(tmp_path / "p", {**NODE, "package.json": json.dumps({**json.loads(NODE["package.json"]), "dependencies": {"sharp": "1"}}), "pnpm-lock.yaml": ""}))
    says = (
        "import os, sys\n"
        "if sys.argv[1:2] == ['install']:\n"
        "    os.makedirs('node_modules', exist_ok=True)\n"
        "    print('Error: ERR_PNPM_IGNORED_BUILDS')\n"
        "    print()\n"
        "    print('  Ignored build scripts: sharp@1.0.0, @a/b@2')\n"
        "    sys.exit(1)\n"
        "print('pnpm got ' + ' '.join(sys.argv[1:]))\n"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_program(bin_dir, "pnpm", says)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    _looked_at(core)
    assert core.commands.run("node.held_back") == []
    assert next(info for info in core.commands.list() if info.name == "node.allow_scripts").always_asks is True  # even an agent that asks for nothing else
    done = core.commands.run("node.install")
    assert done.exit_code == 0 and "the install scripts of sharp, @a/b did not run" in str(done)
    assert core.commands.run("node.held_back") == ["sharp", "@a/b"]
    for names, said in (([], "No package is named"), (["sharp", "!esbuild"], "No install script of !esbuild waits")):
        with pytest.raises(ToolError, match=said):
            core.commands.run("node.allow_scripts", packages=names)
    assert core.commands.run("node.allow_scripts", packages=["sharp"]).exit_code == 0
    assert "pnpm got approve-builds sharp" in core.output.last("build")[1] and core.commands.run("node.held_back") == ["@a/b"]


def test_the_scripts_are_run_by_the_manager_of_the_lock_file(opened, tmp_path, monkeypatch):
    core = opened(write(tmp_path / "p", {**NODE, "pnpm-lock.yaml": ""}))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_program(bin_dir, "pnpm", "import sys\nprint('pnpm got ' + ' '.join(sys.argv[1:]))\n")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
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


@posix
def test_a_package_without_a_build_script_is_built_by_the_one_that_compiles(opened, tmp_path):
    """As the extensions of Visual Studio Code."""
    core = opened(write(tmp_path, {"package.json": '{"scripts": {"compile": "echo made it", "test": "node --test"}}'}))
    assert core.commands.run("node.build").exit_code == 0
    assert "made it" in core.output.last("build")[1]


def test_beside_another_build_a_script_needs_a_trusted_folder(opened, tmp_path):
    core = opened(write(tmp_path, {"CMakeLists.txt": "project(a)\n", "web/package.json": SCRIPTS_BESIDE}, trusted=False))
    assert core.commands.run("node.scripts") == ["web: where"]
    assert "trust this folder first" in core.commands.run("run.target", target="web: where")


@pytest.mark.parametrize(("file", "said"), [("CMakeLists.txt", "cmake_minimum_required(VERSION 3.20)\nproject(a C)\n"), ("meson.build", "project('a', 'c')\n")])
def test_a_project_built_by_another_has_no_build_folder_of_node(tmp_path, opened, file, said):
    core = opened(write(tmp_path, {f"app/{file}": said, "app/package.json": '{"scripts": {"test": "node --test"}}', "app/a.test.js": ""}, trusted=True))
    core.wait_until_posted()
    assert "node.model" in {command.name for command in core.commands.list()}
    assert core.workspace.active_build is None


@pytest.mark.parametrize(("scripts", "is_one"), [({"prettier": "prettier ."}, False), ({}, False), ({"test": "karma"}, False), ({"build": "vite build"}, True)])
def test_a_python_project_with_a_formatter_of_node_is_not_one_of_node(tmp_path, scripts, is_one):
    """As datasette and Sphinx."""
    write(tmp_path, {"package.json": json.dumps({"scripts": scripts}), "pyproject.toml": "[project]\nname = 'p'\n"})
    assert is_node_project(tmp_path) == is_one
    (tmp_path / "pyproject.toml").unlink()
    assert is_node_project(tmp_path)


def test_what_a_bundler_says_goes_to_the_problems(opened, tmp_path):
    says = "console.log('ERROR in ./src/a.js 2:4-9'); console.log(\"Module not found: Error: Can't resolve 'x' in '/a/src'\"); process.exit(1)"
    package = json.dumps({"name": "app", "scripts": {"build": "node say.cjs"}})
    core = opened(write(tmp_path, {"package.json": package, "say.cjs": says, "src/a.js": "1;\n2;\n"}))
    until(lambda: core.commands.run("node.model").targets)
    assert core.commands.run("node.build").errors == 1
    [problem] = facts(core, "diagnostic")
    assert (problem["path"], problem["start_line"], problem["message"]) == ("src/a.js", 1, "Can't resolve 'x'")


def test_packages_that_could_not_be_installed_are_still_lacking(opened, tmp_path, monkeypatch):
    core = opened(write(tmp_path, {"package.json": json.dumps({"name": "app", "dependencies": {"left": "file:./gone"}, "scripts": {"build": "left"}})}))
    until(lambda: core.commands.run("node.lacks"))
    (tmp_path / "node_modules").mkdir()  # as yarn leaves a half of them
    monkeypatch.setattr(npm, "of_project", lambda _root: ([npm.node(), "-e", "process.exit(1)"], {}))
    assert core.commands.run("node.install").exit_code == 1
    assert core.commands.run("node.lacks") == "npm install"
    monkeypatch.setattr(npm, "of_project", lambda _root: ([npm.node(), "-e", "process.exit(0)"], {}))
    assert core.commands.run("node.install").exit_code == 0
    assert core.commands.run("node.lacks") == ""


@posix
def test_a_script_that_sets_the_options_of_node_itself(opened, tmp_path):
    files = {
        "package.json": json.dumps({"name": "a", "scripts": {"test": "echo first && NODE_OPTIONS='--import=./on.mjs' node --test 'test/*.mjs'"}}),
        "on.mjs": "globalThis.on = 1;\n",
        "test/a.mjs": "import test from 'node:test';\nimport assert from 'node:assert';\ntest('is on', () => assert.equal(on, 1));\ntest('is off', () => assert.equal(on, 2));\n",
    }
    core = opened(write(tmp_path, files))
    _looked_at(core)
    ran = core.commands.run("node.test")
    assert ran.failed_tests == ("test/a.mjs::is off",) and ran.passed_tests == 1
    assert "first" in core.output.last("build")[1]


@posix
def test_the_package_that_failed_is_not_hidden_by_the_next_one(opened, tmp_path):
    def package(name, code):
        return json.dumps({"name": name, "scripts": {"test": f"node -e 'console.log(1);process.exit({code})'"}})

    core = opened(write(tmp_path, {"package.json": json.dumps({"workspaces": ["a", "b"]}), "a/package.json": package("a", 1), "b/package.json": package("b", 0)}))
    _looked_at(core)
    core.commands.run("node.test")
    assert core.output.failed("build") and "a" in core.output.shown("build")[0].title


def test_folders_installed_apart_with_the_same_manager_show_it_once(opened, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None)
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    files = {f"{folder}/{name}": text for folder in ("a", "b") for name, text in {**NODE, "pnpm-lock.yaml": ""}.items()}
    core = opened(write(tmp_path / "p", files))
    _looked_at(core)
    assert [each.title for looks in core.tool_checks for each in looks() if each.title.startswith("pnpm")] == ["pnpm"]
