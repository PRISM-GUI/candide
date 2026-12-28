"""Reading a package.json, the tests of its sources and what vitest, jest, mocha and node say of them."""

import json

import pytest

from candide.plugins.failing_place import failing_place
from candide.plugins.node_project import lacks_packages, packages_in, project_of, runs_the_tests_of_others, variables_of, words_run
from candide.plugins.node_tests import (
    JEST, MOCHA, NODE, REACT, VITEST, as_node, command_of, framework_of, known_to_vitest, of_events, of_report, pattern_of, results_of, tests_of as read_tests,
)

FLAGS = ["--includeTaskLocation", "--no-file-parallelism", "--testTimeout=0", "--hookTimeout=0"]
SOURCE = r'''
import { describe, it, test, expect } from 'vitest';
// it('is not one', () => {})
const s = "it('nor this', () => {})", r = /it\('or this'/, t = `test('nor that', x)`;
describe('sum', () => {
  it('adds', () => { expect(sum(1, (2))).toBe(3); });
  describe("deep", function () { test.only("it's :: here", () => {}); });
  it.each([[1, 1], [2, 2]])('adds %i to (%i)', (a, b) => {});
});
test.each`a | b
  ${1} | ${2}`('table $a', () => {});
test.skipIf(process.platform === 'win32')(`plain`, () => {});
for (const name of ['x', 'y']) it(`made ${name}`, () => {});
other.test('no', () => {});
it(title, () => {});
'''


def test_the_tests_are_read_from_the_sources():
    found = {test.id: (test.line, test.several) for test in read_tests("a.test.ts", SOURCE)}
    assert found == {
        "a.test.ts::sum::adds": (5, False), "a.test.ts::sum::deep::it's : here": (6, False), "a.test.ts::sum::adds %i to (%i)": (7, True),
        "a.test.ts::table $a": (9, True), "a.test.ts::plain": (11, False), "a.test.ts::made ${name}": (12, True),
    }


def test_a_choice_of_tests():
    tests = {test.id.rpartition("::")[2]: test for test in read_tests("a.test.ts", SOURCE)}
    assert pattern_of([tests["adds"]]) == "^(?:sum(?: >)? adds)$" and pattern_of([tests["adds"]], own_names=True) == "^(?:adds)$"
    assert pattern_of([tests["adds %i to (%i)"], tests["table $a"]]) == r"^(?:sum(?: >)? adds .* to \(.*\)|table .*)$"
    assert command_of("a b.test.ts::sum") == "npm test -- 'a b.test.ts'" and command_of("package.json::test") == "npm test"


MOCHA_SOURCE = """
const { describe, it, context, specify, suite, test } = require('mocha');
describe('sum', () => {
  context('deep', () => {
    specify('adds', () => {});
    it.skip('later', () => {});
  });
  it.only('runs alone', () => {});
});
suite('tdd', () => {
  test('one', () => {});
  describe.skip('none', () => { it('two', () => {}); });
});
"""


def test_the_tests_of_a_mocha_file_are_read():
    found = {test.id: test.line for test in read_tests("a.mocha.js", MOCHA_SOURCE)}
    assert found == {
        "a.mocha.js::sum::deep::adds": 4, "a.mocha.js::sum::deep::later": 5, "a.mocha.js::sum::runs alone": 7,
        "a.mocha.js::tdd::one": 10, "a.mocha.js::tdd::none::two": 11,
    }


def test_the_pattern_of_a_mocha_test():
    tests = {test.names[-1]: test for test in read_tests("a.mocha.js", MOCHA_SOURCE)}
    assert pattern_of([tests["adds"]]) == "^(?:sum(?: >)? deep(?: >)? adds)$"
    assert pattern_of([tests["adds"], tests["one"]]) == "^(?:sum(?: >)? deep(?: >)? adds|tdd(?: >)? one)$"


