"""What actionlint says of a workflow, in words one can read, and where each mistake is in the file."""

import json
import pathlib
import subprocess
import sys
import time

import pytest

from candide.core import workflow_checks
from candide.core.workflow_checks import is_workflow, read
from conftest import process_alive, write_program

SAID = pathlib.Path(__file__).parents[1] / "data" / "actionlint.json"
PATH = ".github/workflows/t.yml"
UNTRUSTED = (
    '"github.event.pull_request.title" is potentially untrusted. avoid using it directly in inline scripts. instead, pass it through an '
    "environment variable. see https://docs.github.com/en/actions/reference/security/secure-use#good-practices-for-mitigating-script-"
    "injection-attacks for more details"
)

# The file that actionlint read, as far as where its items point goes: what matters is its lines.
WORKFLOW = "\n".join([
    "name: ci",
    "on: push",
    "jobs:",
    "  build:",
    "    runs-on: ubuntu-latest",
    "    steps:",
    "      - run: |",
    "          if true",
    "          then echo yes",
    "      - run: echo ${{ matrix.pyton }}",
    "      - run: >",
    "          if true",
    "          then echo yes",
])


def _item(line, column, end_column, kind, message):
    return {"message": message, "filepath": PATH, "line": line, "column": column, "end_column": end_column, "kind": kind}


def _shellcheck(line, column, end_column, said):
    return _item(line, column, end_column, "shellcheck", f"shellcheck reported issue in this script: {said}")


def _message_item(message, kind="syntax-check"):
    return {"message": message, "filepath": PATH, "line": 1, "column": 1, "end_column": 2, "kind": kind}


def test_every_mistake_of_a_real_file_in_words_one_can_read():
    said = read(SAID.read_text("utf-8"), WORKFLOW)
    assert [(each.line, each.begin, each.end, each.severity, each.message) for each in said] == [
        (3, 4, 12, "error", 'unexpected key "branchs" for "push" section: did you mean "branches"?'),
        (13, 10, 22, "error", 'actions/checkout@v4 has no input "fetch_depth": did you mean "fetch-depth"?'),
        (14, 22, 34, "error", '"pyton" is not defined: did you mean "python"?'),
        (15, 12, 28, "error", '"event_nam" is not defined: did you mean "event_name"?'),
        (16, 22, 53, "warning", UNTRUSTED),
        (18, 8, 13, "error", 'unexpected key "shel" for step to run shell command: did you mean "shell"?'),
        (20, 2, 9, "error", 'job "deploy" needs job "buld" which does not exist in this workflow'),
        (22, 13, 25, "warning", 'label "ubuntu-latst" is unknown: did you mean "ubuntu-latest"?'),
        (24, 22, 39, "error", '"a" is not defined'),
    ]


def test_each_is_under_the_words_it_is_about():
    lines = SAID.with_suffix(".yml").read_text("utf-8").split("\n")
    said = read(SAID.read_text("utf-8"), "\n".join(lines))
    assert [lines[each.line][each.begin : each.end] for each in said] == [
        "branchs:", "fetch_depth:", "matrix.pyton", "github.event_nam", "github.event.pull_request.title", "shel:", "deploy:", "ubuntu-latst", "steps.a.outputs.b",
    ]


@pytest.mark.parametrize("output", ["null", "{}", "[null]", '["a"]', "nothing"])
def test_what_is_no_list_of_mistakes_is_an_error_to_say(output):
    with pytest.raises(ValueError):
        read(output, "")


def test_a_name_of_no_object_is_said_with_those_there_are():
    object_type = "{" + "; ".join(f"k{number}: string" for number in range(8)) + "}"
    said = read(json.dumps([_message_item(f'property "b" is not defined in object type {object_type}')]), "")
    assert [each.message for each in said] == ['"b" is not defined: there is ' + ", ".join(f"k{number}" for number in range(8))]


def test_too_many_names_to_read_are_left_out():
    object_type = "{" + "; ".join(f"k{number}: string" for number in range(9)) + "}"
    said = read(json.dumps([_message_item(f'property "b" is not defined in object type {object_type}')]), "")
    assert [each.message for each in said] == ['"b" is not defined']


