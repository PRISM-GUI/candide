"""The Meson plugin running Meson for real, on a tiny C project (skipped without meson or cc)."""

import json
import os
import pathlib
import shutil
import subprocess
import threading
import venv

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.trust import Trust
from candide.core.workspace import Workspace
from candide.plugins.build_model import BuildModel, Test as BuildTest, TestResult
from candide.plugins.configure_messages import first_reason
from candide.plugins import meson
from candide.ui.meson_tests import as_tests

FIXTURE = pathlib.Path(__file__).parent.parent / "fixtures" / "c_project"
needs_meson = pytest.mark.skipif(
    not (shutil.which("meson") and shutil.which("ninja") and shutil.which("cc")),
    reason="needs meson, ninja and a C compiler",
)


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    core = Core(
        workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages
    )
    core.persist_dir = root / ".candide"
    core.persist_dir.mkdir(exist_ok=True)
    meson.activate(core)
    return core


@pytest.fixture
def project(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    return tmp_path


@needs_meson
@pytest.mark.timeout(120)
def test_setup_creates_and_activates_a_folder(project):
    core = _core(project)
    result = core.commands.run("meson.setup", name="build-debug")
    assert result.exit_code == 0
    assert not result.cancelled
    assert core.commands.run("meson.folders") == ["build-debug"]
    assert core.workspace.active_build.name == "build-debug"


@needs_meson
@pytest.mark.timeout(120)
def test_setup_records_the_machine_files(project):
    core = _core(project)
    machine = core.commands.run("meson.machine_template", name="local")
    assert machine == ".candide/machines/local.ini"
    core.commands.run("meson.setup", name="build-native", native_files=[machine])
    model = core.commands.run("meson.model")
    assert model.native_files == (str(project / machine),)


@needs_meson
@pytest.mark.timeout(180)
def test_the_active_folder_survives_a_restart(project):
    core = _core(project)
    core.commands.run("meson.setup", name="builddir")
    core.commands.run("meson.setup", name="build-release", buildtype="release")
    assert core.commands.run("meson.select", name="builddir") == "builddir"
    assert core.commands.run("meson.select", name="build-release") == "build-release"
    again = _core(project)
    assert again.workspace.active_build.name == "build-release"


def test_the_template_names_only_found_tools(project, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/cc" if name == "cc" else None)
    core = _core(project)
    path = core.commands.run("meson.machine_template", name="only-cc")
    text = (project / path).read_text(encoding="utf-8")
    assert "[binaries]" in text
    assert "c = '/usr/bin/cc'" in text
    assert "cpp" not in text


def test_the_template_keeps_an_existing_file(project):
    core = _core(project)
    path = project / ".candide" / "machines" / "mine.ini"
    path.parent.mkdir(parents=True)
    path.write_text("[binaries]\nc = 'clang'\n", encoding="utf-8")
    core.commands.run("meson.machine_template", name="mine")
    assert path.read_text(encoding="utf-8") == "[binaries]\nc = 'clang'\n"


@needs_meson
@pytest.mark.timeout(120)
def test_setup_streams_its_output(project):
    core = _core(project)
    events = []
    core.output.observe(events.append)
    core.commands.run("meson.setup", name="build-debug")
    kinds = [event.kind for event in events]
    assert kinds[0] == "start" and kinds[-1] == "finish"
    assert "lines" in kinds
    assert "setup build-debug" in events[0].title  # with the path of the meson that ran
    assert any("Build targets in project" in line for event in events for line in event.lines)


def _built(project):
    core = _core(project)
    assert core.commands.run("meson.setup", name="builddir").exit_code == 0
    return core


def _count(core, source):
    return core.facts.query(f"select count(*) as n from facts where source = '{source}'")[0]["n"]


@needs_meson
@pytest.mark.timeout(180)
def test_a_failed_build_puts_its_errors_in_the_facts(project):
    core = _built(project)
    shutil.copy(project / "broken.c.txt", project / "hello.c")
    result = core.commands.run("meson.build")
    assert result.exit_code != 0
    assert result.errors == 1
    (fact,) = core.facts.of("hello.c", "diagnostic")
    assert fact.source == "meson.build"
    assert fact.location.range.start.line == 3
    assert "greeting" in fact.message


@needs_meson
@pytest.mark.timeout(180)
def test_a_fixed_build_clears_them(project):
    core = _built(project)
    good = (project / "hello.c").read_text()
    shutil.copy(project / "broken.c.txt", project / "hello.c")
    core.commands.run("meson.build")
    (project / "hello.c").write_text(good)
    told = []
    core.facts.observe(told.append)
    result = core.commands.run("meson.build")
    assert result.exit_code == 0
    assert _count(core, "meson.build") == 0
    assert "hello.c" in told  # its marks and Problems refresh


@needs_meson
@pytest.mark.timeout(180)
def test_tests_report_their_results(project):
    core = _built(project)
    shutil.copy(project / "broken.c.txt", project / "other.c")  # not built: no error
    result = core.commands.run("meson.test")
    assert result.exit_code == 0
    assert result.failed_tests == ()
    (fact,) = core.facts.of("meson.build", "test")
    assert fact.source == "meson.test"
    assert fact.message == "OK"
    assert fact.data["name"] == "hello"
    assert core.commands.run("meson.test_one", name="hello").exit_code == 0


@needs_meson
@pytest.mark.timeout(180)
def test_a_build_target_and_a_reconfigure_run(project):
    core = _built(project)
    assert core.commands.run("meson.build_target", target="hello").exit_code == 0
    assert core.commands.run("meson.reconfigure").exit_code == 0


KILLED = "/usr/include/c++/15/bits/stl_vector.h:1263: int std::vector<int>::operator[](size_type) const: Assertion '__n < this->size()' failed.\n"


def _killed(project, **place) -> BuildModel:
    """A test killed by libstdc++'s own assertion, in a file the project does not have."""
    return BuildModel(
        folder=project / "builddir",
        tests=(BuildTest("vector", **place),),
        results=(TestResult("vector", "FAIL", 0.2, KILLED),),
    )


def _unplugged(project):
    """The core, and Meson's plugin on it: reading what tests said starts nothing."""
    workspace = Workspace(project)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    core = Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)
    core.persist_dir = project / ".candide"
    core.persist_dir.mkdir(exist_ok=True)
    return core, meson.MesonPlugin(core)


def _failures(core):
    return [(fact.location.path, fact.location.range.start.line, fact.message) for fact in core.facts.all("diagnostic") if fact.source == "build.failures"]


def test_a_test_killed_by_an_assertion_of_a_library_is_a_problem_at_the_line_it_is_declared_on(project):
    core, plugin = _unplugged(project)
    plugin._replace_test_facts(_killed(project, path="t.cpp", line=4))

    assert _failures(core) == [("t.cpp", 4, "vector: Assertion '__n < this->size()' failed")]


def test_a_test_killed_by_an_assertion_of_a_library_with_no_place_says_it_in_its_message(project):
    core, plugin = _unplugged(project)
    model = _killed(project)
    plugin._replace_test_facts(model)

    assert _failures(core) == []  # no place of the project is made up
    assert as_tests(model, {}, project)["vector"].message.startswith("Assertion '__n < this->size()' failed")


@needs_meson
@pytest.mark.timeout(180)
def test_wipe_rebuild_empties_the_folder_keeps_its_options_and_builds(project):
    core = _built(project)
    assert core.commands.run("meson.configure", name="b_ndebug", value="true").exit_code == 0
    stray = project / "builddir" / "stray.o"
    stray.write_text("left over")

    result = core.commands.run("meson.wipe_rebuild")

    assert result.exit_code == 0 and not result.cancelled
    assert not stray.exists()
    (option,) = [o for o in core.commands.run("meson.model").options if o.name == "b_ndebug"]
    assert option.value == "true"
    assert " compile " in result.command   # the build ran after the wipe


@needs_meson
@pytest.mark.timeout(120)
def test_configure_changes_an_option(project):
    core = _core(project)
    assert core.commands.run("meson.setup", name="build-debug").exit_code == 0
    result = core.commands.run("meson.configure", name="b_ndebug", value="true")
    assert result.exit_code == 0 and not result.cancelled
    model = core.commands.run("meson.model")
    (option,) = [candidate for candidate in model.options if candidate.name == "b_ndebug"]
    assert option.type == "combo"
    assert option.value == "true"
    assert option.choices == ("true", "false", "if-release")


@needs_meson
@pytest.mark.timeout(120)
def test_configure_refuses_an_unknown_option(project):
    core = _core(project)
    assert core.commands.run("meson.setup", name="build-debug").exit_code == 0
    result = core.commands.run("meson.configure", name="no_such_option", value="true")
    assert result.exit_code != 0


class _BlockingRunner:
    """The first run waits until cancelled; later ones end at once."""

    def __init__(self, inner):
        self._inner = inner
        self.started = threading.Event()
        self.calls = 0

    def run(self, argv, cwd, on_line, env=None):
        self.calls += 1
        if self.calls > 1:
            return _Done(0)
        handle = _Waiting()
        self.started.set()
        return handle

    def read_text(self, path):
        return self._inner.read_text(path)


class _Done:
    cancelled = False

    def __init__(self, code):
        self._code = code

    def wait(self, timeout=None):
        return self._code

    def cancel(self, grace=3.0):
        pass


class _Waiting:
    def __init__(self):
        self.cancelled = False
        self._gone = threading.Event()

    def wait(self, timeout=None):
        self._gone.wait(timeout)
        return -1 if self.cancelled else 0

    def cancel(self, grace=3.0):
        self.cancelled = True
        self._gone.set()


@pytest.mark.timeout(30)
def test_a_second_build_cancels_the_first(project):
    shutil.copytree(
        pathlib.Path(__file__).parent.parent / "fixtures" / "meson_project" / "builddir",
        project / "builddir",
    )
    workspace = Workspace(project)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    core = Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)
    runner = _BlockingRunner(core.runner)
    core.runner = runner
    meson.activate(core)
    first = []
    thread = threading.Thread(target=lambda: first.append(core.commands.run("meson.build")))
    thread.start()
    assert runner.started.wait(10)
    second = core.commands.run("meson.build")
    thread.join(10)
    assert first[0].cancelled
    assert not second.cancelled and second.exit_code == 0