def test_the_files_of_mochas_tests():
    words = words_run(_project("mocha --require test/support/env --check-leaks test/ test/acceptance/"), "test")
    assert MOCHA.options_in(words) == ["--require", "test/support/env", "--check-leaks"]
    assert MOCHA.files_in(words) == ["test/", "test/acceptance/"]
    assert [path for path in ("test/a.js", "test/acceptance/b.spec.js", "src/c.test.js", "tests/d.js") if MOCHA.is_test_file(path, words)] == [
        "test/a.js", "test/acceptance/b.spec.js"]
    glob = words_run(_project("mocha 'test/**/*.spec.js'"), "test")
    assert MOCHA.files_in(glob) == ["test/**/*.spec.js"] and MOCHA.is_test_file("test/deep/a.spec.js", glob) and not MOCHA.is_test_file("test/deep/a.js", glob)
    folder = words_run(_project("mocha ./test"), "test")
    assert MOCHA.files_in(folder) == ["test"] and MOCHA.is_test_file("test/a.js", folder)
    choice = words_run(_project("mocha 'test/**/*.{js,ts}' checks/all"), "test")
    assert [path for path in ("test/a.js", "test/deep/a.ts", "test/a.mjs", "checks/all.js", "checks/one.js") if MOCHA.is_test_file(path, choice)] == [
        "test/a.js", "test/deep/a.ts", "checks/all.js"]


def test_the_files_of_mochas_tests_when_its_script_names_none():
    assert [path for path in ("test/a.js", "src/a.test.js", "src/a.spec.ts", "src/a.ts", "test/helper.mjs") if MOCHA.is_test_file(path, ["mocha"])] == [
        "test/a.js", "src/a.test.js", "src/a.spec.ts", "test/helper.mjs"]


def _project(test, **more):
    return project_of(json.dumps({"scripts": {"test": test, **more}}, indent=2), ())


@pytest.mark.parametrize("script, framework", [
    ("vitest run", VITEST), ("tsc && npx vitest --config x.ts", VITEST), ("NODE_ENV=test jest --ci", JEST), ("cross-env A=1 jest", JEST), ("react-scripts test", REACT), ("react-scripts build", None),
    ("node --import tsx --test", NODE), ("node test.js", None), ("mocha", MOCHA), ("nyc mocha test/", MOCHA), ("c8 mocha --require test/support/env test/", MOCHA),
    ("nyc --reporter=html mocha test/ test/acceptance/", MOCHA), ("cross-env A=1 nyc mocha", MOCHA), ("nyc node check.mjs", None), ("nyc -r lcov mocha", MOCHA), ("npx --yes jest", JEST), ("npx -p mocha mocha", MOCHA),
    ("npm run unit", VITEST), ("npm run nothing", None), ("npm test", None), ("'", None),
])
def test_which_framework_the_script_starts(script, framework):
    assert framework_of(words_run(_project(script, unit="vitest"), "test")) is framework


def test_nodes_tests_through_tsx():
    words = as_node(words_run(_project("npx tsx --test src/*.ts"), "test"))
    assert words == ["node", "--import", "tsx", "--test", "src/*.ts"] and framework_of(words) is NODE
    assert as_node(["tsx", "test/run.ts"]) == ["tsx", "test/run.ts"] and as_node([]) == []


def test_what_the_script_asks_of_it():
    words = words_run(_project("node --import tsx --test --env-file=.env tests/*.ts ./more/a.js"), "test")
    assert NODE.options_in(words) == ["--import", "tsx", "--test", "--env-file=.env"]
    assert [path for path in ("tests/a.ts", "src/b.test.js", "more/a.js") if NODE.is_test_file(path, words)] == ["tests/a.ts", "more/a.js"]
    assert NODE.is_test_file("src/a.test.js", ["node", "--test"]) and NODE.is_test_file("test/helper.js", ["node", "--test"]) and not NODE.is_test_file("src/latest.js", ["node", "--test"])
    assert JEST.is_test_file("__tests__/a.js", ["jest"]) and not VITEST.is_test_file("__tests__/a.js", ["vitest"])


@pytest.mark.parametrize("files, said, manager", [
    (("pnpm-lock.yaml",), {}, "pnpm"), (("yarn.lock",), {}, "yarn"), (("bun.lock",), {}, "bun"), (("package-lock.json",), {"packageManager": "pnpm@9"}, "pnpm"), (("pnpm-lock.yaml",), {"packageManager": "nub@0.11.6"}, "nub"), (("yarn.lock",), {"packageManager": 3}, "yarn"),
    ((), {"packageManager": "pnpm@9.1"}, "pnpm"), ((), {"packageManager": "/bin/sh"}, "npm"), ((), {}, "npm"),
])
def test_which_package_manager_it_is_for(files, said, manager):
    assert project_of(json.dumps(said), files).manager == manager


