"""The settings module of a Django project, read from its manage.py: pure."""

from candide.core.django_project import settings_of

MANAGE = """#!/usr/bin/env python
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
"""


def test_the_module_that_manage_py_names():
    assert settings_of(MANAGE) == "mysite.settings"


def test_one_or_two_quotes_and_a_call_over_several_lines():
    assert settings_of("os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'app.settings.dev')") == "app.settings.dev"
    assert settings_of('os.environ.setdefault( "DJANGO_SETTINGS_MODULE" ,  "app.settings" )') == "app.settings"
    assert settings_of('os.environ.setdefault(\n    "DJANGO_SETTINGS_MODULE",\n    "mysite.settings",\n)\n') == "mysite.settings"


def test_a_line_that_is_a_comment_says_nothing():
    assert settings_of("# os.environ['DJANGO_SETTINGS_MODULE'] = 'old.settings'\n" + MANAGE) == "mysite.settings"


def test_a_manage_py_that_sets_the_variable_itself():
    assert settings_of("import os\n\nos.environ['DJANGO_SETTINGS_MODULE'] = 'mysite.settings'\n") == "mysite.settings"


def test_nothing_when_it_names_none():
    assert settings_of("") == ""
    assert settings_of("import os\n\nos.environ['DJANGO_SETTINGS_MODULE'] = name\n") == ""
    assert settings_of("os.environ.setdefault('DJANGO_SETTINGS_MODULE')\n") == ""


def test_nothing_when_it_names_something_python_cannot_import():
    for said in ("a/b", "a-b", "a..b", "", "2a.settings", "a.", ".a", "a settings", "my site.settings"):
        assert settings_of(f"os.environ.setdefault('DJANGO_SETTINGS_MODULE', {said!r})") == ""


def test_the_first_one_python_can_import_is_taken():
    text = "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'not a module')\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.settings')\n"
    assert settings_of(text) == "mysite.settings"