def test_without_a_build_folder_nothing_runs(project):
    core = _core(project)  # the copied project has no build folder
    events = []
    core.output.observe(events.append)
    result = core.commands.run("meson.build")
    assert result.exit_code == -1
    assert events == []


def test_select_works_when_the_change_waits_for_the_ui_thread(project):
    # The window runs core.post calls later, on its logic thread; select must not check
    # the active folder before its own change has landed.
    built = pathlib.Path(__file__).parent.parent / "fixtures" / "meson_project" / "builddir"
    shutil.copytree(built, project / "builddir")
    shutil.copytree(built, project / "build-two")
    core = _core(project)
    queued = []
    core.set_poster(queued.append)
    assert core.commands.run("meson.select", name="build-two") == "build-two"
    for call in queued:
        call()
    assert core.workspace.active_build.name == "build-two"
    assert json.loads((project / ".candide" / "meson.kept").read_text()) == {"active": "build-two"}


@pytest.mark.timeout(30)
def test_cancel_stops_a_running_build(project):
    shutil.copytree(
        pathlib.Path(__file__).parent.parent / "fixtures" / "meson_project" / "builddir",
        project / "builddir",
    )
    workspace = Workspace(project)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    core = Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)
    runner = _BlockingRunner(core.runner)
    core.runner = runner
    meson.activate(core)
    result = []
    thread = threading.Thread(target=lambda: result.append(core.commands.run("meson.build")))
    thread.start()
    assert runner.started.wait(10)
    core.commands.run("meson.cancel")
    thread.join(10)
    assert result[0].cancelled


