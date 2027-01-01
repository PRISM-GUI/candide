"""The Meson wrap commands, driven through a fake `meson` that logs its arguments."""

import json
from types import SimpleNamespace

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import BuildFolder, Workspace
from candide.plugins import meson as meson_module
from conftest import write_fake_meson


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        Facts(None),
        Panels(),
        Commands(),
        languages,
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    fake = write_fake_meson(tmp_path, monkeypatch)
    root = tmp_path / "proj"
    (root / "subprojects").mkdir(parents=True)
    (root / "meson.build").write_text("project('x')\n")
    return SimpleNamespace(root=root, fake=fake, core=_core(root))


def _activate(project):
    meson_module.activate(project.core)


def _calls(fake):
    if not fake.log.exists():
        return []
    return [json.loads(line) for line in fake.log.read_text().splitlines() if line]


def test_wraps_lists_the_subprojects_wraps(project, monkeypatch):
    (project.root / "subprojects" / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n"
    )
    _activate(project)

    wraps = project.core.commands.run("meson.wraps")

    assert [wrap.name for wrap in wraps] == ["zlib"]
    assert wraps[0].wrapdb


def test_wrap_status_parses_the_output(project):
    _activate(project)
    project.fake.outputs.write_text(
        json.dumps(
            {
                "wrap status": {
                    "out": (
                        "Subproject status\n"
                        " zlib up to date. Branch main, revision 1.\n"
                        " curl not up to date. Have main a, but main b is available.\n"
                    ),
                    "code": 0,
                }
            }
        )
    )

    status = project.core.commands.run("meson.wrap_status")

    assert status == {"zlib": "up to date", "curl": "outdated"}
    assert _calls(project.fake) == [["wrap", "status"]]


def test_wrap_update_of_a_wrapdb_wrap_reports_the_dropped_key(project):
    (project.root / "subprojects" / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = a.diff\n"
    )
    # the WrapDB update rewrites the file and drops the user's diff_files
    project.fake.after.mkdir()
    (project.fake.after / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n"
    )
    _activate(project)

    lost = project.core.commands.run("meson.wrap_update", name="zlib")

    assert lost == {"zlib": {"wrap-file": {"diff_files": "a.diff"}}}
    assert _calls(project.fake) == [["wrap", "update", "zlib"]]


def test_wrap_update_of_a_git_wrap_uses_subprojects_update(project):
    (project.root / "subprojects" / "foo.wrap").write_text(
        "[wrap-git]\ndirectory = foo\nurl = https://x/foo\nrevision = main\n"
    )
    project.fake.after.mkdir()
    (project.fake.after / "foo.wrap").write_text(
        "[wrap-git]\ndirectory = foo\nurl = https://x/foo\nrevision = new\n"
    )
    _activate(project)

    lost = project.core.commands.run("meson.wrap_update", name="foo")

    # only the revision changed: no keys lost
    assert lost == {}
    assert _calls(project.fake) == [["subprojects", "update", "foo"]]


def test_wrap_restore_puts_the_key_back_and_forgets_it(project):
    (project.root / "subprojects" / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = a.diff\n"
    )
    project.fake.after.mkdir()
    (project.fake.after / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n"
    )
    _activate(project)
    project.core.commands.run("meson.wrap_update", name="zlib")

    ok = project.core.commands.run("meson.wrap_restore", name="zlib")

    assert ok is True
    text = (project.root / "subprojects" / "zlib.wrap").read_text()
    assert "diff_files = a.diff" in text
    assert "wrapdb_version = 1.3.1" in text  # the new value is kept
    # nothing kept for it anymore
    assert project.core.commands.run("meson.wrap_restore", name="zlib") is False


def test_wrap_restore_with_nothing_kept_is_false(project):
    _activate(project)

    assert project.core.commands.run("meson.wrap_restore", name="zlib") is False


def test_wrap_search_returns_the_names(project):
    _activate(project)
    project.fake.outputs.write_text(
        json.dumps({"wrap search": {"out": "zlib\nzlib-ng\n", "code": 0}})
    )

    names = project.core.commands.run("meson.wrap_search", query="zlib")

    assert names == ["zlib", "zlib-ng"]
    assert _calls(project.fake) == [["wrap", "search", "zlib"]]


def test_wrap_install_reports_ok_and_output(project):
    _activate(project)
    project.fake.outputs.write_text(
        json.dumps({"wrap install": {"out": "installed zlib", "code": 0}})
    )

    ok, out = project.core.commands.run("meson.wrap_install", name="zlib")

    assert ok is True
    assert "installed zlib" in out
    assert _calls(project.fake) == [["wrap", "install", "zlib"]]


