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


def _installed(place, name):
    """A stand-in for the program npm put in `place`: it says where it is and what it is given."""
    entry = place / "node_modules" / ".bin" / (f"{name}.cmd" if os.name == "nt" else name)
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text('#!/bin/sh\necho "$0 got $@"\n')
    entry.chmod(0o755)
    return entry


def _tools_in(tmp_path, monkeypatch, found=None):
    """Candide's tools, and the programs of the machine: `found` says which of npm's managers the user has."""
    monkeypatch.setattr("candide.core.tools.tools_dir", lambda: tmp_path / "tools")
    monkeypatch.setattr("candide.core.programs.find", lambda name, *_args, **_how: None if found is None else f"/usr/bin/{name}")
    return tmp_path / "tools" / "node-managers"


def test_a_yarn_from_2_up_comes_from_the_package_npm_carries_it_in(tmp_path, monkeypatch):
    _tools_in(tmp_path, monkeypatch)
    calls = []

    def run(argv, **_how):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    npm.install_manager("yarn", run, version="4.6.0")
    npm.install_manager("yarn", run, version="1.22.22")
    npm.install_manager("pnpm", run)
    assert calls[0][2:] == [
        "install", "--prefix", str(tmp_path / "tools" / "node-managers" / "yarn-4.6.0"), "--ignore-scripts", "@yarnpkg/cli-dist@4.6.0"]
    assert calls[1][2:] == ["install", "--prefix", str(tmp_path / "tools" / "node-managers"), "yarn"]
    assert calls[2][2:] == ["install", "--prefix", str(tmp_path / "tools" / "node-managers"), "pnpm"]


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_the_yarn_the_project_asks_for_is_the_one_used(tmp_path, monkeypatch):
    """Not the user's yarn 1, whose message about packageManager is the fault."""
    _tools_in(tmp_path, monkeypatch, found=True)
    entry = _installed(tmp_path / "tools" / "node-managers" / "yarn-4.6.0", "yarn")
    argv, env = npm.manager_of_project("yarn", tmp_path / "p", "4.6.0")
    assert argv == [str(entry)] and env["PATH"].split(os.pathsep)[0] == str(entry.parent)
    assert npm.manager_of_project("yarn", tmp_path / "p", "1.22.22") == (["/usr/bin/yarn"], {})
    assert npm.manager_of_project("yarn", tmp_path / "p") == (["/usr/bin/yarn"], {})


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_a_yarn_the_project_asks_for_and_that_is_not_there_yet(tmp_path, monkeypatch):
    _tools_in(tmp_path, monkeypatch, found=True)
    assert npm.manager_of_project("yarn", tmp_path / "p", "4.6.0") is None


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_two_versions_of_yarn_side_by_side(tmp_path, monkeypatch):
    _tools_in(tmp_path, monkeypatch)
    older = _installed(tmp_path / "tools" / "node-managers" / "yarn-2.4.3", "yarn")
    newer = _installed(tmp_path / "tools" / "node-managers" / "yarn-4.6.0", "yarn")
    assert npm.manager_of_project("yarn", tmp_path / "p", "2.4.3")[0] == [str(older)]
    assert npm.manager_of_project("yarn", tmp_path / "p", "4.6.0")[0] == [str(newer)]


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_a_yarn_path_leaves_yarn_1_handing_over(tmp_path, monkeypatch):
    home = _tools_in(tmp_path, monkeypatch)
    yarn_1 = _installed(home, "yarn")
    _installed(home / "yarn-4.6.0", "yarn")
    root = tmp_path / "p"
    root.mkdir()
    (root / ".yarnrc.yml").write_text("nodeLinker: node-modules\nyarnPath: .yarn/releases/yarn-4.6.0.cjs\n")
    assert npm.manager_of_project("yarn", root, "4.6.0")[0] == [str(yarn_1)]
    (root / ".yarnrc.yml").write_text("# yarnPath: .yarn/releases/yarn-4.6.0.cjs\n")
    assert npm.manager_of_project("yarn", root, "4.6.0")[0] != [str(yarn_1)]


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_a_yarn_path_is_read_where_the_packages_are_installed(tmp_path, monkeypatch):
    """A project in a folder below names its `yarnPath` in that folder's own `.yarnrc.yml`."""
    home = _tools_in(tmp_path, monkeypatch)
    yarn_1 = _installed(home, "yarn")
    root = tmp_path / "p"
    (root / "web").mkdir(parents=True)
    (root / "web/.yarnrc.yml").write_text("yarnPath: .yarn/releases/yarn-4.6.0.cjs\n")
    assert npm.manager_of_project("yarn", root, "4.6.0", home="web")[0] == [str(yarn_1)]
    assert npm.manager_of_project("yarn", root, "4.6.0") is None


@pytest.mark.skipif(os.name == "nt", reason="npm's entries are other files there")
def test_the_yarn_to_come_never_starts_another_one(tmp_path, monkeypatch):
    """Its place, whether it is there yet or not, so that a run before the install fails rather than finds another yarn."""
    _tools_in(tmp_path, monkeypatch, found=True)
    root = tmp_path / "p"
    root.mkdir()
    entry = tmp_path / "tools" / "node-managers" / "yarn-4.6.0" / "node_modules" / ".bin" / "yarn"
    assert npm.manager_to_come("yarn", "4.6.0", root)[0] == [str(entry)]
    assert npm.manager_to_come("yarn", "1.22.22", root) is None and npm.manager_to_come("pnpm", "9.1.0", root) is None
    (root / ".yarnrc.yml").write_text("yarnPath: .yarn/releases/yarn-4.6.0.cjs\n")
    assert npm.manager_to_come("yarn", "4.6.0", root) is None  # yarn 1 hands over to it


@pytest.mark.parametrize(("name", "version"), [("pnpm", "9.1.0"), ("bun", "1.2.3"), ("npm", "11.0.0"), ("yarn", "1.0.0")])
def test_the_other_managers_are_as_they_were(tmp_path, monkeypatch, name, version):
    _tools_in(tmp_path, monkeypatch, found=True)
    assert npm.manager_of_project(name, tmp_path / "p", version) == ([f"/usr/bin/{name}"], {})


def test_an_installed_package_is_as_asked_when_its_version_is_the_one_named():
    npm.install(["@s/a@1.2"], _installs("1.2", []))
    assert npm.as_asked("@s/a@1.2") and npm.as_asked("@s/a")
    assert not npm.as_asked("@s/a@1.3")
    assert not npm.as_asked("@s/b@1")  # not installed
    assert npm.as_asked("@s/a@latest") and npm.as_asked("@s/a@^1.0")  # npm alone knows: not installed each time


def test_a_value_of_a_package_is_read_in_the_copy_of_the_one_that_needs_it_first():
    for folder, said in ((npm.prefix() / "node_modules" / "@s" / "sdk", "1"), (npm.prefix() / "node_modules" / "acp" / "node_modules" / "@s" / "sdk", "2")):
        folder.mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps({"cli": said}))
    assert npm.value_of("@s/sdk", "cli") == "1"
    assert npm.value_of("@s/sdk", "cli", within="acp") == "2"
    assert npm.value_of("@s/sdk", "cli", within="other") == "1"
    assert npm.value_of("@s/none", "cli") == ""