def _runs(core, source):
    return core.facts.query(f"select complete, ok, seconds > 0 as timed from runs where source = '{source}' order by run")


@needs_meson
@pytest.mark.timeout(180)
def test_builds_are_kept_with_their_compile_times(project):
    core = _built(project)
    core.commands.run("meson.build")
    core.commands.run("meson.build")  # nothing to do: not kept
    assert _runs(core, "meson.build") == [{"complete": True, "ok": True, "timed": True}]
    times = core.facts.query("select path, seconds > 0 as timed from compile_times order by path")
    assert {"path": "hello.c", "timed": True} in times

    shutil.copy(project / "broken.c.txt", project / "hello.c")
    core.commands.run("meson.build")
    assert _runs(core, "meson.build")[1:] == [{"complete": False, "ok": False, "timed": True}]
    assert core.facts.query("select run, path, severity from diagnostic_history") == [
        {"run": 2, "path": "hello.c", "severity": "error"}
    ]


@needs_meson
@pytest.mark.timeout(180)
def test_test_runs_are_kept_and_one_test_is_not_a_whole_run(project):
    core = _built(project)
    core.commands.run("meson.test")
    core.commands.run("meson.test_one", name="hello")
    rows = core.facts.query("select name, result, failed, complete from test_results order by run")
    assert rows == [
        {"name": "hello", "result": "OK", "failed": False, "complete": True},
        {"name": "hello", "result": "OK", "failed": False, "complete": False},
    ]