def test_a_script_of_several_lines_points_where_the_mistake_is_in_the_file():
    said = read(json.dumps([_shellcheck(7, 9, 12, "SC1050:error:2:3: Expected 'then'")]), WORKFLOW)
    assert [(each.line, each.begin, each.end, each.severity, each.message) for each in said] == [(8, 10, 23, "error", "Expected 'then' (SC1050)")]


def test_a_script_of_one_line_points_at_that_line():
    said = read(json.dumps([_shellcheck(10, 9, 12, "SC2086:warning:1:7: Double quote to prevent globbing")]), WORKFLOW)
    assert [(each.line, each.message, each.severity) for each in said] == [(9, "Double quote to prevent globbing (SC2086)", "warning")]


def test_a_line_folded_into_the_one_of_run_points_at_run():
    said = read(json.dumps([_shellcheck(11, 9, 12, "SC1050:error:3:1: Expected 'then'")]), WORKFLOW)
    assert [(each.line, each.message) for each in said] == [(10, "Expected 'then' (SC1050)")]


def test_a_line_the_file_has_not_points_at_run():
    said = read(json.dumps([_shellcheck(7, 9, 12, "SC1050:error:20:1: Expected 'then'")]), WORKFLOW)
    assert [(each.line, each.message) for each in said] == [(6, "Expected 'then' (SC1050)")]


def test_what_shellcheck_says_of_style_or_twice_is_left_out():
    said = read(json.dumps([
        _shellcheck(7, 9, 12, "SC2086:info:1:7: Double quote to prevent globbing"),
        _shellcheck(7, 9, 12, "SC2250:style:2:1: Prefer putting braces around variable references"),
        _shellcheck(7, 9, 12, "SC2251:error:2:1: This ! is not on a condition"),
        _shellcheck(7, 9, 12, "SC2251:error:2:9: This ! is not on a condition"),
        _shellcheck(7, 9, 12, "SC2336:warning:2:1: cp -r behavior is implementation-defined"),
    ]), WORKFLOW)
    assert [each.message for each in said] == ["This ! is not on a condition (SC2251)"]


def test_the_advice_to_fix_what_was_just_said_is_kept_alone():
    advice = _shellcheck(7, 9, 12, "SC1072:error:2:1: Fix any mentioned problems and try again")
    wrong = _shellcheck(7, 9, 12, "SC1050:error:2:3: Expected 'then'")
    assert [each.message for each in read(json.dumps([advice, wrong]), WORKFLOW)] == ["Expected 'then' (SC1050)"]
    assert [each.message for each in read(json.dumps([advice]), WORKFLOW)] == ["Fix any mentioned problems and try again (SC1072)"]


def test_a_column_of_zero_underlines_the_whole_line():
    (said,) = read(json.dumps([_item(5, 0, 0, "syntax-check", "a mistake")]), WORKFLOW)
    assert (said.begin, said.end) == (0, len(WORKFLOW.split("\n")[4]))


def test_an_accent_before_an_expression_does_not_move_its_mistake():
    line = "    name: \u00e9 ${{ matrix.x }}"
    (said,) = read(json.dumps([_item(1, 18, 24, "expression", 'property "x" is not defined in object type {}')]), line)
    assert line[said.begin : said.end] == "matrix.x"  # as actionlint 1.7.12 says it: the first in bytes, the second not


def test_a_very_long_message_is_read_at_once():
    names = ", ".join(f'"k{number}"' for number in range(150_000))
    message = f'unexpected key "a" for "push" section. expected one of {names}'
    assert len(message) > 1_000_000
    started = time.monotonic()
    (said,) = read(json.dumps([_message_item(message)]), WORKFLOW)
    assert time.monotonic() - started < 1
    assert said.message == 'unexpected key "a" for "push" section'


def test_nothing_is_read_from_nothing():
    assert read("", WORKFLOW) == [] and read("[]", WORKFLOW) == []


@pytest.mark.parametrize(
    "path, wanted",
    [
        (".github/workflows/x.yml", True),
        (".github/workflows/x.yaml", True),
        (".github/workflows/sub/x.yml", False),
        ("a/.github/workflows/x.yml", False),
        (".github/dependabot.yml", False),
        (".github/workflows/x.txt", False),
        (".github/workflows/.yml", False),
        ("", False),
    ],
)
def test_only_the_workflows_directly_in_their_folder(path, wanted):
    assert is_workflow(path) is wanted


