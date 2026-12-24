import json

from candide.plugins.ci_log import SOURCE, diagnostics, failure_lines
from candide.plugins.github_model import Job, Run, parse_jobs, parse_runs, run_line
from candide.plugins.compiler_column import CompiledSources


def _raw(*lines, job="tsan"):
    return "\n".join(f"{job}\tUNKNOWN STEP\t2026-12-22T11:33:04.6360881Z {line}" for line in lines)


def test_a_log_ends_at_its_last_error_and_names_files_from_the_project():
    lines = failure_lines(_raw(
        "/home/runner/work/PRISM/PRISM/src/a.cpp:3:1: error: no\ttab",
        r"D:\a\PRISM\PRISM\src\b.cpp(4): error C2065: gone",
        "/home/runner/work/PRISM/other/c.cpp:1:1: error: elsewhere",
        "##[error]Process completed with exit code 1.",
        "Post job cleanup.",
    ))
    assert lines == [
        "src/a.cpp:3:1: error: no\ttab",
        r"src\b.cpp(4): error C2065: gone",
        "/home/runner/work/PRISM/other/c.cpp:1:1: error: elsewhere",
        "##[error]Process completed with exit code 1.",
    ]


def test_a_log_without_an_error_mark_is_kept():
    assert failure_lines(_raw("a", "b")) == ["a", "b"] and failure_lines("") == []


def test_errors_of_the_tools_become_facts_on_known_files(tmp_path):
    lines = [
        "src/a.cpp:3:5: error: no",
        "src/a.cpp:3:5: error: no",
        "src/a.cpp:9:1: warning: hm",
        "../tests/t.cpp:456: ERROR: CHECK( 2 < 1 ) is NOT correct!",
        r"src\b.cpp(4): error C2065: gone",
        "\x1b[31mE       assert 1 == 2\x1b[0m",
        "E        +  where 1 = f()",
        "",
        "\x1b[31mtests/test_x.py\x1b[0m:12: AssertionError",
        "E   FileNotFoundError: another test's",
        r"C:\hostedtoolcache\Python\subprocess.py:1538: FileNotFoundError",
        "tests/test_x.py:20: ValueError",
        "tests/test_x.py:13: in test_y",
        "../../etc/passwd:1:1: error: outside",
        "/usr/include/x.h:1:1: error: outside",
    ]
    asked = []
    found = diagnostics("linux", lines, lambda path: asked.append(path) or path != "etc/passwd", CompiledSources(tmp_path))
    got = {
        path: [(f.location.range.start.line, f.location.range.start.character, f.message) for f in facts]
        for path, facts in found.items()
    }
    assert got == {
        "src/a.cpp": [(2, 4, "CI, linux: no")],
        "tests/t.cpp": [(455, 0, "CI, linux: CHECK( 2 < 1 ) is NOT correct!")],
        "src/b.cpp": [(3, 0, "CI, linux: C2065: gone")],
        "tests/test_x.py": [(11, 0, "CI, linux: assert 1 == 2"), (19, 0, "CI, linux: ValueError")],
    }
    assert all(f.source == SOURCE and f.data["severity"] == "error" for facts in found.values() for f in facts)
    assert not any(path.startswith(("/", "..")) for path in asked)


def test_runs_and_jobs_are_parsed():
    run = {
        "databaseId": 5, "workflowName": "CI", "headBranch": "main", "headSha": "abc", "displayTitle": "fix",
        "status": "completed", "conclusion": "failure", "url": "https://github.com/a/b/actions/runs/5",
    }
    waiting = {**run, "status": "queued", "conclusion": ""}
    cancelled = {**run, "conclusion": "cancelled"}
    first, second, third = parse_runs(json.dumps([run, waiting, cancelled]))
    assert first == Run(5, "CI", "main", "abc", "fix", "failing", run["url"])
    assert (second.state, third.state) == ("pending", "")
    assert run_line(first) == ("fix", "CI, main", "failing") and run_line(third).state == ""
    steps = [{"name": "Set up", "conclusion": "success"}, {"name": "Test", "conclusion": "failure"}]
    job = {"databaseId": 7, "name": "linux", "status": "completed", "conclusion": "failure", "steps": steps}
    assert parse_jobs(json.dumps({"jobs": [job]})) == [Job(7, "linux", "failing", ("Test",))]


def test_a_compilers_column_is_the_editors(tmp_path):
    source = '\tauto s = "é"; int z = nope;'
    (tmp_path / "a.cpp").write_text(source + "\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("é = nope\n", encoding="utf-8")
    shown = source.expandtabs(8)
    lines = [
        f"a.cpp:1:{shown.index('nope') + 1}: error: gcc", f"    1 | {shown}", "      | " + " " * shown.index("nope") + "^~~~",
        f"\x1b[1ma.cpp:1:{len(source[: source.index('nope')].encode()) + 1}: \x1b[31merror: clang",
        f"a.cpp(1,{source.index('nope') + 1}): error C2065: msvc",
        "a.py:1:5: error: mypy",
    ]
    found = diagnostics("linux", lines, lambda _path: True, CompiledSources(tmp_path))
    assert [fact.location.range.start.character for fact in found["a.cpp"]] == [source.index("nope")] * 3
    assert found["a.py"][0].location.range.start.character == 4
