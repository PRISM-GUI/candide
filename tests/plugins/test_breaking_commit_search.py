"""The plugin that finds the commit that broke a test, on a real repository and a real pytest."""

import os
import pathlib
import sys
import threading
import time

import pytest

import git_help
from conftest import write_program
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import breaking_commit, breaking_pytest
from candide.plugins.run import Program

THING = "def value():\n    return {value}\n"
TEST = "from thing import value\n\n\ndef test_value():\n    assert value() == 1\n"
NAME = "test_thing.py::test_value"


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


def _committed(top: pathlib.Path, folder: pathlib.Path, values, trust: bool = True) -> pathlib.Path:
    """A repository at `top` whose commits give `value()` each of `values`, oldest first, with the test in each of
    them. `folder`, the project, is returned."""
    (folder / "thing.py").parent.mkdir(parents=True, exist_ok=True)
    git_help.git(top, "init", "-b", "main")
    git_help.configured(top)
    for value in values:
        (folder / "thing.py").write_text(THING.format(value=value), encoding="utf-8")
        (folder / "test_thing.py").write_text(TEST, encoding="utf-8")
        git_help.git(top, "add", "-A")
        git_help.git(top, "commit", "--allow-empty", "-m", f"return {value}")
    if trust:
        Trust().trust(folder)
    return folder


def _state(folder: pathlib.Path) -> dict:
    """What the user's folder is: its entries, its `thing.py`, HEAD and its status."""
    return {
        "entries": sorted(path.name for path in folder.iterdir()),
        "thing": (folder / "thing.py").read_text(encoding="utf-8"),
        "head": git_help.git(folder, "rev-parse", "HEAD"),
        "status": git_help.git(folder, "status", "--porcelain"),
    }


def test_the_commit_that_broke_the_test_is_found_and_the_folder_is_left_alone(opened, tmp_path):
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 1, 2, 3, 4))
    (root / "notes.txt").write_text("not committed\n", encoding="utf-8")
    core = opened(root)
    before = _state(root)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    name, found = core.breaking.found
    assert name == NAME and answer == found.said
    assert [commit.subject for commit in found.broke] == ["return 2"]
    assert found.passes.subject == "return 1"
    assert answer == f"{found.broke[0].sha[:8]} of {found.broke[0].date} broke it: return 2"
    assert found.tried >= 3
    assert (root / "notes.txt").read_text(encoding="utf-8") == "not committed\n"
    assert _state(root) == before


def test_a_test_written_after_the_bug_finds_it(opened, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    for value in (1, 1, 2, 3):
        (root / "thing.py").write_text(THING.format(value=value), encoding="utf-8")
        git_help.git(root, "add", "-A")
        git_help.git(root, "commit", "--allow-empty", "-m", f"return {value}")
    (root / "test_thing.py").write_text(TEST, encoding="utf-8")  # written now, in no commit
    Trust().trust(root)
    core = opened(root)

    core.commands.run("tests.find_breaking_commit", name=NAME)

    assert [commit.subject for commit in core.breaking.found[1].broke] == ["return 2"]


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs a right there")
def test_an_older_commit_whose_test_is_a_link_writes_nothing_outside_the_copy(opened, tmp_path):
    (tmp_path / "kept.py").write_text("kept")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "test_thing.py").symlink_to(tmp_path / "kept.py")
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    git_help.git(root, "add", "-A")
    git_help.git(root, "commit", "-m", "a link")
    (root / "test_thing.py").unlink()
    core = opened(_committed(root, root, (2, 3)))
    assert core.commands.run("tests.find_breaking_commit", name=NAME).startswith("It fails on the 2 commits that could run it, back to ")
    assert (tmp_path / "kept.py").read_text() == "kept"


def test_a_bug_that_is_not_committed_is_said_so(opened, tmp_path):
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 1, 1))
    (root / "thing.py").write_text(THING.format(value=2), encoding="utf-8")
    core = opened(root)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer == "It passes in a copy of the last commit: what breaks it is not committed yet"
    assert core.breaking.found[1].broke == ()


def test_a_project_in_a_folder_of_its_repository_is_tried_there(opened, tmp_path):
    folder = _committed(tmp_path / "repo", tmp_path / "repo" / "sub", (1, 1, 2, 3))
    core = opened(folder)

    answer = core.commands.run("tests.find_breaking_commit", name=NAME)

    assert answer.endswith("broke it: return 2") and [commit.subject for commit in core.breaking.found[1].broke] == ["return 2"]


