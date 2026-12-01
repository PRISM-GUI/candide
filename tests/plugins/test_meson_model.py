import pathlib
import shutil

from candide.core.runner import LocalRunner
from candide.plugins.meson_model import Target, Test, TestResult, python_paths, read_model

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "meson_project" / "builddir"


def _model(folder):
    return read_model(folder, LocalRunner().read_text)


def test_targets_and_tests_come_from_the_introspection_files():
    model = _model(FIXTURE)
    assert model.folder == FIXTURE
    assert model.targets[0] == Target("app", "executable", "app@exe", ("app",))
    assert [target.name for target in model.targets] == ["app", "_ext"]
    assert model.tests == (Test("basic", ("meson_project:basic",)),)


def test_machine_files_come_from_the_setup_record():
    model = _model(FIXTURE)
    assert model.cross_files == ("/x/arm.ini",)
    assert model.native_files == ("/x/gcc.ini", "/x/ccache.ini")


def test_results_come_from_the_test_log():
    assert _model(FIXTURE).results == (
        TestResult("basic", "OK", 0.5),
        TestResult("other", "FAIL", 1.25),
    )


def test_an_unfinished_folder_gives_an_empty_model(tmp_path):
    empty = _model(tmp_path)
    assert (empty.targets, empty.tests, empty.native_files, empty.results) == ((), (), (), ())

    partial = tmp_path / "partial"
    shutil.copytree(FIXTURE, partial)
    (partial / "meson-info" / "intro-targets.json").write_text('[{"name": "a"', encoding="utf-8")
    (partial / "meson-private" / "cmd_line.txt").write_text("[properties]\nnative_file = ['/x", encoding="utf-8")
    (partial / "meson-logs" / "testlog.json").write_text("{broken\n", encoding="utf-8")
    model = _model(partial)
    assert model.targets == ()
    assert model.native_files == ()
    assert model.results == ()
    assert model.tests  # the readable files still count


def test_python_paths_are_the_folders_of_extension_modules():
    assert python_paths(_model(FIXTURE)) == [FIXTURE / "python"]
