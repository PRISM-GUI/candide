"""The project's workflows, checked as it opens and as one types, with a stand-in for actionlint."""

import json
import sys
import time

import pytest

from candide.core import tools, workflow_checks
from candide.core.core import open_workspace
from candide.core.spelling import NoProgram
from candide.plugins import workflows
from conftest import write_program

CI = "name: ci\non: push\nbranchs: [main]\n"
MESSAGE = 'unexpected key "branchs" for "push" section: did you mean "branches"?'
MISTAKES = [{
    "message": 'unexpected key "branchs" for "push" section. expected one of "branches", "paths-ignore"',
    "filepath": ".github/workflows/ci.yml",
    "line": 3,
    "column": 1,
    "end_column": 8,
    "kind": "syntax-check",
}]

FAKE = """\
import json, pathlib, sys
text = sys.stdin.read()
pathlib.Path(%(record)r).open("a").write("asked\\n")
found = [each for each in json.loads(%(mistakes)r) if "branchs" in text]
print(json.dumps(found))
sys.exit(1 if found else 0)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project holding one workflow, and a stand-in for actionlint that finds `branchs` in it."""
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    (folder / "ci.yml").write_text(CI)
    (folder / "notes.txt").write_text("not a workflow\n")
    (tmp_path / "bin").mkdir()
    record = tmp_path / "asked.txt"
    program = write_program(tmp_path / "bin", "actionlint", FAKE % {"record": str(record), "mistakes": json.dumps(MISTAKES)})
    monkeypatch.setattr(workflow_checks, "program", lambda _root: str(program))
    monkeypatch.setattr(workflow_checks, "shellcheck", lambda _root: None)
    return tmp_path, record, str(program)


def _facts(core):
    return sorted(
        (fact.location.path, fact.location.range.start.line, fact.location.range.start.character, fact.location.range.end.character,
         fact.data["severity"], fact.message)
        for fact in core.facts.all("diagnostic")
        if fact.source == workflows.SOURCE
    )


def _until(wanted, seconds=10.0):
    until = time.monotonic() + seconds
    while time.monotonic() < until and not wanted():
        time.sleep(0.02)
    return wanted()


def test_every_workflow_of_the_project_is_checked_as_it_opens(project):
    root, _record, _program = project
    core = open_workspace(root)
    try:
        assert _until(lambda: _facts(core))
        assert _facts(core) == [(".github/workflows/ci.yml", 2, 0, 8, "error", MESSAGE)]
    finally:
        core.close()


def test_a_workflow_typed_in_is_checked_again(project):
    root, _record, _program = project
    core = open_workspace(root)
    try:
        assert _until(lambda: _facts(core))
        core.documents.open(".github/workflows/ci.yml")
        core.documents.change(".github/workflows/ci.yml", "name: ci\non: push\n")
        assert _until(lambda: _facts(core) == [])
    finally:
        core.close()


def test_a_workflow_closed_without_saving_has_the_problems_of_the_disk(project):
    root, _record, _program = project
    core = open_workspace(root)
    try:
        assert _until(lambda: _facts(core))
        core.documents.open(".github/workflows/ci.yml")
        core.documents.change(".github/workflows/ci.yml", "name: ci\non: push\n")
        assert _until(lambda: _facts(core) == [])
        core.documents.close(".github/workflows/ci.yml")
        assert _until(lambda: _facts(core))
    finally:
        core.close()


def test_a_workflow_deleted_while_it_is_checked_has_no_problem(project, monkeypatch):
    root, _record, _program = project
    file, real = root / ".github/workflows/ci.yml", workflow_checks.check
    checked = []
    monkeypatch.setattr(workflow_checks, "check", lambda *asked: [file.unlink(missing_ok=True), checked.append(1), real(*asked)][2])
    core = open_workspace(root)
    try:
        assert _until(lambda: checked)
        core.workflows._worker.submit(lambda: None).result(10)
        assert _facts(core) == []
    finally:
        core.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs a right there")
def test_a_folder_of_workflows_that_is_a_link_is_not_followed(project, tmp_path_factory):
    root, record, _program = project
    other = tmp_path_factory.mktemp("elsewhere")
    (root / ".github/workflows").rename(other / "workflows")
    (root / ".github/workflows").symlink_to(other / "workflows")
    core = open_workspace(root)
    try:
        assert core.commands.run("workflows.check") == [] and not core.workflows.is_wanted
        core.workflows._worker.submit(lambda: None).result(10)
        assert not record.exists()
    finally:
        core.close()