def test_nothing_runs_the_older_commits_of_a_folder_that_is_not_trusted(opened, tmp_path):
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 2), trust=False)
    core = opened(root)

    assert core.commands.run("tests.find_breaking_commit", name=NAME) == "Trying older commits runs their code: trust the folder first"
    assert core.breaking.found is None


def test_a_folder_without_a_repository_has_no_history(opened, tmp_path):
    (tmp_path / "thing.py").write_text(THING.format(value=1), encoding="utf-8")
    (tmp_path / "test_thing.py").write_text(TEST, encoding="utf-8")
    Trust().trust(tmp_path)
    core = opened(tmp_path)

    assert core.commands.run("tests.find_breaking_commit", name=NAME) == "There is no history to look in"
    assert core.breaking.found is None


def test_a_file_that_is_no_test_of_the_project_is_said(opened, tmp_path):
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 2))
    core = opened(root)

    assert core.commands.run("tests.find_breaking_commit", name="nowhere.py::test_x") == "nowhere.py::test_x is no test of the project"
    with pytest.raises(ValueError):
        core.commands.run("tests.find_breaking_commit", name="--pdb")


def _commit(root: pathlib.Path, files: dict[str, str], message: str) -> None:
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git_help.git(root, "add", "-A")
    git_help.git(root, "commit", "--allow-empty", "-m", message)


def _repository(root: pathlib.Path) -> pathlib.Path:
    root.mkdir()
    git_help.git(root, "init", "-b", "main")
    git_help.configured(root)
    Trust().trust(root)
    return root


def _broke(core) -> list[str]:
    return [commit.subject for commit in core.breaking.found[1].broke]


def test_an_older_commit_does_not_find_a_module_only_today_has(opened, tmp_path):
    """As an editable install does it, a path of the project is among Python's own: there it is the copy's."""
    root = _repository(tmp_path / "repo")
    _commit(root, {"lib/thing.py": THING.format(value=1), "test_thing.py": TEST}, "good")
    _commit(root, {"lib/thing.py": "from more import value\n", "lib/more.py": THING.format(value=2)}, "bad, in a new module")
    _commit(root, {"note.txt": "x"}, "nothing")
    where = tmp_path / "installed"
    where.mkdir()
    (where / "sitecustomize.py").write_text(f"import sys\nsys.path.append({str(root / 'lib')!r})\n", encoding="utf-8")
    core = opened(root)
    program = write_program(
        tmp_path,
        "python",
        "import os, subprocess, sys\n"
        f"path = os.pathsep.join([{str(where)!r}, os.environ.get('PYTHONPATH', '')])\n"
        "os.environ['PYTHONPATH'] = path\n"
        "sys.exit(subprocess.call([sys.executable, *sys.argv[1:]]))\n",  # not execv: on Windows that ends at once
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(breaking_pytest, "project_python", lambda _root: program)
        core.commands.run("tests.find_breaking_commit", name=NAME)
    assert _broke(core) == ["bad, in a new module"]


def test_a_fixture_an_older_commit_does_not_have_is_no_failure(opened, tmp_path):
    root = _repository(tmp_path / "repo")
    _commit(root, {"thing.py": THING.format(value=1), "note.txt": "x"}, "no fixture yet")
    _commit(root, {"conftest.py": "import pytest\n\n@pytest.fixture\ndef one():\n    return 1\n"}, "the fixture")
    _commit(root, {"thing.py": THING.format(value=2), "test_thing.py": "from thing import value\n\n\ndef test_value(one):\n    assert value() == one\n"}, "bad")
    core = opened(root)
    core.commands.run("tests.find_breaking_commit", name=NAME)
    assert _broke(core) == ["bad"] and core.breaking.found[1].tried == 2


@pytest.mark.parametrize(
    "code, last, answer",
    [
        (0, "1 passed in 0.01s", True),
        (0, "1 skipped in 0.01s", None),
        (1, "1 failed in 0.02s", False),
        (1, "1 failed, 2 passed, 1 warning in 0.02s", False),
        (1, "1 error in 0.02s", None),
        (1, "1 passed in 0.02s", True),  # and a coverage that is too low
        (1, "no test said it failed", None),
        (2, "1 error in 0.02s", None),
        (-1, "1 passed in 0.02s", None),
    ],
)
def test_what_pytest_said_is_more_than_its_exit_code(code, last, answer):
    assert breaking_pytest._answer(code, ["E  1 failed in 0.1s of another", last, ""]) is answer


def test_the_settings_of_django_are_given_to_the_older_commits_too(opened, tmp_path, monkeypatch):
    monkeypatch.delenv("DJANGO_SETTINGS_MODULE", raising=False)
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 2))
    test = "import os\nfrom thing import value\n\n\ndef test_value():\n    assert (value(), os.environ['DJANGO_SETTINGS_MODULE']) == (1, 'mysite.settings')\n"
    (root / "test_thing.py").write_text(test)
    (root / "manage.py").write_text("import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.settings')\n")
    core = opened(root)
    core.commands.run("tests.find_breaking_commit", name=NAME)
    assert [commit.subject for commit in core.breaking.found[1].broke] == ["return 2"]


