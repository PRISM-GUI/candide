"""Finding the commit that broke a test of a Node project: the test of each commit, run alone in a copy of the repository whose
`node_modules` are links to the user's, the folders of the project's own packages being those of the copy."""

import json
import os
import pathlib

import pytest

import git_help
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import breaking_commit, breaking_node, node_tests
from tests_helpers_toolchain import fake_framework, until

posix = pytest.mark.skipif(os.name == "nt", reason="a link of node_modules is another file there")

PASSES, FAILS, FAILS_STILL, DOES_NOT_LOAD, NOT_YET, UNRELATED = "passes", "fails", "fails still", "does not load", "not yet", "an unrelated change"
NAME = "test/sum.test.mjs::adds"

_PACKAGE = json.dumps({"name": "demo", "scripts": {"test": "node --test"}}, indent=1)
_TEST = (
    "import { test } from 'node:test';\n"
    "import assert from 'node:assert';\n"
    "import { sum } from '../sum.mjs';\n"
    "\n"
    "test('adds', () => assert.equal(sum(1, 2), 3));\n"
)
_NOT_OURS = "import { test } from 'node:test';\n\ntest('something else', () => {});\n"
_SUM = "export const sum = (a, b) => {\n  return a %s b;\n};\n"


def _files(what: str) -> dict[str, str]:
    """The files of one commit, by what its test says; anything else is a change of no import."""
    return {
        PASSES: {"sum.mjs": _SUM % "+", "test/sum.test.mjs": _TEST},
        FAILS: {"sum.mjs": _SUM % "-", "test/sum.test.mjs": _TEST},
        FAILS_STILL: {"sum.mjs": _SUM % "-", "test/sum.test.mjs": _TEST},
        DOES_NOT_LOAD: {"test/sum.test.mjs": f"{_TEST}\nlet a = ;\n"},
        NOT_YET: {"test/sum.test.mjs": _NOT_OURS},
        UNRELATED: {"notes.txt": what},
    }[what]


def _commit(root: pathlib.Path, files: dict[str, str], message: str) -> None:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git_help.git(root, "add", "-A")
    git_help.git(root, "commit", "--allow-empty", "-m", message)


def _repository(root: pathlib.Path, said: list[str], folder: str = "") -> pathlib.Path:
    """A repository at `root` whose commits say, oldest first, what `said` names; `folder`, the project, is returned."""
    root.mkdir(parents=True)
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    _commit(root, {f"{folder}/package.json" if folder else "package.json": _PACKAGE}, "the project")
    for what in said:
        _commit(root, {f"{folder}/{path}" if folder else path: text for path, text in _files(what).items()}, what)
    return root / folder if folder else root


def _state(folder: pathlib.Path) -> dict:
    """What the user's folder is: its entries, its test's file, HEAD, its status, and the packages it has."""
    packages = folder / "node_modules"
    return {
        "entries": sorted(path.name for path in folder.iterdir()),
        "test": (folder / "test/sum.test.mjs").read_text(encoding="utf-8"),
        "head": git_help.git(folder, "rev-parse", "HEAD"),
        "status": git_help.git(folder, "status", "--porcelain"),
        "packages": sorted(path.name for path in packages.iterdir()) if packages.is_dir() else [],
    }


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


def _asked(core):
    """The project's model, once Node was asked about it."""
    return until(lambda: (model := core.commands.run("node.model")).tests and model)


def test_the_commit_that_broke_the_test_is_found_and_the_folder_is_left_alone(opened, tmp_path):
    root = _repository(tmp_path / "repo", [PASSES, PASSES, FAILS, DOES_NOT_LOAD, FAILS_STILL, UNRELATED])
    Trust().trust(root)
    core = opened(root)
    _asked(core)
    (root / "notes.txt").write_text("not committed\n", encoding="utf-8")
    before = _state(root)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    name, found = core.breaking.found
    assert name == NAME and answer == found.said
    assert [commit.subject for commit in found.broke] == [FAILS]
    assert found.passes.subject == PASSES
    assert found.tried >= 4
    assert answer == f"{found.broke[0].sha[:8]} of {found.broke[0].date} broke it: {FAILS}"
    assert (root / "notes.txt").read_text(encoding="utf-8") == "not committed\n"
    assert _state(root) == before


def test_a_last_commit_whose_file_does_not_load_gives_no_commit(opened, tmp_path):
    root = _repository(tmp_path / "repo", [PASSES, PASSES, FAILS, DOES_NOT_LOAD])
    Trust().trust(root)
    core = opened(root)
    _asked(core)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer.startswith("It could not run in a copy of the last commit")
    assert core.breaking.found[1].broke == ()


