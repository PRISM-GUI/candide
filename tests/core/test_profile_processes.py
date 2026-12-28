import pathlib

from candide.core import profile_processes
from candide.core.profile_processes import with_processes

BEGIN = "<module> (<string>:1);main (/py/multiprocessing/forkserver.py:9);BaseProcess._bootstrap (/py/multiprocessing/process.py:290)"


def test_what_the_processes_did_is_under_one_name_without_how_they_start(tmp_path):
    (tmp_path / "7-1.folded").write_text(f"MainThread;{BEGIN};work (/a.py:3) 200\nfeeder;put (/a.py:9) 5\n")
    (tmp_path / "8-1.folded").write_text("MainThread;<module> (/b.py:1);work (/a.py:3) 100\n")
    text, said = with_processes("MainThread;<module> (/a.py:1) 50\n", tmp_path)
    assert text.splitlines() == [
        "MainThread;<module> (/a.py:1) 50",
        "2 processes it started;work (/a.py:3) 200",
        "feeder, in 2 processes it started;put (/a.py:9) 5",
        "2 processes it started;<module> (/b.py:1);work (/a.py:3) 100",
    ]
    assert said == "with 2 processes it started, whose times add up"


def test_the_helpers_of_multiprocessing_do_not_count(tmp_path):
    (tmp_path / "7-1.folded").write_text("MainThread;<module> (<string>:1) 3\nMainThread;<module> (<string>:1);main (/py/multiprocessing/resource_tracker.py:180) 900\n")
    (tmp_path / "8-1.folded.new").write_text("MainThread;half 1\n")
    assert with_processes("MainThread;a 1\n", tmp_path) == ("MainThread;a 1\n", "")


def test_those_that_are_too_many_or_are_links_are_said(tmp_path, monkeypatch):
    monkeypatch.setattr(profile_processes, "_MOST", 2)
    (tmp_path / "secret").write_text("MainThread;secret (/s.py:1) 1\n" * 9)
    (tmp_path / "1-1.folded").symlink_to(tmp_path / "secret")
    for process in (2, 3):
        (tmp_path / f"{process}-1.folded").write_text("MainThread;" + "work (/a.py:3) 1\n" * 1 + "x" * 200 * process)
    text, said = with_processes("MainThread;a 1", tmp_path)
    assert "secret" not in text and said.endswith("; 1 processes more are not counted")


def test_a_file_that_goes_before_it_is_read_does_not_take_the_others_with_it(tmp_path, monkeypatch):
    (tmp_path / "7-1.folded").write_text("MainThread;work (/a.py:3) 200\n")
    (tmp_path / "8-1.folded").write_text("MainThread;gone (/b.py:1) 100\n")
    lstat = pathlib.Path.lstat

    def sized(self, *args, **keywords):
        if self.name == "8-1.folded":
            raise FileNotFoundError(self)
        return lstat(self, *args, **keywords)

    monkeypatch.setattr(pathlib.Path, "lstat", sized)
    text, _said = with_processes("MainThread;a 1", tmp_path)
    assert "work (/a.py:3) 200" in text
