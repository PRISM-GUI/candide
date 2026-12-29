"""Small Go and Node projects, and a wait for their tool to be asked about them."""

import functools
import os
import pathlib
import shutil
import subprocess
import tempfile
import time

import pytest

from candide.core.trust import Trust

needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="needs go")

GO = {
    "go.mod": "module example.com/demo\n\ngo 1.21\n",
    "cmd/hello/main.go": 'package main\n\nimport (\n\t"fmt"\n\n\t"example.com/demo/geo"\n)\n\nfunc main() {\n\tfmt.Println("area", geo.Area(2, 3))\n}\n',
    "geo/geo.go": "package geo\n\nfunc Area(w, h int) int {\n\treturn w * h\n}\n",
    "geo/geo_test.go": '''package geo

import "testing"

func TestArea(t *testing.T) {
	if Area(2, 3) != 6 {
		t.Error("wrong")
	}
}

func TestBad(t *testing.T) {
	t.Log("before")
	t.Errorf("got %d", Area(1, 1))
}

func TestCases(t *testing.T) {
	for _, name := range []string{"one side", "two"} {
		t.Run(name, func(t *testing.T) {
			if name == "two" {
				t.Fatal("no two")
			}
		})
	}
}

func TestLater(t *testing.T) { t.Skip("not now") }
''',
}
NODE = {
    "package.json": '''{
  "name": "demo",
  "scripts": {
    "build": "node build.mjs",
    "hello": "node hello.mjs",
    "test": "node --test"
  }
}
''',
    "build.mjs": 'console.log("src/a.ts(3,5): error TS2322: Type mismatch"); process.exit(2);\n',
    "hello.mjs": 'console.log("hello", process.argv.slice(2).join(" "));\n',
    "test/sum.test.mjs": '''import { describe, it, test } from 'node:test';
import assert from 'node:assert';

describe('sum', () => {
  it('adds', () => assert.equal(1 + 1, 2));
  it('fails (often)', () => {
    assert.equal(1 + 1, 3);
  });
});
test('parent', async (t) => {
  await t.test('inner', () => {});
});
test.skip('later', () => {});
''',
}


@functools.cache
def reads_cpp(compiler):
    """Whether it can compile a file that includes this machine's C++ library: that of a newer Visual Studio refuses an older clang."""
    if shutil.which(compiler) is None:
        return False
    with tempfile.TemporaryDirectory(prefix="candide-standard-") as place:
        (pathlib.Path(place) / "probe.cpp").write_text("#include <vector>\nint main() { return 0; }\n")
        return subprocess.run([compiler, "-c", "probe.cpp"], cwd=place, capture_output=True).returncode == 0


def write(root, files, trusted=True):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    if trusted:
        Trust().trust(root)
    return root


def until(asked, seconds=30):
    end = time.monotonic() + seconds
    while not (found := asked()):
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.02)
    return found


def results(core, system):
    return {result.name: result for result in core.commands.run(f"{system}.model").results}


def facts(core, kind):
    return core.facts.query(f"select path, start_line, message, source from facts where kind = '{kind}' order by path, start_line")


def fake_framework(root, name, script):
    """A `vitest` or `jest` in node_modules, which is this JavaScript."""
    folder = root / "node_modules" / name
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(f'{{"name": "{name}", "type": "module", "bin": {{"{name}": "./cli.js"}}}}')
    (folder / "cli.js").write_text("#!/usr/bin/env node\n" + script)
    entry = root / "node_modules" / ".bin" / name
    entry.parent.mkdir(exist_ok=True)
    os.chmod(folder / "cli.js", 0o755)
    entry.symlink_to(folder / "cli.js")
