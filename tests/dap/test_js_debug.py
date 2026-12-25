"""With the real js-debug, where CANDIDE_JS_DEBUG says its folder is (the one that has `src/dapDebugServer.js`)."""

import os
import shutil
import time

import pytest
from tests_helpers_toolchain import write

from candide.core import debug_adapters
from candide.core.ansi import strip_ansi
from candide.core.core import open_workspace

ADAPTER = os.environ.get("CANDIDE_JS_DEBUG", "")
pytestmark = pytest.mark.skipif(not ADAPTER, reason="needs js-debug")

FILES = {
    "package.json": '{"name": "demo", "type": "module", "scripts": {"start": "node main.mjs", "test": "node --test"}}',
    "main.mjs": 'const add = (a, b) => {\n  const sum = a + b;\n  return sum;\n};\nconsole.log("sum", add(2, process.argv.length));\nconsole.log("done");\n',
    "typed.ts": "function twice(n: number): number {\n  const found: number = n * 2;\n  return found;\n}\nconsole.log(twice(21));\n",
    "test/sum.test.mjs": "import { test } from 'node:test';\ntest('one', () => {\n  const a = 1;\n  a.toString();\n});\ntest('two', () => {\n  const b = 2;\n  b.toString();\n});\n",
    # What tsc makes of src/shout.ts, with its source map.
    "src/shout.ts": "interface Said { text: string }\n\nexport function shout(said: Said): string {\n  const loud = said.text.toUpperCase();\n  return loud;\n}\nconsole.log(shout({ text: 'hey' }));\n",
    "dist/shout.js": "export function shout(said) {\n    const loud = said.text.toUpperCase();\n    return loud;\n}\nconsole.log(shout({ text: 'hey' }));\n//# sourceMappingURL=shout.js.map\n",
    "dist/shout.js.map": '{"version":3,"file":"shout.js","sourceRoot":"","sources":["../src/shout.ts"],"names":[],"mappings":"AAEA,MAAM,UAAU,KAAK,CAAC,IAAU;IAC9B,MAAM,IAAI,GAAG,IAAI,CAAC,IAAI,CAAC,WAAW,EAAE,CAAC;IACrC,OAAO,IAAI,CAAC;AACd,CAAC;AACD,OAAO,CAAC,GAAG,CAAC,KAAK,CAAC,EAAE,IAAI,EAAE,KAAK,EAAE,CAAC,CAAC,CAAC"}',
}


@pytest.fixture
def core(tmp_path):
    shutil.copytree(ADAPTER, debug_adapters.tools.tools_dir().parent / "js-debug")
    core = open_workspace(write(tmp_path, FILES))
    _until(lambda: core.commands.run("node.model").tests)
    yield core
    core.commands.run("debug.stop")
    core.close()


def _until(asked, seconds=40):
    end = time.monotonic() + seconds
    while not (found := asked()):
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.02)
    return found


def _stops_at(core, file, line, command, **about):
    core.breakpoints.toggle(file, line)
    assert core.commands.run(f"debug.{command}", **about) is None
    _until(lambda: core.debugger.state.status == "paused")
    assert (core.debugger.state.frames[0].path, core.debugger.state.frames[0].line) == (file, line)


def _ends(core):
    core.commands.run("debug.continue")
    _until(lambda: core.debugger.state.status == "ended")
    return strip_ansi("\n".join(core.output.last("run")[1]))


def test_a_file(core):
    _stops_at(core, "main.mjs", 1, "file", path="main.mjs")
    core.commands.run("debug.step_over")
    _until(lambda: core.debugger.state.status == "paused" and core.debugger.state.frames[0].line == 2)
    assert core.commands.run("debug.evaluate", expression="sum + 1") == "5"
    said = _ends(core)
    assert "sum 4" in said and "done" in said and "ebugger attached" not in said


def test_typescript_that_node_runs(core):
    _stops_at(core, "typed.ts", 2, "file", path="typed.ts")
    assert core.commands.run("debug.evaluate", expression="found") == "42" and "42" in _ends(core)


def test_typescript_that_was_compiled(core):
    _stops_at(core, "src/shout.ts", 4, "file", path="dist/shout.js")
    assert "HEY" in core.commands.run("debug.evaluate", expression="loud") and "HEY" in _ends(core)


def test_a_script_of_the_package(core):
    core.commands.run("run.set_options", program="target:start", arguments="--more")
    _stops_at(core, "main.mjs", 2, "target", target="start")
    assert core.commands.run("debug.evaluate", expression="sum") == "5"
    said = _ends(core)
    assert "sum 5" in said and "source map" not in said


def test_one_test(core):
    core.breakpoints.toggle("test/sum.test.mjs", 3)
    _stops_at(core, "test/sum.test.mjs", 7, "build_test", name="test/sum.test.mjs::two")
    assert core.commands.run("debug.evaluate", expression="b") == "2"
    _ends(core)


def test_it_is_paused_and_stopped(core, tmp_path):
    (tmp_path / "for_ever.mjs").write_text("setInterval(() => { for (let i = 0; i < 1e6; i++); }, 1);\nconsole.log('goes');\n")
    assert core.commands.run("debug.file", path="for_ever.mjs") is None
    _until(lambda: any("goes" in line for line in core.output.last("run")[1]))
    core.commands.run("debug.pause")
    _until(lambda: core.debugger.state.status == "paused")
    core.commands.run("debug.stop")
    _until(lambda: core.debugger.state.status == "ended")


def test_an_error_nobody_catches(core, tmp_path):
    (tmp_path / "later.cjs").write_text("setTimeout(() => {\n  throw new TypeError('oh no');\n}, 10);\n")
    assert core.commands.run("debug.file", path="later.cjs") is None
    _until(lambda: core.debugger.state.status == "ended")
    assert "oh no" in "\n".join(core.output.last("run")[1])
