"""What pre-commit says of a project's files, read into hooks and problems."""

import time

from candide.core.commit_checks import another, Hook, Problem, hooks_of, problems_of, summary

OUTPUT = """\
[INFO] Installing environment for https://github.com/astral-sh/ruff-pre-commit.
trim trailing whitespace.................................................Failed
- hook id: trailing-whitespace
- exit code: 1
- files were modified by this hook

Fixing a.py

check yaml...............................................................Failed
- hook id: check-yaml
- exit code: 1

while parsing a flow node
expected the node content, but found '<stream end>'
  in "b.yml", line 2, column 1

check toml...........................................(no files to check)Skipped
fix end of files.........................................................Passed
ruff.....................................................................Failed
- hook id: ruff
- exit code: 1

a.py:2:12: F821 Undefined name `y`
  |
1 | def f(x):
2 |     return y
  |            ^ F821
  |

Found 1 error.

ruff-format..............................................................Failed
- hook id: ruff-format
- files were modified by this hook

1 file reformatted

mypy.....................................................................Failed
- hook id: mypy
- exit code: 1

a.py:5: error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]
Found 1 error in 1 file (checked 1 source file)
"""

HOOKS = [
    Hook("trim trailing whitespace", "trailing-whitespace", "failed", True, ("Fixing a.py",)),
    Hook(
        "check yaml",
        "check-yaml",
        "failed",
        False,
        ("while parsing a flow node", "expected the node content, but found '<stream end>'", '  in "b.yml", line 2, column 1'),
    ),
    Hook("check toml", "check toml", "skipped", False, ()),
    Hook("fix end of files", "fix end of files", "passed", False, ()),
    Hook(
        "ruff",
        "ruff",
        "failed",
        False,
        (
            "a.py:2:12: F821 Undefined name `y`",
            "  |",
            "1 | def f(x):",
            "2 |     return y",
            "  |            ^ F821",
            "  |",
            "Found 1 error.",
        ),
    ),
    Hook("ruff-format", "ruff-format", "failed", True, ("1 file reformatted",)),
    Hook(
        "mypy",
        "mypy",
        "failed",
        False,
        (
            'a.py:5: error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]',
            "Found 1 error in 1 file (checked 1 source file)",
        ),
    ),
]

PROBLEMS = [
    Problem("b.yml", 1, 0, "expected the node content, but found '<stream end>'", "check-yaml"),
    Problem("a.py", 1, 11, "F821 Undefined name `y`", "ruff"),
    Problem(
        "a.py",
        4,
        0,
        'error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]',
        "mypy",
    ),
]


def _run(*hooks: str) -> str:
    return "\n".join(hooks)


def test_each_hook_is_read_with_its_name_its_id_and_what_it_said():
    assert hooks_of(OUTPUT) == HOOKS


def test_what_the_failed_hooks_found_is_where_the_editor_needs_it():
    assert problems_of(hooks_of(OUTPUT)) == PROBLEMS


def test_a_coloured_output_reads_as_the_plain_one():
    coloured = (
        "\x1b[1mruff\x1b[0m" + "." * 69 + "\x1b[31mFailed\x1b[0m\n"
        "- hook id: ruff\n\n\x1b[1ma.py\x1b[0m:2:12: \x1b[31mF821\x1b[0m Undefined name `y`\n"
    )
    assert hooks_of(coloured) == [Hook("ruff", "ruff", "failed", False, ("a.py:2:12: F821 Undefined name `y`",))]
    assert problems_of(hooks_of(coloured)) == [Problem("a.py", 1, 11, "F821 Undefined name `y`", "ruff")]


def test_what_found_something_and_what_changed_files_are_one_sentence():
    assert summary(hooks_of(OUTPUT), OUTPUT) == (
        "check-yaml, ruff and mypy found something, trailing-whitespace and ruff-format changed files: look at them, then commit again"
    )
    changed = _run(
        "ruff-format..............................................................Failed",
        "- hook id: ruff-format",
        "- files were modified by this hook",
        "",
        "1 file reformatted",
    )
    assert summary(hooks_of(changed), changed) == "ruff-format changed files: look at them, then commit again"
    found = _run("check-yaml...............................................................Failed", "- hook id: check-yaml", "", "bad.py:1: the node is not there")
    assert summary(hooks_of(found), found) == "check-yaml found something"


def test_all_passed_counts_the_skipped_ones_out():
    passed = _run(
        "fix end of files.........................................................Passed",
        "check toml...........................................(no files to check)Skipped",
        "ruff.....................................................................Passed",
    )
    assert summary(hooks_of(passed), passed) == "All 2 checks passed"


def test_at_most_three_names_are_said():
    found = _run(*(f"{name}.....................................................................Failed\n- hook id: {name}\n\n{name}.py:2: x" for name in ("a", "b", "c", "d", "e")))
    assert summary(hooks_of(found), found) == "a, b, c and 2 more found something"