@needs_meson
@pytest.mark.timeout(120)
def test_an_agent_builds_programs_and_libraries_only(project, as_agent):
    file = project / "meson.build"
    file.write_text(file.read_text() + "\nrun_target('flash', command: ['touch', meson.project_source_root() / 'ran'])\n")
    core = _core(project)
    with pytest.raises(ValueError, match="flash: not a program"):  # nothing says yet what it is
        as_agent(core, "meson.build_target", target="flash")
    core.commands.run("meson.setup", name="build")
    with pytest.raises(ValueError, match="flash: not a program or a library.*mcu.load"):
        as_agent(core, "meson.build_target", target="flash")
    program = next(target.name for target in core.commands.run("meson.model").targets if target.type == "executable")
    assert as_agent(core, "meson.build_target", target=program).exit_code == 0 and not (project / "ran").exists()
    assert core.commands.run("meson.build_target", target="flash").exit_code == 0 and (project / "ran").exists()


@needs_meson
@pytest.mark.timeout(120)
def test_as_many_files_at_once_as_the_settings_say(project):
    with (project / "meson.build").open("a", encoding="utf-8") as file:
        file.write("\nother = executable('other', 'hello.c')\ntest('other', other)\n")
    core = _core(project)
    core.settings.set("build_jobs", 1)
    core.commands.run("meson.setup", name="builddir")
    titles = []
    core.output.observe(lambda event: event.kind == "start" and titles.append(event.title))
    assert core.commands.run("meson.test_one", name="other").exit_code == 0
    assert "-j 1" in titles[0] and "--no-rebuild" in titles[1]
    built = {path.name for path in (project / "builddir").iterdir() if path.is_file()}
    assert any(name.startswith("other") for name in built) and not any(name.startswith("hello") for name in built), built
    assert core.commands.run("meson.test").exit_code == 0
    assert "-j 1" in titles[2] and "--no-rebuild" in titles[3]
    core.settings.set("build_jobs", 0)
    core.commands.run("meson.test")
    assert "-j" not in titles[4].split() and "--no-rebuild" not in titles[4]  # a word: the path may have one (pytest-of-jdoe)


_TELLS_A_FILE = r"""#include <stdio.h>
#include <string.h>
int main(int argc, char** argv)
{
    if (argc < 3 || GOOD)
        return 0;
    FILE* out = fopen(argv[2], "w");
    fputs("<?xml version=\"1.0\"?><Catch2TestRun><TestCase name=\"adds\" filename=\"../told.c\" line=\"3\"><Expression success=\"false\" type=\"CHECK\""
          " filename=\"../told.c\" line=\"6\"><Original>one() == 2</Original><Expanded>1 == 2</Expanded></Expression></TestCase></Catch2TestRun>", out);
    fclose(out);
    return 42;
}
"""


@needs_meson
@pytest.mark.timeout(180)
def test_what_failed_is_a_problem_where_it_failed_also_when_only_a_file_was_told(project):
    (project / "told.c").write_text(_TELLS_A_FILE.replace("GOOD", "0"))
    (project / "says.c").write_text('#include <stdio.h>\nint main(void)\n{\n    puts("../says.c:4: Failure\\nExpected: 2");\n    return 1;\n}\n')
    with (project / "meson.build").open("a", encoding="utf-8") as file:
        file.write("\ntest('told', executable('told', 'told.c'), args: ['-o', 'told.xml', '-r', 'xml'])\ntest('says', executable('says', 'says.c'))\n")
    core = _built(project)

    def problems():
        return {fact.location.path: (fact.location.range.start.line, fact.message) for fact in core.facts.all("diagnostic") if fact.source == "build.failures"}

    assert sorted(core.commands.run("meson.test").failed_tests) == ["says", "told"]
    both = {"told.c": (5, "told: CHECK( one() == 2 ) with expansion: 1 == 2 in \"adds\""), "says.c": (3, "says: Expected: 2")}
    assert problems() == both
    (project / "told.c").write_text(_TELLS_A_FILE.replace("GOOD", "1"))
    core.commands.run("meson.test_one", name="told")
    assert problems() == {"says.c": both["says.c"]}, "the other did not run: what it said still holds"