def test_a_commit_that_does_not_have_the_test_yet_does_not_tell(opened, tmp_path):
    root = _repository(tmp_path / "repo", [PASSES, NOT_YET, FAILS])
    Trust().trust(root)
    core = opened(root)
    _asked(core)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    found = core.breaking.found[1]
    assert [commit.subject for commit in found.broke] == [FAILS, NOT_YET] and found.tried == 3
    assert answer.startswith("One of 2 commits broke it, those between could not run it")


def test_the_project_in_a_folder_below_the_top_of_its_repository_is_tried_there(opened, tmp_path):
    folder = _repository(tmp_path / "repo", [PASSES, PASSES, FAILS], folder="pkg")
    Trust().trust(folder)
    core = opened(folder)
    _asked(core)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer.endswith(f"broke it: {FAILS}") and [commit.subject for commit in core.breaking.found[1].broke] == [FAILS]


_WORKSPACE = json.dumps({"name": "root", "workspaces": ["packages/lib"], "scripts": {"test": "node --test"}}, indent=1)
_LIB = json.dumps({"name": "lib", "version": "1.0.0", "type": "module", "main": "index.mjs"}, indent=1)
_USES = "import { test } from 'node:test';\nimport assert from 'node:assert';\nimport { sum } from 'lib';\n\ntest('adds', () => assert.equal(sum(1, 2), 3));\n"
_BROKE = "the library is wrong"
_WORKSPACE_NAME = "test/uses.test.mjs::adds"


@posix
def test_a_test_that_imports_a_sibling_package_runs_with_the_commit_s_copy_of_it(opened, tmp_path):
    """npm, yarn and pnpm link a workspace's own package as `node_modules/lib -> ../packages/lib`: in the copy that link must
    lead to the copy, else every commit runs with the code of today."""
    root = tmp_path / "repo"
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    _commit(
        root,
        {"package.json": _WORKSPACE, "packages/lib/package.json": _LIB, "packages/lib/index.mjs": _SUM % "+", "test/uses.test.mjs": _USES},
        "it all passes",
    )
    _commit(root, {"notes.txt": UNRELATED}, UNRELATED)
    _commit(root, {"packages/lib/index.mjs": _SUM % "-"}, _BROKE)
    (root / "node_modules").mkdir()
    (root / "node_modules/lib").symlink_to("../packages/lib", target_is_directory=True)
    Trust().trust(root)
    core = opened(root)
    _asked(core)

    answer = core.commands.run("tests.find_breaking_commit", name=_WORKSPACE_NAME)

    assert [commit.subject for commit in core.breaking.found[1].broke] == [_BROKE]
    assert answer.endswith(f"broke it: {_BROKE}")


@posix
def test_a_sibling_beside_the_opened_folder_is_the_commit_s_too(opened, tmp_path):
    """The folder opened is one package of the repository, whose `node_modules` leads to another beside it."""
    root = tmp_path / "repo"
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    lib = {"packages/lib/package.json": _LIB, "packages/lib/index.mjs": _SUM % "+"}
    _commit(root, {"packages/app/package.json": _PACKAGE, "packages/app/test/uses.test.mjs": _USES, **lib}, "it all passes")
    _commit(root, {"packages/lib/index.mjs": _SUM % "-"}, _BROKE)
    app = root / "packages/app"
    (app / "node_modules").mkdir()
    (app / "node_modules/lib").symlink_to("../../lib", target_is_directory=True)
    Trust().trust(app)
    core = opened(app)
    _asked(core)

    core.commands.run("tests.find_breaking_commit", name=_WORKSPACE_NAME)

    assert [commit.subject for commit in core.breaking.found[1].broke] == [_BROKE]


def test_the_packages_of_the_folders_above_are_lent_too(tmp_path):
    _tree(tmp_path, {"node_modules/jest/x": "", "packages/app/node_modules/lib/x": "", "packages/lib/node_modules/other/x": ""})
    assert breaking_node.folders_that_lend(tmp_path, tmp_path / "packages/app") == [".", "packages/app"]
    assert breaking_node.folders_that_lend(tmp_path, tmp_path) == [".", "packages/app", "packages/lib"]


@posix
def test_a_link_that_leads_to_itself_lends_nothing_and_raises_nothing(tmp_path):
    user, copy = tmp_path / "user", tmp_path / "copy"
    _tree(user, {"node_modules/jest/package.json": "{}"})
    (user / "node_modules/round").symlink_to("round")
    copy.mkdir()
    assert breaking_node.lend_packages(user, copy, [""]) is True
    assert (copy / "node_modules/jest").exists() and not (copy / "node_modules/round").is_symlink()


