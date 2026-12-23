import pathlib
import shutil

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import meson

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "meson_project"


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


def _project(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    return tmp_path


def test_finds_the_build_folder_and_its_python_path(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.plugins.build_model._EXTENSION_SUFFIXES", (".so",))  # the fixture is a Linux build
    root = _project(tmp_path)
    core = _core(root)

    meson.activate(core)

    folder = core.workspace.active_build
    assert folder is not None
    assert folder.name == "builddir"
    assert folder.path == core.workspace.root / "builddir"
    assert folder.python_paths == [core.workspace.root / "builddir" / "python"]
    assert folder.compile_commands is None
    assert core.workspace.build_systems[0].name == "meson"


def test_lists_tests(tmp_path):
    root = _project(tmp_path)
    core = _core(root)

    meson.activate(core)

    assert core.commands.run("meson.tests") == ["basic"]
    info = {command.name: command for command in core.commands.list()}["meson.tests"]
    assert info.mutating is False


def test_a_project_with_no_build_folder_has_none_active(tmp_path):
    root = _project(tmp_path)
    shutil.rmtree(root / "builddir")
    core = _core(root)

    meson.activate(core)

    assert core.workspace.build_systems[0].name == "meson"
    assert core.workspace.active_build is None
    assert core.commands.run("meson.tests") == []


def test_a_broken_intro_file_is_skipped_not_fatal(tmp_path):
    root = _project(tmp_path)
    intro = root / "builddir" / "meson-info" / "intro-targets.json"
    intro.write_text("{not json", encoding="utf-8")
    core = _core(root)

    meson.activate(core)

    folder = core.workspace.active_build
    assert folder is not None
    assert folder.python_paths == []


def test_a_deeply_nested_saved_choice_is_no_choice(tmp_path):
    import types

    (tmp_path / "meson.json").write_text("[" * 500_000, encoding="utf-8")
    plugin = types.SimpleNamespace(
        _core=types.SimpleNamespace(persist_dir=tmp_path), _build=types.SimpleNamespace(name="meson")
    )

    assert meson.MesonPlugin._saved_choice(plugin) is None


def test_a_symlinked_saved_choice_is_no_choice(tmp_path):
    import types

    (tmp_path / "elsewhere.json").write_text('{"active": "b"}', encoding="utf-8")
    (tmp_path / "meson.json").symlink_to(tmp_path / "elsewhere.json")
    plugin = types.SimpleNamespace(
        _core=types.SimpleNamespace(persist_dir=tmp_path), _build=types.SimpleNamespace(name="meson")
    )

    assert meson.MesonPlugin._saved_choice(plugin) is None
