"""Projects that keep others inside of them, on real repositories."""

import pytest

from candide.plugins.git import Git
from candide.plugins.git_submodules import GitSubmodules, Submodules
from git_help import commit, git, made


@pytest.fixture
def library(tmp_path, monkeypatch):
    settings = tmp_path / "gitconfig"
    settings.write_text('[protocol "file"]\n\tallow = always\n[user]\n\tname = T\n\temail = t@example.com\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    return made(tmp_path / "library", lib_h="int one;\n")


@pytest.fixture
def cloned(tmp_path, library):
    """As `git clone` leaves it: the folders of the submodules are there, and empty."""
    origin = made(tmp_path / "origin", a_c="int a;\n")
    git(origin, "submodule", "add", library.as_uri(), "third party/lib")
    commit(origin, "a library")
    git(tmp_path, "clone", origin.as_uri(), "cloned")
    return tmp_path / "cloned"


def _of(root):
    return GitSubmodules(Git(root))


def test_a_project_without_any(library):
    assert _of(library).now() == Submodules()


def test_a_clone_lacks_them_until_they_are_fetched(cloned):
    of = _of(cloned)
    assert of.now() == Submodules(missing=("third party/lib",))
    assert of.update(["third party/lib"]) == (True, "The submodule third party/lib is as the project asks")
    assert (cloned / "third party/lib/lib.h").read_text() == "int one;\n"
    assert of.now() == Submodules()


def test_from_a_folder_of_the_repository(cloned):
    (cloned / "sub").mkdir()
    of = _of(cloned / "sub")
    assert of.now().missing == ("third party/lib",)
    assert of.update(["third party/lib"])[0] and of.now() == Submodules()


@pytest.mark.parametrize("setting", (("submodule.third party/lib.update", "none"), ("submodule.third party/lib.active", "false")))
def test_one_the_user_does_not_want_is_not_missing(cloned, setting):
    git(cloned, "config", *setting)
    assert _of(cloned).now() == Submodules()


def test_after_a_pull_one_is_left_behind(cloned, library, tmp_path):
    of = _of(cloned)
    of.update(["third party/lib"])
    commit(library, "second", lib_h="int two;\n")
    git(tmp_path / "origin/third party/lib", "pull")
    commit(tmp_path / "origin", "the library's new version")
    git(cloned, "pull")
    assert of.now() == Submodules(behind=("third party/lib",))
    assert of.update(["third party/lib"])[0] and of.now() == Submodules()
    assert (cloned / "third party/lib/lib.h").read_text() == "int two;\n"


def test_the_users_own_work_in_one_is_not_behind(cloned):
    of = _of(cloned)
    of.update(["third party/lib"])
    commit(cloned / "third party/lib", "mine, on no branch", lib_h="int mine;\n")
    assert of.now() == Submodules()
    git(cloned / "third party/lib", "checkout", "-q", "-b", "work", "HEAD~1")
    assert of.now() == Submodules()


def test_what_went_wrong_is_said(cloned, library):
    library.rename(library.with_name("gone"))
    ok, said = _of(cloned).update(["third party/lib"])
    assert not ok and "library" in said and "\n" not in said