def test_wrap_redownload_purges_then_downloads(project):
    _activate(project)

    ok, _ = project.core.commands.run("meson.wrap_redownload", name="zlib")

    assert ok is True
    assert _calls(project.fake) == [
        ["subprojects", "purge", "--confirm", "zlib"],
        ["subprojects", "download", "zlib"],
    ]


def test_a_later_update_keeps_what_an_earlier_one_dropped(project):
    (project.root / "subprojects" / "zlib.wrap").write_text(
        "[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = a.diff\n"
    )
    (project.root / "subprojects" / "foo.wrap").write_text(
        "[wrap-git]\ndirectory = foo\nurl = https://x/foo\nrevision = main\n"
    )
    project.fake.after.mkdir()
    (project.fake.after / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n")
    _activate(project)
    project.core.commands.run("meson.wrap_update", name="zlib")
    project.core.commands.run("meson.wrap_update", name="foo")  # loses nothing

    assert project.core.commands.run("meson.wrap_lost") == {"zlib": {"wrap-file": {"diff_files": "a.diff"}}}
    assert project.core.commands.run("meson.wrap_restore", name="zlib") is True
    assert project.core.commands.run("meson.wrap_lost") == {}


def test_a_failing_wrap_status_says_why_instead_of_reporting_nothing_outdated(project):
    _activate(project)
    project.fake.outputs.write_text(
        json.dumps({"wrap status": {"out": "Subproject status\nmeson.build:1:8: ERROR: Double quotes", "code": 1}})
    )
    with pytest.raises(RuntimeError, match="ERROR: Double quotes"):
        project.core.commands.run("meson.wrap_status")


def test_a_failing_wrap_search_says_why(project):
    _activate(project)
    project.fake.outputs.write_text(json.dumps({"wrap search": {"out": "ERROR: cannot reach WrapDB", "code": 1}}))
    with pytest.raises(RuntimeError, match="cannot reach WrapDB"):
        project.core.commands.run("meson.wrap_search", query="fmt")


def test_a_failing_wrap_update_says_why_instead_of_done(project):
    (project.root / "subprojects" / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\n")
    _activate(project)
    project.fake.outputs.write_text(json.dumps({"wrap update": {"out": "ERROR: cannot reach WrapDB", "code": 1}}))
    with pytest.raises(RuntimeError, match="cannot reach WrapDB"):
        project.core.commands.run("meson.wrap_update", name="zlib")


def test_a_purge_that_failed_is_not_hidden_by_a_download_that_worked(project):
    _activate(project)
    project.fake.outputs.write_text(json.dumps({"subprojects purge": {"out": "cannot purge zlib", "code": 1}}))

    ok, out = project.core.commands.run("meson.wrap_redownload", name="zlib")

    assert ok is False
    assert "cannot purge zlib" in out
    assert _calls(project.fake) == [["subprojects", "purge", "--confirm", "zlib"]]


def test_a_wrap_that_fails_keeps_what_an_earlier_one_dropped(project):
    (project.root / "subprojects" / "aaa.wrap").write_text("[wrap-file]\ndirectory = aaa\nwrapdb_version = 1.0\ndiff_files = a.diff\n")
    (project.root / "subprojects" / "zzz.wrap").write_text("[wrap-git]\ndirectory = zzz\nurl = https://x/zzz\nrevision = main\n")
    project.fake.after.mkdir()
    (project.fake.after / "aaa.wrap").write_text("[wrap-file]\ndirectory = aaa\nwrapdb_version = 1.3.1\n")
    project.fake.outputs.write_text(json.dumps({"subprojects update zzz": {"out": "ERROR: cannot reach WrapDB", "code": 1}}))
    _activate(project)

    with pytest.raises(RuntimeError, match="cannot reach WrapDB"):
        project.core.commands.run("meson.wrap_update")

    assert project.core.commands.run("meson.wrap_lost") == {"aaa": {"wrap-file": {"diff_files": "a.diff"}}}


def test_a_restore_that_could_not_be_written_keeps_the_keys_to_try_again(project):
    (project.root / "subprojects" / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = a.diff\n")
    project.fake.after.mkdir()
    (project.fake.after / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n")
    _activate(project)
    project.core.commands.run("meson.wrap_update", name="zlib")
    (project.root / "subprojects" / "zlib.wrap").unlink()

    with pytest.raises(OSError):
        project.core.commands.run("meson.wrap_restore", name="zlib")

    assert project.core.commands.run("meson.wrap_lost") == {"zlib": {"wrap-file": {"diff_files": "a.diff"}}}


def test_the_keys_dropped_in_one_folder_are_not_offered_for_another(tmp_path, monkeypatch):
    fake = write_fake_meson(tmp_path, monkeypatch)
    root = tmp_path / "proj"
    for name in ("a", "b"):
        (root / name / "subprojects").mkdir(parents=True)
        (root / name / "meson.build").write_text(f"project('{name}')\n")
    (root / "a" / "subprojects" / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.0\ndiff_files = a.diff\n")
    (root / "b" / "subprojects" / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n")
    fake.after.mkdir()
    (fake.after / "zlib.wrap").write_text("[wrap-file]\ndirectory = zlib\nwrapdb_version = 1.3.1\n")
    core = _core(root)
    meson_module.activate(core)
    assert core.commands.run("meson.wrap_update", name="zlib") == {"zlib": {"wrap-file": {"diff_files": "a.diff"}}}

    build = root / "b" / "builddir"
    (build / "meson-info").mkdir(parents=True)
    (build / "meson-info" / "meson-info.json").write_text(json.dumps({"directories": {"source": str(root / "b")}}))
    core.workspace.set_active_build(BuildFolder(build, "b/builddir", None, []))

    assert core.commands.run("meson.wrap_lost") == {}
    assert core.commands.run("meson.wrap_restore", name="zlib") is False
    assert "diff_files" not in (root / "b" / "subprojects" / "zlib.wrap").read_text()


def test_copy_patch_files_applies_the_packagefiles_of_that_wrap_only(project):
    (project.root / "subprojects" / "foo.wrap").write_text(
        "[wrap-git]\ndirectory = foo\nurl = https://x/foo\nrevision = main\npatch_directory = foo\n"
    )
    _activate(project)

    ok, _ = project.core.commands.run("meson.wrap_copy_patch_files", name="foo")

    assert ok is True
    assert _calls(project.fake) == [["subprojects", "packagefiles", "--apply", "--", "foo"]]
    assert next(info for info in project.core.commands.list() if info.name == "meson.wrap_copy_patch_files").mutating


@pytest.mark.parametrize("name", ["*", "-h", "bar"], ids=["pattern", "option", "not a wrap"])
def test_copy_patch_files_runs_nothing_for_a_name_that_is_no_wrap(project, name):
    (project.root / "subprojects" / "foo.wrap").write_text("[wrap-git]\ndirectory = foo\nurl = https://x/foo\nrevision = main\n")
    _activate(project)

    ok, said = project.core.commands.run("meson.wrap_copy_patch_files", name=name)

    assert ok is False and "no such wrap" in said
    assert _calls(project.fake) == []


def test_copy_patch_files_of_a_wrap_that_has_diffs_too_says_its_patches_were_there(project):
    (project.root / "subprojects" / "foo.wrap").write_text(
        "[wrap-file]\ndirectory = foo\npatch_directory = foo\ndiff_files = a.diff\n"
    )
    project.fake.outputs.write_text(
        json.dumps({"subprojects packagefiles": {"out": "ERROR: Failed to apply diff a.diff", "code": 1}})
    )
    _activate(project)

    ok, said = project.core.commands.run("meson.wrap_copy_patch_files", name="foo")

    assert ok is True
    assert said.splitlines()[0] == meson_module._COPIED
    assert "Failed to apply diff a.diff" in said


def test_a_set_up_that_lacks_a_subprojects_meson_build_says_which_patch_files_to_copy(project):
    (project.root / "subprojects" / "foo.wrap").write_text(
        "[wrap-git]\ndirectory = foo\nurl = https://x/foo\nrevision = main\npatch_directory = foo\n"
    )
    (project.root / "subprojects" / "packagefiles" / "foo").mkdir(parents=True)
    (project.root / "subprojects" / "packagefiles" / "foo" / "meson.build").write_text("project('foo')\n")
    (project.root / "subprojects" / "foo").mkdir()
    error = "meson.build:3:0: ERROR: Subproject exists but has no meson.build file."
    project.fake.outputs.write_text(json.dumps({"setup": {"out": error, "code": 1}}))
    shown = []
    project.core.output.observe(lambda event: shown.extend(event.lines))
    _activate(project)

    project.core.commands.run("meson.setup", name="build")

    assert any(line.startswith("foo: ") and "Copy Patch Files" in line for line in shown[shown.index(error):])
