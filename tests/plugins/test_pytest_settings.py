"""What a project says to pytest, and what pytest is told when it says nothing."""

import pytest

from candide.plugins.pytest_settings import django_env, named_as_tests, python_files_option

TEST = "class PollTests(TestCase):\n    def test_x(self): pass\n"
MANAGE = "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.settings')\n"


@pytest.fixture(autouse=True)
def nothing_of_the_user(monkeypatch):
    monkeypatch.delenv("DJANGO_SETTINGS_MODULE", raising=False)


def _made(root, texts):
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return list(texts)


@pytest.mark.parametrize(("texts", "named"), [
    ({"polls/tests.py": TEST}, "polls/tests.py"),
    ({"tests.py": TEST}, "demo/tests.py"),
    ({"my app/tests.py": TEST, "b/unit_tests.py": "def test_y(): pass\n"}, "'my app/tests.py' b/unit_tests.py"),
    ({"polls/tests.py": TEST, "scripts/tests.py": "import sys\nsys.exit(main())\n"}, "polls/tests.py"),
    ({"scripts/tests.py": "import sys\nsys.exit(main())\n"}, None),
    ({"test_a.py": TEST}, None),
    ({"subprojects/lib/tests.py": TEST}, None),
    ({"tests.py": TEST, "pytest.ini": "[pytest]\npython_files = check_*.py\n"}, None),
    ({"tests.py": TEST, "pytest.ini": "[pytest]\n"}, "demo/tests.py"),
    ({"tests.py": TEST, "pytest.ini": "python_files = check_*.py\n"}, "demo/tests.py"),
    ({"backend/pyproject.toml": "[project]\nname = 'b'\n", "backend/tests.py": TEST, "pytest.ini": "[pytest]\npython_files = check_*.py\n"}, None),
], ids=["application", "top", "space", "script beside", "script", "usual", "library", "said", "empty section", "no section", "said above"])
def test_the_files_of_tests_that_pytest_does_not_look_for_are_named(tmp_path, texts, named):
    root = tmp_path / "demo"
    option = python_files_option(root, _made(root, texts))
    assert option == ([] if named is None else ["-o", f"python_files=test_*.py *_test.py {named}"])


def test_many_files_of_tests_are_named_by_a_pattern(tmp_path):
    assert python_files_option(tmp_path, _made(tmp_path, {f"a{at}/tests.py": TEST for at in range(60)})) == ["-o", "python_files=test_*.py *_test.py tests.py '*_tests.py'"]


def test_what_a_file_of_tests_is_called(tmp_path):
    named = named_as_tests(tmp_path)
    assert [path for path in ("a/tests.py", "test_a.py", "a_test.py", "tests.txt", "contests.py", "conftest.py") if named(path)] == ["a/tests.py", "test_a.py", "a_test.py"]


@pytest.mark.parametrize(("texts", "module"), [
    ({"manage.py": MANAGE}, "mysite.settings"),
    ({"backend/manage.py": MANAGE, "pyproject.toml": "[project]\nname = 'b'\n"}, "mysite.settings"),
    ({"a/manage.py": MANAGE, "b/manage.py": MANAGE.replace("mysite", "other")}, None),
    ({"manage.py": "import argparse\n"}, None),
    ({"manage.py": MANAGE, "pytest.ini": "[pytest]\nDJANGO_SETTINGS_MODULE = mysite.test\n"}, None),
    ({"manage.py": MANAGE, "pytest.ini": "[pytest]\nDJANGO_SETTINGS_MODULE = a\n", "backend/pyproject.toml": "[project]\nname = 'b'\n"}, None),
    ({"manage.py": MANAGE, "conftest.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.test')\n"}, None),
    ({"manage.py": MANAGE, "tests/conftest.py": "from django.conf import settings\nsettings.configure(DEBUG=True)\n"}, None),
    ({"manage.py": MANAGE, "conftest.py": "import pytest\n"}, "mysite.settings"),
], ids=["top", "below", "two", "another", "said", "said above", "conftest", "configured", "other conftest"])
def test_where_the_settings_of_django_are(tmp_path, texts, module):
    assert django_env(tmp_path, _made(tmp_path, texts)) == ({} if module is None else {"DJANGO_SETTINGS_MODULE": module})
