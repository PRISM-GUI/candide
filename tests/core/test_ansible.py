import pathlib

import pytest

from candide.core import ansible

LINES = ["tests/unit/test_api.py:9: in <module>", "E   ModuleNotFoundError: No module named 'ansible_collections.community.internal_test_tools'"]


def test_the_collection_that_the_tests_lack_is_told():
    assert ansible.lacking(LINES) == "community.internal_test_tools"
    assert ansible.lacking(["E   ModuleNotFoundError: No module named 'ansible_collections.ansible.utils.plugins'"]) == "ansible.utils"


def test_ansible_itself_comes_first():
    assert ansible.lacking([*LINES, "E   ModuleNotFoundError: No module named 'ansible'"]) == ""


@pytest.mark.parametrize("line", ["No module named 'ansible_collections'", "No module named 'ansible_collections.a'", "No module named 'ansible_collections.a;b.c'"])
def test_what_names_no_collection_is_none(line):
    assert ansible.lacking([line]) == ""


def test_only_one_that_the_project_names_is_installed(tmp_path):
    assert ansible.installing(tmp_path, None, "ansible.utils") == ""
    (tmp_path / "galaxy.yml").write_text("dependencies:\n  ansible.utils: '>=2.7'\n")
    assert ansible.installing(tmp_path, None, "ansible.utils") == "ansible-galaxy collection install ansible.utils"
    assert ansible.installing(tmp_path, None, "ansible.util") == ""


def test_the_projects_own_ansible_installs_it(tmp_path):
    folder = tmp_path / "my env" / "bin"
    folder.mkdir(parents=True)
    (folder / "ansible-galaxy").touch()
    (tmp_path / "requirements.yml").write_text("collections:\n  - community.crypto\n")
    assert ansible.installing(tmp_path, folder / "python", "community.crypto") == f"'{pathlib.Path(folder, 'ansible-galaxy')}' collection install community.crypto"
