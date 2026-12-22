"""coverage.py's report as facts, and which lines an editor shows."""

import json
from dataclasses import replace

from candide.plugins.coverage_model import counts, coverage_facts, for_history, from_coverage_py, lines_in, total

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
