import json
import os
import subprocess

import pytest

from candide.core import npm


def _installs(version, calls):
    def run(argv, **_how):
        calls.append(argv)
        for package in argv[argv.index("--ignore-scripts") + 1:]:
            folder = npm.prefix() / "node_modules" / npm.package_name(package)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "package.json").write_text(json.dumps({"version": version, "bin": {"served": "cli.js"}}))
        return subprocess.CompletedProcess(argv, 0, "", "")

    return run


@pytest.mark.parametrize("package, name", [("a", "a"), ("a@6", "a"), ("@s/a", "@s/a"), ("@s/a@1.2", "@s/a")])
def test_a_package_without_its_version(package, name):
    assert npm.package_name(package) == name


def test_an_upgrade_names_what_changed():
    calls = []
    npm.install(["one", "@s/two@6"], _installs("1", calls))
    assert calls[0][-3:] == ["--ignore-scripts", "one", "@s/two@6"] and str(npm.prefix()) in calls[0]
    assert npm.upgrade(["one", "@s/two@6"], _installs("1", calls)) == []
    assert npm.upgrade(["one"], _installs("2", calls)) == ["one"]


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_a_program_is_there_once_its_entry_is():
    assert npm.program("served", ["one"]) is None
    entry = npm.prefix() / "node_modules" / ".bin" / "served"
    entry.parent.mkdir(parents=True)
    entry.touch()
    assert npm.program("served", ["one"]) == [npm.node(), str(entry)]


def test_a_package_with_one_program_gives_it_under_the_packages_name_only(tmp_path, monkeypatch):
    monkeypatch.setattr(npm, "prefix", lambda: tmp_path)
    folder = tmp_path / "node_modules" / "pkg"
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(json.dumps({"bin": "cli.js"}))
    assert npm._windows_entry("other", ["pkg"]) is None
    assert npm._windows_entry("pkg", ["pkg"]) == folder / "cli.js"