@pytest.mark.parametrize(("said", "version"), [
    ("yarn@4.6.0", "4.6.0"), ("yarn@1.22.22", "1.22.22"), ("pnpm@9.1.0", "9.1.0"), ("yarn@4.6.0-rc.1", "4.6.0-rc.1"),
    ("yarn@4.6.0+sha224.953c8233f7a92884eee2de69a1b92d1f2ec1655e66d08071ba9a02fa", "4.6.0"),
    ("yarn@4", ""), ("yarn@4.6", ""), ("yarn@4.6.0-", ""), ("yarn@ 4.6.0", ""), ("yarn@4.6.0 ", ""), ("yarn@4.6.0|sh", ""),
    ("yarn@4.6.0; rm -rf /", ""), ("yarn@../../4.6.0", ""), ("yarn@4.6.0\n4.6.0", ""), ("nubby@0.11.6", "0.11.6"), ("3", ""), ("", ""),
])
def test_the_version_a_package_manager_asks_for(said, version):
    assert project_of(json.dumps({"packageManager": said}), ()).manager_version == version


def test_the_manager_named_with_its_version_only_when_yarn_1_cannot():
    def named(said: str) -> str:
        return project_of(json.dumps({"packageManager": said}), ()).manager_named

    assert named("yarn@4.6.0") == "yarn 4.6.0" and named("yarn@1.22.22") == "yarn" and named("pnpm@9.1.0") == "pnpm"


def test_the_scripts_and_their_lines():
    project = project_of('{\n "test": 1,\n "scripts": {\n  "a:b": "x",\n  "test": "y", "odd": 3\n },\n "devDependencies": {"a": "1"}\n}', ())
    assert project.scripts == (("a:b", "x", 3), ("test", "y", 4)) and project.needs_packages
    assert project_of("[]", ()).scripts == () and not project_of('{"dependencies": {}}', ()).needs_packages


def _entry(title, status, *groups, line=None, failures=()):
    return {"ancestorTitles": list(groups), "title": title, "status": status, "duration": 12, "failureMessages": list(failures), "location": line and {"line": line, "column": 3}}


def test_what_vitest_and_jest_leave(tmp_path):
    failure = f"\x1b[31mAssertionError: expected 1 to be 2\x1b[39m\n    at {tmp_path}/node_modules/x.js:1:1\n    at {tmp_path}/a.test.ts:6:9"
    report = {"testResults": [
        {"name": str(tmp_path / "a.test.ts"), "status": "failed", "assertionResults": [
            _entry("adds", "passed", "sum", line=6), _entry("adds 1 to (1)", "failed", "sum", line=8, failures=[failure]), _entry("adds 2 to (2)", "passed", "sum", line=8),
            _entry("plain", "pending"), _entry("made here", "passed", line=99),
        ]},
        {"name": str(tmp_path / "broken.test.ts"), "status": "failed", "message": "Cannot find module 'x'\nmore", "assertionResults": []},
        {"name": str(tmp_path / "before.test.ts"), "status": "failed", "message": "beforeAll failed", "assertionResults": [_entry("left out", "skipped")]},
    ]}
    found = {result.name: result for result, _test in results_of(of_report(json.dumps(report), tmp_path), read_tests("a.test.ts", SOURCE))}
    case = "a.test.ts::sum::adds %i to (%i)::adds 1 to (1)"
    assert {name: result.result for name, result in found.items()} == {
        "a.test.ts::sum::adds": "OK", case: "FAIL", case.replace("1", "2"): "OK", "a.test.ts::plain": "SKIP", "a.test.ts::made here": "OK", "broken.test.ts": "ERROR", "before.test.ts": "ERROR", "before.test.ts::left out": "SKIP",
    }
    assert found[case].message == "AssertionError: expected 1 to be 2" and found[case].duration == 0.012
    assert found["broken.test.ts"].message == "Cannot find module 'x'" and found["a.test.ts::made here"].written_at == ("a.test.ts", 98)