@needs_meson
@pytest.mark.timeout(180)
def test_the_projects_python_environment_is_the_one_meson_finds(project):
    venv.create(project / ".venv", symlinks=True)
    with (project / "meson.build").open("a", encoding="utf-8") as file:
        file.write("\nmessage('found ' + import('python').find_installation('" + PYTHON + "').full_path())\n")
    core = _core(project)
    assert f"found {project}" not in "\n".join(_lines_of(core, "meson.setup", name="one")), "nothing of a folder that is not trusted"
    Trust().trust(project)
    core.commands.run("meson.select", name="one")
    assert f"found {project / '.venv'}" in "\n".join(_lines_of(core, "meson.reconfigure"))
    assert f"found {project / '.venv'}" in "\n".join(_lines_of(core, "meson.setup", name="two"))


PYTHON = "python" if os.name == "nt" else "python3"  # an environment has no python3.exe


def _lines_of(core, command, **arguments):
    lines = []
    stop = core.output.observe(lambda event: lines.extend(event.lines or ()))
    core.commands.run(command, **arguments)
    stop()
    return lines


@needs_meson
@pytest.mark.timeout(180)
def test_the_warnings_of_libraries_are_counted_apart(project):
    warned = "static int {0}(void) {{ int unused; return 0; }}\n"
    (project / "third_party").mkdir()
    (project / "third_party" / "lib.h").write_text(warned.format("theirs"))
    (project / "warned.c").write_text('#include "lib.h"\n' + warned.format("mine") + "int main(void) { return mine() + theirs(); }\n")
    with (project / "meson.build").open("a", encoding="utf-8") as file:
        file.write("\nexecutable('warned', 'warned.c', include_directories: 'third_party', c_args: '-Wall')\n")
    core = _core(project)
    core.commands.run("meson.setup", name="b")
    built = core.commands.run("meson.build")
    assert built.warnings == 1 and "1 warning, 1 in its libraries" in str(built)


@needs_meson
@pytest.mark.timeout(180)
def test_what_a_python_test_lacks_is_said(project):
    (project / "t.py").write_text("import surely_not_there\n")
    with (project / "meson.build").open("a", encoding="utf-8") as file:
        file.write("\ntest('lacks', import('python').find_installation(), args: files('t.py'))\n")
    core = _core(project)
    core.commands.run("meson.setup", name="b")
    ran = core.commands.run("meson.test")
    assert ran.not_found == ("surely_not_there",) and "not installed: surely_not_there" in str(ran)


@needs_meson
@pytest.mark.timeout(120)
def test_the_build_files_changed_since_the_folder_was_made_are_told(project):
    core = _core(project)
    assert core.commands.run("meson.outdated") == []
    core.commands.run("meson.setup", name="b")
    assert core.commands.run("meson.outdated") == []
    file = project / "meson.build"
    file.write_text(file.read_text() + "nonsense(\n")
    assert core.commands.run("meson.outdated") == ["meson.build"]
    wrap = project / "subprojects" / "fmt.wrap"
    wrap.parent.mkdir()
    wrap.write_text("[wrap-file]\ndirectory = fmt\n")
    assert core.commands.run("meson.outdated") == ["meson.build", "subprojects/fmt.wrap"]
    wrap.unlink()
    assert core.commands.run("meson.reconfigure").exit_code != 0
    assert core.commands.run("meson.outdated") == ["meson.build"]  # it was not taken in
    file.write_text(file.read_text().replace("nonsense(\n", "\n"))
    assert core.commands.run("meson.reconfigure").exit_code == 0
    assert core.commands.run("meson.outdated") == []


FLAKY = """#include <stdio.h>
int main(void) {
    int n = 0;
    FILE *kept = fopen("runs.txt", "r");
    if (kept) { fscanf(kept, "%d", &n); fclose(kept); }
    kept = fopen("runs.txt", "w");
    fprintf(kept, "%d", n + 1);
    fclose(kept);
    return n % 4 == 3;
}
"""


