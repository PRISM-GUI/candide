"""coverage.py's report as facts, and which lines an editor shows."""

import json
from dataclasses import replace

from candide.plugins.coverage_model import (
    counted, counts, coverage_facts, for_history, from_coverage_py, from_go, from_lcov, lines_in, only_code, together, total,
)

TEXT = "a = 1\nb = 2\nc = 3\nd = 4\n"


def _facts(tmp_path, files):
    report = {"files": {name: {"executed_lines": ran, "missing_lines": missed} for name, (ran, missed) in files.items()}}
    lines = from_coverage_py(json.dumps(report))
    return coverage_facts(lines, tmp_path, lambda path: None if path == "changed.py" else TEXT, "here")


def test_lines_count_from_zero_and_only_the_projects_known_files(tmp_path):
    files = {"a.py": ([1, 2, 3], [4]), "empty.py": ([], []), "changed.py": ([1], []), "../out.py": ([1], [])}
    (fact,) = _facts(tmp_path, files)
    assert (fact.location.path, fact.value) == ("a.py", 75)
    assert lines_in([fact], TEXT) == ([0, 1, 2], [3])
    assert for_history(fact).data == {"covered": 3, "missed": 1}


def test_another_text_or_odd_data_shows_no_line(tmp_path):
    (fact,) = _facts(tmp_path, {"a.py": ([1], [2])})
    assert lines_in([fact], TEXT + "e = 5\n") is None
    assert lines_in([replace(fact, data={**fact.data, "missed": [-1]})], TEXT) is None
    assert lines_in([replace(fact, data=None)], TEXT) is None
    assert lines_in([], TEXT) == ([], [])


def test_the_total_is_over_lines_not_files(tmp_path):
    assert total(_facts(tmp_path, {"a.py": ([1, 2, 3], []), "b.py": ([], [4])})) == 75
    assert total([]) is None and from_coverage_py("not json") == {}


def test_the_counts_of_a_file(tmp_path):
    (fact,) = _facts(tmp_path, {"a.py": ([1, 2, 3], [4])})
    assert counts([fact]) == (3, 1)
    assert counts([]) is None and counts([replace(fact, data={"covered": "junk", "missed": []})]) is None
    assert counts([replace(fact, data=["junk"])]) is None


def test_what_lcov_says():
    report = "TN:\nSF:a.js\nDA:1,2\nDA:2,0\nDA:3,0\nend_of_record\nSF:b.js\nDA:0,1\nDA:x\nDA:9,-1,hash\nend_of_record\nSF:a.js\nDA:3,1\n"
    assert from_lcov(report) == {"a.js": ([1, 3], [2]), "b.js": ([], [9])}
    assert from_lcov("DA:1,1\nnonsense") == {}


def test_a_line_that_one_of_several_runs_ran_is_run():
    assert together([{"a": ([1], [2, 3])}, {"a": ([2], [1, 3]), "b": ([], [1])}]) == {"a": ([1, 2], [3]), "b": ([], [1])} and together([]) == {}


GO = "package p\n\nfunc F(a int) int {\n\tif a > 0 { return 1 }\n\n\t// not\n\treturn 2\n}\n"


def test_the_blocks_go_counts_are_lines():
    blocks = ["mode: set", "e.com/p/a.go:3.19,4.11 1 1", "e.com/p/a.go:4.11,4.23 1 0", "e.com/p/a.go:7.2,7.10 1 0", "e.com/p/a.go:7.2,7.10 1 1", "e.com/p/b.go:7.2,900000000.10 1 0"]
    lines = from_go("\n".join(blocks), {"e.com/p/a.go": GO}.get)
    assert lines == {"e.com/p/a.go": ([4, 7], []), "e.com/p/b.go": ([], [])}  # line 3 opens the function, and runs nothing


def test_only_the_lines_with_code_of_one_that_counts_them_all():
    text = "f(1);\n\n// no\n/* no\n * no */\n}\nend;"
    assert only_code({"a.js": ([1, 2, 3, 4, 5], [6, 7, 8])}, lambda _path: text) == {"a.js": ([1], [7])}


def test_a_run_says_how_much_ran(tmp_path):
    assert counted(_facts(tmp_path, {"a.py": ([1], [2, 3])})).said == "33 % of the lines run"
    assert counted([], "no coverage: why").said == "no coverage: why" and counted([]).said.startswith("no coverage")