def test_what_mocha_leaves(tmp_path):
    (tmp_path / "a.mocha.js").write_text(MOCHA_SOURCE)
    failure = f"AssertionError: expected 2 to be 3\n    at Context.<anonymous> ({tmp_path}/a.mocha.js:2:9)"
    report = {"testResults": [{"name": str(tmp_path / "a.mocha.js"), "status": "failed", "assertionResults": [
        _entry("adds", "passed", "sum", "deep"), _entry("runs alone", "failed", "sum", failures=[failure]), _entry("later", "pending", "sum", "deep"),
    ]}]}
    found = {result.name: result for result, _test in results_of(of_report(json.dumps(report), tmp_path), read_tests("a.mocha.js", MOCHA_SOURCE))}
    assert {name: result.result for name, result in found.items()} == {
        "a.mocha.js::sum::deep::adds": "OK", "a.mocha.js::sum::runs alone": "FAIL", "a.mocha.js::sum::deep::later": "SKIP"}
    assert found["a.mocha.js::sum::runs alone"].message == "AssertionError: expected 2 to be 3"
    assert found["a.mocha.js::sum::runs alone"].written_at == ("a.mocha.js", 7)  # its line in the source, not the stack's
    assert failing_place(found["a.mocha.js::sum::runs alone"].output, tmp_path, tmp_path) == ("a.mocha.js", 1)
    assert found["a.mocha.js::sum::deep::adds"].duration == 0.012


def _event(name, nesting=0, **more):
    return json.dumps({"name": name, "nesting": nesting, "file": "/p/a.test.mjs", "line": 1, "ok": True, "left_out": False, "group": False, "ms": 1000, "failure": "", "said": "", **more})


def test_what_node_tells(tmp_path):
    lines = [
        _event("one", 2), _event("deep", 1, group=True), _event("two", 1, ok=False, said="Error: no\n  at x", failure="testCodeFailure"), _event("top", group=True, ok=False, failure="subtestsFailed"),
        _event("three", left_out=True), _event("/p/b.mjs", file="/p/b.mjs", ok=False, failure="testCodeFailure", said="SyntaxError"),
    ]
    ran = of_events(lines, type(tmp_path)("/p"), type(tmp_path)("/p"))
    assert [(each.path, each.names, each.result) for each in ran] == [
        ("a.test.mjs", ("top", "deep", "one"), "OK"), ("a.test.mjs", ("top", "two"), "FAIL"), ("a.test.mjs", ("three",), "SKIP"), ("b.mjs", (), "ERROR"),
    ]