@needs_meson
@pytest.mark.timeout(180)
def test_a_test_runs_again_until_it_fails(project):
    (project / "flaky.c").write_text(FLAKY)
    with (project / "meson.build").open("a") as file:
        file.write("test('flaky', executable('flaky', 'flaky.c'), workdir: meson.project_source_root())\n")
    core = _built(project)
    result = core.commands.run("meson.test", names=["flaky"], repeat=50)
    assert (result.runs, result.failed_tests, (project / "runs.txt").read_text()) == (4, ("flaky",), "4")
    assert "failed at run 4" in str(result)
    result = core.commands.run("meson.test", names=["flaky"], repeat=3)
    assert (result.runs, result.exit_code) == (3, 0) and "3 runs, none failed" in str(result)
    assert core.commands.run("meson.test", names=["flaky"]).runs == 0


@needs_meson
@pytest.mark.timeout(180)
def test_a_slow_test_can_run_without_its_time_limit(project):
    with (project / "meson.build").open("a") as file:
        file.write("test('slow', find_program('sleep'), args: ['2'], timeout: 1)\n")
    core = _built(project)
    assert core.commands.run("meson.test", names=["slow"]).failed_tests == ("slow",)
    assert core.commands.run("meson.test", names=["slow"], time_limit=False).exit_code == 0


@needs_meson
@pytest.mark.timeout(120)
def test_a_folder_that_another_version_of_meson_made_is_configured_again_then_built(project):
    core = _core(project)
    core.commands.run("meson.setup", name="builddir", options=["b_ndebug=true"])
    version = subprocess.run(["meson", "--version"], capture_output=True, text=True).stdout.strip()
    major, minor, *rest = version.split(".")
    other = ".".join([major, minor[:-1] + ("1" if minor[-1] != "1" else "2"), *rest])
    for name in ("coredata.dat", "build.dat"):
        kept = project / "builddir/meson-private" / name
        kept.write_bytes(kept.read_bytes().replace(version.encode(), other.encode()))
    lines = []
    core.output.observe(lambda event: lines.extend(event.lines))
    result = core.commands.run("meson.build")
    assert any(f"generated with Meson version {other}" in line for line in lines)
    assert result.exit_code == 0 and " compile " in result.command
    assert next(each.value for each in core.commands.run("meson.model").options if each.name == "b_ndebug") == "true"


@needs_meson
@pytest.mark.timeout(180)
def test_the_python_of_a_folder_is_the_environment_s_once_reconfigured(project):
    Trust().trust(project)
    file = project / "meson.build"
    plain = file.read_text()
    core = _core(project)
    run = core.commands.run
    run("meson.setup", name="build")
    assert run("meson.python") == ""
    file.write_text(plain + "\npy = import('python').find_installation('" + PYTHON + "')\n")
    run("meson.reconfigure")
    first = run("meson.python")
    assert first and str(project) not in first
    venv.create(project / ".venv", with_pip=False, symlinks=True)
    run("meson.reconfigure")
    assert pathlib.Path(run("meson.python")).parent == project / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    file.write_text(plain + "\npy = import('python').find_installation(pure: false)\n")
    run("meson.reconfigure")
    assert run("meson.python") == ""  # the one of Meson, whatever the environment


@needs_meson
@pytest.mark.timeout(120)
def test_what_a_command_printed_before_it_failed_is_shown_and_the_module_it_lacks_known(project):
    asked = "run_command(find_program('python3'), '-c', 'import nope_at_all', check: true)\n"
    (project / "meson.build").write_text(f"project('a')\nif get_option('buildtype') == 'release'\n{asked}endif\n")
    core = _core(project)
    result = core.commands.run("meson.setup", name="b", buildtype="release")
    assert result.not_found == ("nope_at_all",)
    _start, lines, _summary = core.output.last("build")
    assert "What the command printed:" in lines and first_reason(lines).endswith("No module named 'nope_at_all'")
    assert core.commands.run("meson.folders") == []
    assert core.commands.run("meson.setup", name="b2").exit_code == 0
    core.wait_until_posted()
    assert "this build has no tests" in str(core.commands.run("meson.test"))
    core.wait_until_posted()
    again = core.commands.run("meson.configure", name="buildtype", value="release")
    assert again.exit_code == 0
    assert core.commands.run("meson.reconfigure").not_found == ("nope_at_all",)
    assert core.commands.run("meson.folders") == ["b2"]
    core.close()
