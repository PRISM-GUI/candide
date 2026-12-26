import pytest

from candide.core import kept_results
from candide.core import notebook as nb
from candide.core.kept_results import KeptResults, KeptRun
from candide.core.script_cells import Piece


@pytest.fixture
def kept(tmp_path, monkeypatch):
    monkeypatch.setattr(kept_results, "beside", lambda project, suffix: tmp_path / f"kept{suffix}")
    return KeptResults(tmp_path)


def _run(name, said):
    cell = nb.new_cell(nb.empty(), "code", name)
    cell["outputs"] = [{"output_type": "stream", "name": "stdout", "text": said}]
    return KeptRun(Piece(name, 0, 3, f"# %% {name}"), cell)


def test_they_come_back(kept, tmp_path):
    runs = [_run("One", "1"), _run("Twô", "2")]
    kept.keep("a.py", runs)
    assert KeptResults(tmp_path).of("a.py") == (runs, True)
    assert kept.of("b.py") == ([], False)


def test_none_forgets_those_before(kept):
    kept.keep("a.py", [_run("One", "1")])
    kept.keep("a.py", [])
    assert kept.of("a.py") == ([], False)


def test_the_largest_are_left_out(kept, monkeypatch):
    monkeypatch.setattr(kept_results, "_MOST_BYTES", 2000)
    kept.keep("a.py", [_run("One", "1"), _run("Two", "2" * 3000), _run("Three", "3")])
    assert [run.piece.title for run in kept.of("a.py")[0]] == ["One", "Three"]


def test_only_the_last_scripts_are_kept(kept, monkeypatch, tmp_path):
    monkeypatch.setattr(kept_results, "_MOST_SCRIPTS", 2)
    for name in "abc":
        kept.keep(name, [_run("One", "1")])
    assert len(list((tmp_path / "kept.results").iterdir())) == 2


@pytest.mark.parametrize("text", ["{}", "[1]", '{"runs": [{"piece": {}, "cell": {}}], "shown": true}', "no"])
def test_a_file_that_is_not_one_gives_nothing(kept, tmp_path, text):
    kept.keep("a.py", [_run("One", "1")])
    next((tmp_path / "kept.results").iterdir()).write_text(text)
    assert kept.of("a.py") == ([], False)
