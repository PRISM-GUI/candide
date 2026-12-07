"""A coloured gcc error through real meson, ninja and gcc: the panel gets the colour, the
problems and the MCP get plain text."""

import shutil

import pytest

from candide.mcp_server import start_mcp, stop_mcp
from tests.plugins.test_meson_build import FIXTURE, _core, needs_meson
from tests.test_mcp_server import _call, _text


@needs_meson
@pytest.mark.timeout(180)
def test_coloured_gcc_error_reaches_problems(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    (tmp_path / "hello.c").write_text((FIXTURE / "broken.c.txt").read_text())
    core = _core(tmp_path)
    events = []
    core.output.observe(events.append)
    assert core.commands.run("meson.setup", name="builddir").exit_code == 0

    result = core.commands.run("meson.build")

    raw = [line for event in events if event.kind == "lines" for line in event.lines]
    assert any("\x1b[" in line for line in raw)
    errors = [f for f in core.facts.of("hello.c", "diagnostic") if f.data["severity"] == "error"]
    assert [fact.location.range.start.line for fact in errors] == [3]
    assert result.errors == 1
    assert "\x1b" not in str(result)
    url, token = start_mcp(core)
    try:
        assert "\x1b" not in _text(_call(url, token, "meson.build", {}))
    finally:
        stop_mcp(url)