def _packages(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return packages_in(root, files, lambda path: path.read_text() if path.is_file() else None)


@pytest.mark.parametrize("files, manager, folders", [
    ({"package.json": '{"workspaces": ["apps/*/*", "!apps/*/old"]}', "yarn.lock": ""}, "yarn", {"apps/x/web": "", "packages/a": "packages/a"}),
    ({"package.json": '{"workspaces": {"packages": ["./apps/**"]}, "packageManager": "pnpm@9"}'}, "pnpm", {"apps/x/web": "", "apps/x/old": "", "packages/a": "packages/a"}),
    ({"package.json": "{}", "pnpm-lock.yaml": "", "pnpm-workspace.yaml": "packages:\n  # all\n  - 'packages/*'\n  - \"apps/x/web\"\ncatalog:\n  - 'apps/**'\n"}, "pnpm", {"apps/x/web": "", "packages/a": ""}),
    ({"apps/x/web/package-lock.json": ""}, "npm", {"packages/a": "packages/a"}),
    ({"package.json": '{"workspaces": ["{apps/x,packages}/{web,a}"]}'}, "npm", {"apps/x/web": "", "packages/a": ""}),
    ({"package.json": '{"workspaces": ["packages/*", "%s"]}' % ("{%s}" % ",".join("ab" * 100) * 9)}, "npm", {"packages/a": ""}),
])
def test_the_packages_a_workspace_names(tmp_path, files, manager, folders):
    below = {f"{folder}/package.json": "{}" for folder in ("apps/x/web", "apps/x/old", "packages/a", "packages/a/node_modules/b", "vendor/c", "examples/d")}
    found = [each for each in _packages(tmp_path, {**files, **below}) if each.folder]
    assert {each.folder: each.home for each in found} == folders
    assert all(each.manager == manager for each in found if not each.home)


def test_a_package_below_that_is_not_to_be_read(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out/package.json").write_text('{"name": "secret"}')
    root = tmp_path / "p"
    (root / "web").mkdir(parents=True)
    (root / "web/package.json").symlink_to(tmp_path / "out/package.json")
    (root / "bad").mkdir()
    (root / "bad/package.json").write_text("{")
    assert packages_in(root, ["web/package.json", "bad/package.json"], lambda path: path.read_text() if path.is_file() else None) == []


def test_where_the_packages_of_one_below_are(tmp_path):
    needs = '{"dependencies": {"x": "1"}}'
    found = {each.folder: each for each in _packages(tmp_path, {"package.json": '{"workspaces": ["a"]}', "a/package.json": needs, "b/package.json": needs})}
    assert lacks_packages(found["a"], tmp_path) and lacks_packages(found["b"], tmp_path)
    (tmp_path / "node_modules").mkdir()
    assert not lacks_packages(found["a"], tmp_path) and lacks_packages(found["b"], tmp_path)


@pytest.mark.parametrize("script, others", [
    ("npm test --workspaces", True), ("npm run test -ws --if-present", True), ("pnpm -r test", True), ("turbo run test", True), ("npx nx run-many -t test", True),
    ("yarn workspaces foreach -A run test", True), ("jest -w 4", False), ("vitest", False), ("node --test", False),
    ("cd client && npm test && cd ../server && npm test && cd ..", True),
])
def test_a_script_that_has_other_packages_run_theirs(script, others):
    assert runs_the_tests_of_others(_project(script)) is others


@pytest.mark.parametrize("script, given", [
    ("NODE_OPTIONS=--experimental-vm-modules jest", {"NODE_OPTIONS": "--experimental-vm-modules"}),
    ("npx cross-env TZ=UTC NODE_ENV=test vitest run", {"TZ": "UTC", "NODE_ENV": "test"}),
    ('NODE_OPTIONS="$NODE_OPTIONS --a ${NOT_THERE}b" jest', {"NODE_OPTIONS": "--mine --a b"}),
    ("tsc && npm run unit", {}),
    ("jest --config=a.js", {}),
])
def test_the_variables_a_script_gives_its_tests(script, given):
    assert variables_of(_project(script, unit="vitest"), "test", {"NODE_OPTIONS": "--mine"}) == given


def test_an_option_of_jest_keeps_its_value():
    words = words_run(_project("jest --testMatch '**/m.test.mjs' --testTimeout 5000 a.test.js"), "test")
    assert JEST.options_in(words) == ["--testMatch", "**/m.test.mjs", "--testTimeout", "5000"] and JEST.files_in(words) == ["a.test.js"]


@pytest.mark.parametrize(("version", "known"), [
    ("0.34.6", ["--testTimeout=0"]), ("1.2.1", ["--no-file-parallelism", "--testTimeout=0"]), ("2.1.9", ["--no-file-parallelism", "--testTimeout=0", "--hookTimeout=0"]),
    ("3.0.0-beta.1", [*FLAGS]), ("", [*FLAGS]), ("13.0.0", [*FLAGS]),
])
def test_an_older_vitest_is_not_given_what_it_does_not_know(version, known):
    assert known_to_vitest(FLAGS, version) == known


@pytest.mark.parametrize(("scripts", "script"), [
    ({"test": "vitest", "test:unit": "vitest --project unit"}, "test"),
    ({"test:unit": "vitest", "test:e2e": "playwright test", "test:unit:watch": "vitest --watch"}, "test:unit"),  # as create-vue makes them
    ({"test": 'pnpm run "/^test:.*/"', "test:types": "tsc", "test:spec": "vitest run", "test:e2e": "vitest e2e"}, "test:spec"),
    ({"test": "pnpm lint && pnpm test-ci", "test-ci": "concurrently a b", "unit": "cross-env A=1 jest"}, "unit"),
    ({"test": "node test/run.js", "test:lint": "eslint ."}, "test"),
    ({"test": 'echo "Error: no test specified" && exit 1', "test:unit": "node --import tsx --test"}, "test:unit"),
    ({"test:lint": "eslint jest.config.js", "jest-ui": "jest"}, ""),
])
def test_the_script_that_runs_the_tests(scripts, script):
    project = project_of(json.dumps({"scripts": scripts}, indent=2), [])
    assert (project.test_script, project.has_tests) == (script, bool(script))
