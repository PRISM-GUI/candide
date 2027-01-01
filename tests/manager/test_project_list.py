"""The projects a user put in the manager's list, and who a message is for."""

import pytest

from candide.manager.project_list import ProjectList, addressed


@pytest.fixture
def listed(tmp_path):
    projects = ProjectList(tmp_path / "state" / "projects.json")

    def add(*paths, agent="fake"):
        for path in paths:
            (tmp_path / path).mkdir(parents=True, exist_ok=True)
            projects.add(tmp_path / path, agent)
        return [project.name for project in projects.projects()]

    return projects, add


def test_a_project_is_listed_once_with_its_last_agent(listed, tmp_path):
    projects, add = listed
    assert add("prism", "candide") == ["prism", "candide"]
    assert add("prism", agent="other") == ["prism", "candide"]
    assert [project.agent for project in projects.projects()] == ["other", "fake"]
    projects.remove(tmp_path / "prism")
    assert [project.folder for project in projects.projects()] == [tmp_path / "candide"]


def test_two_folders_of_one_name_have_two_names(listed):
    _projects, add = listed
    assert add("work/plots", "home/Plots", "other") == ["plots", "home-Plots", "other"]
    assert add("a/x/lib", "b/x/lib", "c/x/lib")[3:] == ["lib", "x-lib", "x-lib-2"]


def test_a_name_stays_when_others_come_and_go(listed, tmp_path):
    """What is typed with it would go to another project."""
    projects, add = listed
    add("a/lib", "b/lib", "c/b/lib")
    projects.remove(tmp_path / "a/lib")
    projects.remove(tmp_path / "b/lib")
    assert add("d/lib") == ["b-lib-2", "lib"]
    assert [each.name for each in ProjectList(projects.file).projects()] == ["b-lib-2", "lib"]


def test_a_name_has_no_space(listed):
    _projects, add = listed
    assert add("my  project") == ["my-project"]


def test_a_given_name_never_meets_another(listed):
    """`b-lib` is a folder's own name, and what the second `lib` would be called."""
    _projects, add = listed
    names = add("b-lib", "a/lib", "b/lib")
    assert len({name.casefold() for name in names}) == 3


def test_the_files_come_back(listed, tmp_path):
    projects, add = listed
    add("prism", "candide")
    assert ProjectList(projects.file).projects() == projects.projects()


@pytest.mark.parametrize("text", ["", "{", "[]", '{"projects": 3}', '[{"folder": 3}]'])
def test_a_broken_file_is_an_empty_list(tmp_path, text):
    file = tmp_path / "projects.json"
    file.write_text(text)
    assert ProjectList(file).projects() == []


@pytest.mark.parametrize(("text", "expected"), [
    ("@candide do it", ("candide", "do it")),
    ("  @Candide, also\nthis", ("candide", "also\nthis")),
    ("@candide: go", ("candide", "go")),
    ("@candide", ("candide", "")),
    ("do it @candide", ("", "do it @candide")),
    ("@v2.0 go", ("v2.0", "go")),
    ("plain", ("", "plain")),
])
def test_who_a_message_is_for(text, expected):
    assert addressed(text, ["prism", "candide", "v2.0"]) == expected


def test_an_accent_is_one_letter_or_two():
    assert addressed("@caf\u00e9 go", ["cafe\u0301"]) == ("cafe\u0301", "go")


def test_an_unknown_name_is_said():
    with pytest.raises(ValueError, match="@candid"):
        addressed("@candid go", ["candide"])


def test_no_project_is_called_the_manager(listed):
    _projects, add = listed
    assert add("a/Manager") == ["a-Manager"]


def test_a_list_that_cannot_be_read_is_kept_aside_before_another_is_written(tmp_path):
    file = tmp_path / "projects.json"
    file.write_text("[{broken")
    listed = ProjectList(file)
    assert str(file) in listed.trouble and not ProjectList(tmp_path / "none.json").trouble
    listed.add(tmp_path, "claude")
    assert (tmp_path / "projects.unread.json").read_text() == "[{broken" and len(ProjectList(file).projects()) == 1
