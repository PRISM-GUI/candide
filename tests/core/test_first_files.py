import os
from contextlib import contextmanager

import pytest

from candide.core.first_files import first_files
from candide.core.new_project import generate
from candide.core.templates import own_templates


class _Vanished:
    """An entry that goes between the scan and the question of what it is."""

    name = "gone.c"

    def is_file(self):
        raise OSError("gone")

    def is_dir(self):
        raise OSError("gone")


def test_a_file_that_goes_during_the_scan_is_no_place_to_begin(tmp_path, monkeypatch):
    root = _project(tmp_path, "README.md", "src/main.c")
    real = os.scandir

    @contextmanager
    def scanning(folder):
        with real(folder) as entries:
            yield [*entries, _Vanished()]

    monkeypatch.setattr(os, "scandir", scanning)
    assert first_files(root) == ["README.md", "src/main.c"]


def _project(root, *paths):
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("x")
    return root


def test_the_readme_then_where_the_program_starts_then_the_rest(tmp_path):
    root = _project(tmp_path, "README.md", "LICENSE", "meson.build", "src/lift.cpp", "src/main.cpp", "tests/test_lift.cpp")
    assert first_files(root) == ["README.md", "src/main.cpp", "src/lift.cpp"]


def test_a_python_package_and_its_empty_init(tmp_path):
    root = _project(tmp_path, "README.rst", "setup.py", "conftest.py", "src/lift/core.py", "src/lift/__main__.py")
    (root / "src/lift/__init__.py").touch()
    assert first_files(root) == ["README.rst", "src/lift/__main__.py", "src/lift/core.py"]


def test_settings_and_tests_written_as_code_are_no_place_to_begin(tmp_path):
    assert first_files(_project(tmp_path, "vite.config.ts", "app.test.ts", "test_app.py", "app.ts")) == ["app.ts"]


def test_of_a_folder_full_of_files_only_the_start_is_named(tmp_path):
    root = _project(tmp_path, *(f"src/part{n}.c" for n in range(30)), "src/main.c")
    assert first_files(root) == ["src/main.c"]


def test_a_folder_with_nothing_to_begin_with_or_gone(tmp_path):
    assert first_files(_project(tmp_path, "notes.txt")) == [] == first_files(tmp_path / "gone")


@pytest.mark.parametrize("template", own_templates(), ids=lambda template: template.title)
def test_each_template_has_a_readme_and_code_to_begin_with(template, tmp_path):
    generate(template, tmp_path / "made", {})
    readme, *code = first_files(tmp_path / "made")
    assert readme.startswith("README") and code