def test_a_program_that_says_something_else_is_told_once(project, monkeypatch, caplog):
    root, _record, _program = project
    monkeypatch.setattr(workflow_checks, "read", lambda _output, _text: [][0])
    core = open_workspace(root)
    try:
        assert _until(lambda: "did not read a workflow" in caplog.text)
        core.workflows.check_all()
        core.workflows._worker.submit(lambda: None).result(10)
        assert caplog.text.count("did not read a workflow") == 1
    finally:
        core.close()


def test_a_workflow_deleted_loses_its_problems(project):
    root, _record, _program = project
    core = open_workspace(root)
    try:
        assert _until(lambda: _facts(core))
        (root / ".github" / "workflows" / "ci.yml").unlink()
        assert _until(lambda: _facts(core) == [], 20.0)
    finally:
        core.close()


def test_nothing_runs_in_a_project_without_a_workflow(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "bin").mkdir()
    record = tmp_path / "asked.txt"
    program = write_program(tmp_path / "bin", "actionlint", FAKE % {"record": str(record), "mistakes": json.dumps(MISTAKES)})
    monkeypatch.setattr(workflow_checks, "program", lambda _root: str(program))
    monkeypatch.setattr(workflow_checks, "shellcheck", lambda _root: None)
    core = open_workspace(tmp_path)
    try:
        assert core.workflows.is_wanted is False
        assert core.commands.run("workflows.check") == []
        time.sleep(0.6)
        assert not record.exists() and _facts(core) == []
    finally:
        core.close()


def test_the_command_says_the_place_and_the_words_of_every_mistake(project):
    root, _record, _program = project
    core = open_workspace(root)
    try:
        assert core.commands.run("workflows.check") == [f".github/workflows/ci.yml:3: error: {MESSAGE}"]
        core.documents.open(".github/workflows/ci.yml")
        core.documents.change(".github/workflows/ci.yml", "name: ci\n")
        assert core.commands.run("workflows.check") == []
    finally:
        core.close()


def test_a_workflow_over_a_megabyte_is_said_at_its_first_line_to_be_too_long(project):
    root, _record, _program = project
    (root / ".github" / "workflows" / "big.yml").write_text("name: big\n# " + "x" * (1 << 20) + "\n")
    core = open_workspace(root)
    try:
        assert _until(lambda: any(fact[0] == ".github/workflows/big.yml" for fact in _facts(core)))
        assert [fact for fact in _facts(core) if fact[0] == ".github/workflows/big.yml"] == [
            (".github/workflows/big.yml", 0, 0, 0, "warning", workflows._TOO_LONG)
        ]
    finally:
        core.close()


def test_more_workflows_than_are_read_is_said_once(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(workflow_checks, "program", lambda _root: None)  # the folder alone is read
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    left_out = 3
    for number in range(workflows._MOST_FILES + left_out):
        (folder / f"ci{number:03}.yml").write_text("name: ci\n")
    core = open_workspace(tmp_path)
    try:
        assert len(core.workflows._paths()) == workflows._MOST_FILES
        assert _until(lambda: f"{left_out} are left out" in caplog.text)
        core.workflows._paths()
        core.workflows.check_all()
        core.workflows._worker.submit(lambda: None).result(10)
    finally:
        core.close()
    assert caplog.text.count("are left out") == 1


def test_it_is_worth_installing_only_for_a_project_with_a_workflow(project, monkeypatch):
    root, _record, _program = project
    core = open_workspace(root)
    try:
        assert core.workflows.is_wanted is False
        monkeypatch.setattr(workflow_checks, "program", lambda _root: None)
        assert core.workflows.is_wanted is True
        with pytest.raises(NoProgram):
            core.commands.run("workflows.check")
    finally:
        core.close()


def test_installing_both_packages_checks_everything(project, monkeypatch):
    root, _record, program = project
    monkeypatch.setattr(workflow_checks, "program", lambda _root: None)
    core = open_workspace(root)
    asked = []
    try:
        monkeypatch.setattr(tools, "install", lambda name: asked.append(name))
        monkeypatch.setattr(workflow_checks, "program", lambda _root: program)
        assert core.commands.run("workflows.install") == "actionlint is installed"
        assert asked == ["actionlint-py", "shellcheck-py"]
        assert _until(lambda: _facts(core))
    finally:
        core.close()