def test_an_error_of_pre_commit_itself_loses_its_mark():
    unstaged = "[ERROR] Your pre-commit configuration is unstaged.\nexit 1"
    assert hooks_of(unstaged) == []
    assert summary(hooks_of(unstaged), unstaged) == "Your pre-commit configuration is unstaged."


def test_the_output_of_something_else_is_its_last_line():
    assert summary([], "On branch main\nnothing to commit, working tree clean\n") == "nothing to commit, working tree clean"
    assert summary([], "") == ""


def test_a_url_is_no_path_and_a_file_may_have_its_windows_drive():
    output = _run(
        "codespell................................................................Failed",
        "- hook id: codespell",
        "",
        "https://x:80: not a file",
        "x://yy:80: not a file",
        "C:3: not a file either",
        r"C:\src\a.py:3: teh ==> the",
        "words above",
        " --> x://yy:3:5",
    )
    assert problems_of(hooks_of(output)) == [Problem(r"C:\src\a.py", 2, 0, "teh ==> the", "codespell")]


def test_at_most_five_hundred_problems_one_for_each_place():
    lines = [f"a.py:{number}: E{number} something is wrong" for number in range(1, 701)]
    repeated = _run("ruff.....................................................................Failed", "- hook id: ruff", "", *lines, *lines[:50])
    found = problems_of(hooks_of(repeated))
    assert len(found) == 500
    assert found[0] == Problem("a.py", 0, 0, "E1 something is wrong", "ruff")


ONE_HOOK = (
    "check file.{0}" + "." * 60 + "Failed\n"
    "- hook id: check-{0}\n"
    "- exit code: 1\n"
    "\n"
    "f{0}.py:2:5: E{0} something is wrong\n"
    "  |\n"
    "1 | x = 1\n"
)


def _five_megabytes() -> tuple[str, int]:
    """A run of that many hooks whose output is over 5 MB."""
    blocks: list[str] = []
    size = 0
    while size < 5_000_000:
        head, _, rest = ONE_HOOK.format(len(blocks)).partition("\n")
        name = head.rstrip("abcdefghijklmnopqrstuvwxyzPFS").rstrip(".")
        blocks.append(f"{name:.<73}{head[len(name):].lstrip('.')}\n{rest}")
        size += len(blocks[-1]) + 1
    return "\n".join(blocks), len(blocks)


def test_five_megabytes_are_read_in_less_than_a_second():
    output, count = _five_megabytes()
    began = time.thread_time()  # the work of this thread: other tests or a build on the computer do not count
    hooks = hooks_of(output)
    problems = problems_of(hooks)
    summary(hooks, output)
    assert time.thread_time() - began < 1.0
    assert len(hooks) == count and len(problems) == 500


def test_a_line_of_a_hook_that_looks_like_a_result_is_what_it_said():
    said = (
        "ruff.....................................................................Failed\n- hook id: ruff\n- exit code: 1\n\n"
        "All checks...........Passed\na.py:2:12: F821 Undefined name `y`\n"
        "\u00e9t\u00e9 \u65e5\u672c................................................................Passed\n"
    )
    hooks = hooks_of(said)
    assert [(hook.id, hook.status) for hook in hooks] == [("ruff", "failed"), ("\u00e9t\u00e9 \u65e5\u672c", "passed")]
    assert [(problem.path, problem.line) for problem in problems_of(hooks)] == [("a.py", 1)]


def test_the_places_in_what_another_hook_said_are_found():
    assert problems_of([another("lint\n\na.js:3:1: no semicolon\n3 mistakes\n")]) == [Problem("a.js", 2, 0, "no semicolon", "")]


def test_the_place_on_a_line_of_its_own_goes_with_the_words_above():
    """As ruff 0.17, rustc and check-json write it."""
    said = (
        "F401 [*] `os` imported but unused\n --> a.py:1:8\n  |\n1 | import os\n  |        ^^\nhelp: Remove unused import: `os`\n  |\n\n"
        "F821 Undefined name `y`\n --> a.py:5:12\n  |\n5 |     return y\n  |            ^\n\nFound 2 errors.\n"
        "error[E0425]: cannot find value `y` in this scope\n   --> src/main.rs:2:5\n"
        "c.json: Failed to json decode (Illegal trailing comma before end of object: line 1 column 8 (char 7))\n"
    )
    assert [(each.path, each.line, each.column, each.message) for each in problems_of([another(said)])] == [
        ("a.py", 0, 7, "F401 [*] `os` imported but unused"),
        ("a.py", 4, 11, "F821 Undefined name `y`"),
        ("src/main.rs", 1, 4, "error[E0425]: cannot find value `y` in this scope"),
        ("c.json", 0, 7, "Failed to json decode (Illegal trailing comma before end of object: line 1 column 8 (char 7))"),
    ]