SAYING = """\
import json, sys
if %(code)d == 1:
    print(json.dumps([{"message": "a mistake", "line": 1, "column": 1, "end_column": 3, "kind": "syntax-check"}]))
if %(code)d == 3:
    print("actionlint: .github/actionlint.yaml: no such file", file=sys.stderr)
sys.exit(%(code)d)
"""

ASKED = """\
import json, pathlib, sys
pathlib.Path(%(asked)r).write_text(json.dumps({"argv": sys.argv[1:], "text": sys.stdin.read()}))
print(json.dumps([{"message": "a mistake", "line": 1, "column": 1, "end_column": 3, "kind": "syntax-check"}]))
sys.exit(1)
"""


def _saying(tmp_path, code):
    return write_program(tmp_path, "actionlint", SAYING % {"code": code})


def test_nothing_wrong_is_no_mistake(tmp_path):
    assert workflow_checks.check(_saying(tmp_path, 0), None, tmp_path, PATH, "on: push\n") == []


def test_what_it_found_is_read(tmp_path):
    assert [each.message for each in workflow_checks.check(_saying(tmp_path, 1), None, tmp_path, PATH, "on: push\n")] == ["a mistake"]


def test_a_program_that_fails_says_why(tmp_path):
    with pytest.raises(ValueError, match="no such file"):
        workflow_checks.check(_saying(tmp_path, 3), None, tmp_path, PATH, "on: push\n")


def test_it_is_asked_about_the_text_and_the_file_it_is_for(tmp_path):
    asked = tmp_path / "asked.json"
    program = write_program(tmp_path, "actionlint", ASKED % {"asked": str(asked)})
    workflow_checks.check(program, "/usr/bin/shellcheck", tmp_path, PATH, "on: push\n")
    seen = json.loads(asked.read_text())
    assert seen["argv"] == ["-format", "{{json .}}", "-stdin-filename", PATH, "-shellcheck", "/usr/bin/shellcheck", "-pyflakes=", "-"]
    assert seen["text"] == "on: push\n"


def test_without_shellcheck_it_is_told_not_to_ask_it(tmp_path):
    asked = tmp_path / "asked.json"
    program = write_program(tmp_path, "actionlint", ASKED % {"asked": str(asked)})
    workflow_checks.check(program, None, tmp_path, PATH, "on: push\n")
    assert "-shellcheck=" in json.loads(asked.read_text())["argv"]


def test_of_a_folder_nobody_trusts_only_the_text_is_read(tmp_path):
    asked = tmp_path / "asked.json"
    program = write_program(tmp_path, "actionlint", ASKED.replace('"text"', '"folder": str(pathlib.Path.cwd()), "text"') % {"asked": str(asked)})
    workflow_checks.check(program, "/usr/bin/shellcheck", None, PATH, "on: push\n")
    seen = json.loads(asked.read_text())
    assert "-shellcheck=" in seen["argv"] and "/usr/bin/shellcheck" not in seen["argv"]
    assert not pathlib.Path(seen["folder"]).exists()  # an empty one, gone since


@pytest.mark.skipif(sys.platform == "win32", reason="there, what it starts is in its job")
def test_what_it_started_ends_with_the_time_it_has(tmp_path, monkeypatch):
    kept = tmp_path / "pid"
    program = write_program(tmp_path, "actionlint", f"import pathlib, subprocess, time\npathlib.Path({str(kept)!r}).write_text(str(subprocess.Popen(['sleep', '60']).pid))\ntime.sleep(60)\n")
    monkeypatch.setattr(workflow_checks, "_SECONDS", 1.5)
    with pytest.raises(subprocess.TimeoutExpired):
        workflow_checks.check(program, None, tmp_path, PATH, "on: push\n")
    until = time.monotonic() + 5
    while process_alive(int(kept.read_text())) and time.monotonic() < until:
        time.sleep(0.02)
    assert not process_alive(int(kept.read_text()))
