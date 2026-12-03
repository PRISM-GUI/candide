"""The Meson wrap commands, driven through a fake `meson` that logs its arguments."""

import json
import sys
from types import SimpleNamespace

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import meson as meson_module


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


def _write_fake_meson(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    meson = bin_dir / "meson"
    lines = [
        f"#!{sys.executable}",
        "import json, os, shutil, sys",
        "argv = sys.argv[1:]",
        'log_path = os.environ.get("FAKE_LOG")',
        "if log_path:",
        '    with open(log_path, "a", encoding="utf-8") as f:',
        "        f.write(json.dumps(argv) + chr(10))",
        'if len(argv) >= 3 and argv[0] in ("wrap", "subprojects") and argv[1] == "update":',
        "    name = argv[2]",
        '    after_dir = os.environ.get("FAKE_AFTER_DIR")',
        "    if after_dir:",
        "        src = os.path.join(after_dir, name + '.wrap')",
        "        if os.path.exists(src):",
        "            shutil.copyfile(src, os.path.join(os.getcwd(), 'subprojects', name + '.wrap'))",
        'out_path = os.environ.get("FAKE_OUTPUTS")',
        "outputs = {}",
        "if out_path and os.path.exists(out_path):",
        '    with open(out_path, encoding="utf-8") as f:',
        "        outputs = json.load(f)",
        'joined = " ".join(argv)',
        "for key, spec in outputs.items():",
        "    if key in joined:",
        "        if spec.get('sleep'):",
        "            import time",
        "            time.sleep(spec['sleep'])",
        "        print(spec.get('out', ''))",
        "        sys.exit(spec.get('code', 0))",
        "sys.exit(0)",
    ]
    meson.write_text("\n".join(lines) + "\n")
    meson.chmod(0o755)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "meson_log.jsonl"))
    monkeypatch.setenv("FAKE_OUTPUTS", str(tmp_path / "meson_outputs.json"))
    monkeypatch.setenv("FAKE_AFTER_DIR", str(tmp_path / "after"))
    monkeypatch.setattr(meson_module, "meson_program", lambda: [str(meson)])
    return SimpleNamespace(
        log=tmp_path / "meson_log.jsonl",
        outputs=tmp_path / "meson_outputs.json",
        after=tmp_path / "after",
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    fake = _write_fake_meson(tmp_path, monkeypatch)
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