@posix
def test_nothing_of_the_command_leads_back_to_the_user_s_folder(opened, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    package = {"name": "demo", "scripts": {"test": f"NODE_OPTIONS=--experimental-vm-modules jest --config={root}/jest.config.js"}, "devDependencies": {"jest": "1"}}
    _commit_first(root, {"package.json": json.dumps(package), "a.test.js": "test('adds', () => {});\n"})
    fake_framework(root, "jest", "")
    monkeypatch.setenv("NODE_PATH", f"/elsewhere:{root}/lib")
    Trust().trust(root)
    core = opened(root)
    _asked(core)
    ran = []
    trier = breaking_node.NodeTrier(core, "node", "a.test.js::adds", lambda argv, at, env, _most: (ran.append((argv, at, env)), (0, []))[1])
    where, folder = tmp_path / "copy", tmp_path / "folder"
    where.mkdir()
    folder.mkdir()

    trier.try_commit(None, folder, where)

    argv, at, env = ran[0]
    assert at == where and not [word for word in argv if str(root) in word]
    assert str(where / "node_modules/jest/cli.js") in argv and f"--config={where}/jest.config.js" in argv
    assert env["NODE_PATH"] == f"/elsewhere:{where}/lib" and env["NODE_OPTIONS"] == "--experimental-vm-modules" and env["CI"] == "1"


def _commit_first(root: pathlib.Path, files: dict[str, str]) -> None:
    root.mkdir(parents=True)
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    _commit(root, files, "first")


def test_a_case_of_a_table_is_named_after_its_test_as_that_commit_has_it(tmp_path):
    source = "describe('sum', () => {\n  it.each([[1], [2]])('adds %i', () => {});\n});\n"
    written = node_tests.tests_of("a.test.ts", source)
    cases = [_entry("adds 1", "passed", "sum", line=2), _entry("adds 2", "failed", "sum", line=2)]
    said = json.dumps({"testResults": [{"name": str(tmp_path / "a.test.ts"), "status": "failed", "assertionResults": cases}]})
    ask = lambda name: breaking_node.answer_of(said, name, tmp_path, tmp_path, written=written)
    [test] = written
    assert ask(f"{test.id}::adds 1") is True and ask(f"{test.id}::adds 2") is False and ask(test.id) is False


def _tree(root: pathlib.Path, files: dict[str, str]) -> None:
    """A folder of `files`, each written at its name."""
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


@posix
def test_the_packages_of_the_user_are_lent_to_the_copy(tmp_path):
    user, copy = tmp_path / "user", tmp_path / "copy"
    _tree(user, {"node_modules/jest/bin/jest.js": "", "node_modules/@vitest/coverage-v8/package.json": "{}", "node_modules/.bin/jest": ""})
    _tree(user, {"node_modules/.cache/x": "", "node_modules/@vitest/.cache/x": "", "node_modules/.vite/x": ""})
    copy.mkdir()

    assert breaking_node.lend_packages(user, copy, [""]) is True

    lent = copy / "node_modules"
    assert sorted(path.name for path in lent.iterdir()) == [".bin", "@vitest", "jest"]
    assert (lent / "jest").resolve() == (user / "node_modules/jest").resolve()
    assert (lent / ".bin").is_symlink() and sorted(path.name for path in (lent / ".bin").iterdir()) == ["jest"]
    assert (lent / "@vitest" / "coverage-v8").resolve() == (user / "node_modules/@vitest/coverage-v8").resolve()


@posix
def test_a_link_to_a_folder_of_the_project_leads_into_the_copy(tmp_path):
    user, copy = tmp_path / "user", tmp_path / "copy"
    _tree(user, {"packages/lib/package.json": "{}", "node_modules/jest/package.json": "{}"})
    (user / "node_modules/lib").symlink_to("../packages/lib", target_is_directory=True)
    copy.mkdir()

    assert breaking_node.lend_packages(user, copy, [""]) is True

    assert (copy / "node_modules/lib").resolve() == (copy / "packages/lib").resolve()
    assert (copy / "node_modules/jest").resolve() == (user / "node_modules/jest").resolve()


@posix
def test_a_node_modules_that_a_commit_has_of_its_own_is_left_alone(tmp_path):
    user, copy = tmp_path / "user", tmp_path / "copy"
    _tree(user, {"node_modules/jest/package.json": "{}", "node_modules/lib/package.json": "{}"})
    _tree(copy, {"node_modules/jest/package.json": "the commit's"})

    assert breaking_node.lend_packages(user, copy, [""]) is True

    assert (copy / "node_modules/jest/package.json").read_text(encoding="utf-8") == "the commit's"
    assert not (copy / "node_modules/lib").exists()


def test_a_system_that_refuses_links_says_so(tmp_path, monkeypatch):
    def no_links(_self, *_args, **_how):
        raise OSError("no links here")

    monkeypatch.setattr(pathlib.Path, "symlink_to", no_links)
    user, copy = tmp_path / "user", tmp_path / "copy"
    _tree(user, {"node_modules/jest/package.json": "{}"})
    copy.mkdir()

    assert breaking_node.lend_packages(user, copy, [""]) is False


def test_the_folders_of_the_project_that_have_packages(tmp_path):
    _tree(tmp_path, {"node_modules/jest/x": "", "web/node_modules/jest/x": "", "node_modules/jest/node_modules/inner/x": "", ".git/node_modules/x": ""})
    assert breaking_node.folders_with_packages(tmp_path) == ["", "web"]


def _entry(title: str, status: str, *groups: str, line: int | None = None, failures: tuple[str, ...] = ()) -> dict:
    place = line and {"line": line, "column": 3}
    return {"ancestorTitles": list(groups), "title": title, "status": status, "duration": 12, "failureMessages": list(failures), "location": place}


def _report(folder: pathlib.Path) -> str:
    """What jest and vitest leave: a test that failed, one that passed, one that was left out, a file that did not load."""
    return json.dumps({"testResults": [
        {"name": str(folder / "a.test.ts"), "status": "failed", "assertionResults": [
            _entry("adds", "failed", "sum", line=6, failures=("AssertionError: expected 2 to be 3",)),
            _entry("waits", "passed", "sum", line=8),
            _entry("later", "pending", "sum", line=9),
        ]},
        {"name": str(folder / "broken.test.ts"), "status": "failed", "message": "Cannot find module 'x'", "assertionResults": []},
    ]})


@pytest.mark.parametrize("name, answer", [
    ("a.test.ts::sum::adds", False), ("a.test.ts::sum::waits", True), ("a.test.ts::sum::later", None),
    ("a.test.ts", False), ("broken.test.ts", None), ("b.test.ts::adds", None),
])
def test_what_jest_and_vitest_said_of_one_test(tmp_path, name, answer):
    assert breaking_node.answer_of(_report(tmp_path), name, tmp_path, tmp_path) is answer
    assert breaking_node.answer_of("", name, tmp_path, tmp_path) is None


def _event(name: str, file: pathlib.Path, *, nesting: int = 0, ok: bool = True, group: bool = False, left_out: bool = False, said: str = "") -> str:
    """One line of what node_reporter.mjs writes for `node --test`."""
    event = {"name": name, "nesting": nesting, "file": str(file), "line": 3, "ok": ok, "left_out": left_out, "group": group, "ms": 3}
    return json.dumps({**event, "failure": "", "said": said})


def test_what_node_said_of_one_test(tmp_path):
    test = tmp_path / "a.test.mjs"
    said = "\n".join([
        _event("adds", test),
        _event("waits", test, ok=False, said="AssertionError: 1 != 2"),
        _event("later", test, left_out=True),
        _event("a.test.mjs", test, group=True),
    ])
    assert breaking_node.answer_of(said, "a.test.mjs::adds", tmp_path, tmp_path, events=True) is True
    assert breaking_node.answer_of(said, "a.test.mjs::waits", tmp_path, tmp_path, events=True) is False
    assert breaking_node.answer_of(said, "a.test.mjs::later", tmp_path, tmp_path, events=True) is None
    assert breaking_node.answer_of(said, "a.test.mjs", tmp_path, tmp_path, events=True) is False
    assert breaking_node.answer_of(said, "b.test.mjs::adds", tmp_path, tmp_path, events=True) is None


def test_a_file_that_node_could_not_load_tells_nothing(tmp_path):
    broken = tmp_path / "broken.test.mjs"
    said = _event(str(broken), broken, ok=False, said="SyntaxError: Unexpected token ';'")
    assert breaking_node.answer_of(said, "broken.test.mjs::adds", tmp_path, tmp_path, events=True) is None
    assert breaking_node.answer_of(said, "broken.test.mjs", tmp_path, tmp_path, events=True) is None


@pytest.mark.parametrize("lines, why", [
    (["the tests ran", "Error: cannot open x"], "Error: cannot open x"),
    (["  SyntaxError: Unexpected token ';'"], "SyntaxError: Unexpected token ';'"),
    (["", "Cannot find module 'lib'", "TypeError: x is not a function"], "Cannot find module 'lib'"),
    (["ReferenceError: x is not defined"], "ReferenceError: x is not defined"),
    (["all is well"], ""),
])
def test_the_reason_that_a_commit_could_not_run_the_test(lines, why):
    assert breaking_node.NodeTrier.why(lines) == why


def test_the_reason_is_cut_to_300_letters():
    said = f"Error: {'a' * 400}"
    assert breaking_node.NodeTrier.why([said]) == said[:300]