def test_stop_ends_the_search_between_two_runs_too(opened, tmp_path):
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 1, 1, 2, 3))
    core = opened(root)
    asked = []

    real = core.breaking._try

    def stopped_first(*args):
        asked.append(1)
        assert core.commands.run("tests.stop") == "stopped"
        return real(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(core.breaking, "_try", stopped_first)
        assert core.commands.run("tests.find_breaking_commit", name=NAME) == "Stopped"
    assert len(asked) == 1 and core.breaking.found is None
    assert core.commands.run("tests.stop") == "Nothing is running"
    assert core.commands.run("tests.find_breaking_commit", name=NAME).endswith("broke it: return 2")


def test_a_test_that_does_not_end_is_stopped_and_a_second_search_is_refused(opened, tmp_path, monkeypatch):
    root = _repository(tmp_path / "repo")
    _commit(root, {"test_thing.py": "import time\n\n\ndef test_value():\n    time.sleep(100)\n"}, "it hangs")
    core, answers = opened(root), []
    search = threading.Thread(target=lambda: answers.append(core.commands.run("tests.find_breaking_commit", name=NAME)))
    search.start()
    end = time.monotonic() + 30
    while core.breaking._running is None and time.monotonic() < end:
        time.sleep(0.01)
    assert core.commands.run("tests.find_breaking_commit", name=NAME) == breaking_commit._BUSY
    core.commands.run("tests.stop")
    search.join(20)
    assert answers == ["Stopped"]
    monkeypatch.setattr(breaking_pytest, "LONGEST_RUN", 1.0)
    assert core.commands.run("tests.find_breaking_commit", name=NAME).startswith("It could not run in a copy of the last commit")


def test_the_user_program_goes_on_while_it_looks(opened, tmp_path):
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 2, 3))
    core, ended = opened(root), []
    long = Program([sys.executable, "-c", "import time; time.sleep(60)"], root, {})
    program = threading.Thread(target=lambda: ended.append(core.programs.run(long)))
    program.start()
    core.commands.run("tests.find_breaking_commit", name=NAME)
    assert _broke(core) == ["return 2"] and program.is_alive()
    core.commands.run("run.stop")
    program.join(20)
    assert ended[0].cancelled


def test_a_git_folder_named_by_the_environment_is_not_touched(opened, tmp_path, monkeypatch):
    """Candide may be started from a hook of git, which names the repository for every git it starts."""
    root = _committed(tmp_path / "repo", tmp_path / "repo", (1, 1, 2, 3))
    core = opened(root)
    before = _state(root), git_help.git(root, "symbolic-ref", "HEAD")
    with monkeypatch.context() as patch:
        patch.setenv("GIT_DIR", str(root / ".git"))
        patch.setenv("GIT_INDEX_FILE", str(root / ".git" / "index"))
        core.commands.run("tests.find_breaking_commit", name=NAME)
    assert _broke(core) == ["return 2"]
    assert (_state(root), git_help.git(root, "symbolic-ref", "HEAD")) == before


def test_a_subject_cannot_name_another_commit(opened, tmp_path):
    """Python ends a line at characters that a commit's subject may hold."""
    root = _repository(tmp_path / "repo")
    _commit(root, {"thing.py": THING.format(value=1), "test_thing.py": TEST}, "good\u2028--orphan=x\x0bmain")
    _commit(root, {"thing.py": THING.format(value=2)}, "bad\u2028-f")
    core = opened(root)
    assert [commit.subject for commit in core.breaking._commits()] == ["bad\u2028-f", "good\u2028--orphan=x\x0bmain"]
    core.commands.run("tests.find_breaking_commit", name=NAME)
    assert _broke(core) == ["bad\u2028-f"] and core.breaking.found[1].tried == 2


def test_commits_are_built_on_the_disk_and_what_a_killed_search_left_goes(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_CACHE_DIR", str(tmp_path))
    old, running = tmp_path / "commits/candide-commits-old", tmp_path / "commits/candide-commits-running"
    for folder in (old, running):
        (folder / "copy").mkdir(parents=True)
    os.utime(old, (0, 0))
    assert breaking_commit._place() == tmp_path / "commits"
    assert running.is_dir() and not old.exists()
