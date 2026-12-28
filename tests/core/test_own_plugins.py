"""The plugins of the user's settings folder, and the example of the manual."""

import pathlib
import re

import pytest

from candide.core.core import open_workspace
from candide.core.declared_versions import declared_and_unusable
from candide.core.extensions import own_folder
from candide.plugins.declared_builds import declared_builds

_PAGE = pathlib.Path(__file__).parents[2] / "docs" / "manual" / "extending.md"


@pytest.fixture
def plugins(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path / "settings"))
    folder = own_folder("plugins")
    folder.mkdir(parents=True)
    (tmp_path / "project").mkdir()
    return folder


def test_the_example_of_the_manual_works(tmp_path, plugins):
    (code,) = re.findall(r"```python\n(.*?)```", _PAGE.read_text(encoding="utf-8"), re.DOTALL)
    (plugins / "long_lines.py").write_text(code, encoding="utf-8")
    (tmp_path / "project" / "a.py").write_text(f"x = 1\ny = '{'a' * 200}'\n", encoding="utf-8")
    core = open_workspace(tmp_path / "project")
    try:
        assert core.plugin_failures == []
        assert core.commands.run("long_lines.check", path="a.py") == "1 long lines"
        assert core.facts.query("select path, start_line, message from facts where source = 'long_lines'") == [{"path": "a.py", "start_line": 1, "message": "a long line"}]
    finally:
        core.close()


@pytest.mark.parametrize(("folder", "read"), [("builds", declared_builds), ("versions", declared_and_unusable)])
def test_the_files_of_the_manual_can_be_used(plugins, folder, read):
    ((name, text),) = re.findall(rf"`{folder}/(\w+)\.toml`, for example.*?```toml\n(.*?)```", _PAGE.read_text(encoding="utf-8"), re.DOTALL)
    own_folder(folder).mkdir()
    (own_folder(folder) / f"{name}.toml").write_text(text, encoding="utf-8")
    made, wrong = read()
    assert name in made and wrong == []


def test_one_that_fails_is_named_and_the_others_work(tmp_path, plugins):
    (plugins / "a.py").write_text("def activate(core):\n    raise RuntimeError('no luck')\n")
    (plugins / "b.py").write_text("x = 1\n")
    (plugins / "c.py").write_text("def activate(core):\n    core.commands.command('c.hello')(lambda: 'hello')\n")
    core = open_workspace(tmp_path / "project")
    try:
        assert [name for name, _why in core.plugin_failures] == ["plugins/a.py", "plugins/b.py"]
        assert core.plugin_failures[0][1] == "no luck" and core.commands.run("c.hello") == "hello"
    finally:
        core.close()


def test_an_agent_of_the_user(plugins):
    from candide.core.agents import read_agents

    folder = own_folder("agents")
    folder.mkdir()
    (folder / "mine.toml").write_text('title = "Mine"\ncommand = ["my-agent", "--acp"]\n')
    (folder / "wrong.toml").write_text('title = "Wrong"\n')
    specs, wrong = read_agents()
    assert {"claude", "mine"} <= {spec.name for spec in specs}
    assert wrong == [("agents/wrong.toml", "missing keys: command")]
