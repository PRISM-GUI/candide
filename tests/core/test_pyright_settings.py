"""What a project that sets up pyright asks of the checker, and what of basedpyright's own goes beyond it."""

import pytest

from candide.core.pyright_settings import pyright_settings, sets_its_own_stubs


def _of(root, text, name="pyproject.toml"):
    (root / name).write_text(text)
    return pyright_settings(root)


def test_the_rules_pyright_leaves_off_are_left_out_but_for_those_the_project_names(tmp_path):
    said = _of(tmp_path, "[tool.pyright]\nreportPrivateUsage = true\nreportUnusedImport = 'error'\n")
    assert {"reportAny", "reportUnknownMemberType"} <= said.left_out("x = 1\n")
    assert said.left_out("").isdisjoint({"reportPrivateUsage", "reportCallIssue", ""})
    assert said.only_hints("reportUnusedVariable") and not said.only_hints("reportUnusedImport")
    assert not said.left_out('"""Doc."""\n# pyright: strict\n')


@pytest.mark.parametrize(("name", "text"), [
    ("pyproject.toml", "[tool.pyright]\ntypeCheckingMode = 'strict'\n"),
    ("pyproject.toml", "[tool.pyright]\nstrict = ['src']\n"),
    ("pyproject.toml", "[tool.pyright]\ninclude = ['a']\n[tool.basedpyright]\nreportAny = false\n"),
    ("pyproject.toml", "[tool]\npyright = 3\n"),
    ("pyproject.toml", "[tool.pyright\n"),
    ("pyrightconfig.json", '{"typeCheckingMode": "basic"}'),
    ("pyrightconfig.json", "[1]"),
])
def test_nothing_is_left_out_where_the_project_says_how_strict_it_is(tmp_path, name, text):
    assert _of(tmp_path, text, name) is None


def test_a_file_of_settings_may_have_comments(tmp_path):
    said = _of(tmp_path, '{\n  // the package "x"\n  "include": ["a//b", "src",], /* more */\n  "reportAny": true,\n}\n/* "', "pyrightconfig.json")
    assert said.files == ("a//b", "src") and "reportAny" in said.rules


@pytest.mark.parametrize(("pattern", "path", "looks"), [
    ("src", "src/a/b.py", True), ("./src/", "src/a.py", True), ("src", "srcs/a.py", False), ("tests/a.py", "tests/a.py", True), (".", "a.py", True),
    ("**/tests", "tests/a.py", True), ("**/tests", "x/tests/a.py", True), ("*/lib", "x/lib/a.py", True), ("src", "a.py", False),
])
def test_the_files_pyright_looks_at(tmp_path, pattern, path, looks):
    assert _of(tmp_path, f"[tool.pyright]\ninclude = ['{pattern}']\n").looks_at(path) is looks


@pytest.mark.timeout(10)
def test_a_file_of_many_blank_lines_is_read_in_no_time(tmp_path):
    asked = _of(tmp_path, "[tool.pyright]\nreportPrivateUsage = true\n")
    assert all(asked.left_out(text) for text in ("\n" * 400_000, " " * 400_000, "# " * 200_000))


@pytest.mark.timeout(10)
def test_a_large_broken_file_of_settings_is_read_in_no_time(tmp_path):
    for text in ("/*" * 200_000, '"\\"' * 200_000, "," + " " * 400_000, "[" * 300_000):
        assert _of(tmp_path, text, "pyrightconfig.json") is None


@pytest.mark.parametrize(("name", "text", "own"), [
    ("pyrightconfig.json", '{"typeshedPath": "typings"}', True),
    ("pyrightconfig.json", '{"analysis": {"stubPath": "typings"}}', True),
    ("pyrightconfig.json", '{"include": ["src"], "extraPaths": ["lib"]}', True),
    ("pyrightconfig.json", '{"reportAny": true}', False),
    ("pyproject.toml", "[tool.pyright]\nextraPaths = ['typings']\n", True),
    ("pyproject.toml", "[tool.basedpyright]\nstubPath = 'typings'\n", True),
    ("pyproject.toml", "[tool.basedpyright]\nreportAny = false\n", False),
    ("pyproject.toml", "[tool.pyright\n", False),
    ("pyproject.toml", "[tool.pyright]\nextraPaths = []\n", False),
])
def test_a_project_that_says_where_the_names_of_its_modules_come_from(tmp_path, name, text, own):
    (tmp_path / name).write_text(text)

    assert sets_its_own_stubs(tmp_path) is own


def test_a_typings_folder_says_it_by_itself(tmp_path):
    assert not sets_its_own_stubs(tmp_path)
    (tmp_path / "typings").mkdir()

    assert sets_its_own_stubs(tmp_path)


def test_the_json_file_counts_alone_when_both_are_there(tmp_path):
    (tmp_path / "pyrightconfig.json").write_text('{"reportAny": true}')
    (tmp_path / "pyproject.toml").write_text("[tool.pyright]\nstubPath = 'typings'\n")

    assert not sets_its_own_stubs(tmp_path)
