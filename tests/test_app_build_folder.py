"""Building before there is a build folder: the form that makes one opens, and Enter is enough."""

import concurrent.futures
import shutil
import threading
import tomllib
from types import SimpleNamespace

import prism
import pytest

from candide.app import build_window
from candide.core.build_system import NOTHING_TO_BUILD
from candide.core.core import open_workspace
from candide.core.trust import Trust
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


@pytest.mark.parametrize(
    "ask",
    [
        lambda w: w._build_chosen("Build"),
        lambda w: w._build_chosen("Build Target…"),
        lambda w: w._run_chosen("Run Target…"),
        lambda w: w._debug.show_targets(),
        lambda w: w._tests.run(),
    ],
)
def test_the_form_opens_when_there_is_nowhere_to_build(window, ask):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: ask(window))
        assert window.setup_popup.open and not window.quick_open.open
        assert window.status.value == "Nothing is built yet: first choose how"


def test_the_form_begins_with_the_cross_file_the_project_cannot_do_without(window, tmp_path):
    """As libopencm3, which is made for boards only."""
    (tmp_path / "meson.build").write_text("project('p', 'c')\nassert(meson.is_cross_build(), 'only for boards')\n")
    (tmp_path / "cross").mkdir()
    (tmp_path / "cross/arm.ini").write_text("[binaries]\nc = 'arm-none-eabi-gcc'\n[host_machine]\nsystem = 'none'\n")
    window._workspace_changed([str(tmp_path / "cross/arm.ini")])
    with prism.headless(window, timeout=20) as app:
        app.wait_until(lambda: "cross/arm.ini" in window.core.workspace.files(), 5)
        _on_logic_thread(window, app, lambda: window._meson.show_setup())
        app.wait_until(lambda: window.setup_cross.to_list() == ["cross/arm.ini"] and window.setup_has_cross.value, 10)
        assert window._meson.form._asked()[1]["cross_files"] == ["cross/arm.ini"]


def test_enter_in_the_form_makes_the_folder(window, monkeypatch):
    ran = []
    made = concurrent.futures.Future()
    monkeypatch.setattr(window, "_run_command", lambda command, /, **given: ran.append((command, given.get("name"))) or made)
    with prism.headless(window, timeout=20) as app:
        app.press_keys(["Ctrl+B"])
        app.wait_until(lambda: window.setup_popup.open, 5)
        app.type_text("mine")  # the name is selected: typing replaces it
        app.press_keys(["Enter"])
        app.wait_until(lambda: ran == [("meson.setup", "mine")] and not window.setup_popup.open, 5)
        monkeypatch.setattr(window._meson, "model", lambda: object())
        made.set_result("done")
        app.wait_until(lambda: ran[1:] == [("meson.build", None)], 5)  # what was asked in the first place


def test_a_folder_asked_for_itself_or_that_failed_builds_nothing(window, monkeypatch):
    ran = []
    failed = concurrent.futures.Future()
    failed.set_result("meson failed")
    monkeypatch.setattr(window, "_run_command", lambda command, /, **_given: ran.append(command) or failed)
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._build_chosen("Build"))
        _on_logic_thread(window, app, window._meson.form.submit)
        _on_logic_thread(window, app, lambda: None)  # what the form does next is done
        monkeypatch.setattr(window._meson, "model", lambda: object())
        _on_logic_thread(window, app, lambda: window._build_chosen("New Build Folder…"))
        _on_logic_thread(window, app, window._meson.form.submit)
        _on_logic_thread(window, app, lambda: None)
        assert ran == ["meson.setup", "meson.setup"]


def test_setting_the_build_up_is_offered_until_it_is_done(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: window.of_there.value and "not set up yet" in window.of_text.value, 5)
            window.of_yes.value += 1
            app.wait_until(lambda: window.setup_popup.open, 5)
            monkeypatch.setattr(window._meson, "call", lambda _action: [tmp_path / "build"])
            window._post(window._meson.refresh)
            app.wait_until(lambda: not window.of_there.value, 5)
    finally:
        window.close()



def test_configuring_again_is_offered_when_a_build_file_changed(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    changed, ran = [], []
    call = window._meson.call
    monkeypatch.setattr(window._meson, "call", lambda action: list(changed) if action == "outdated" else call(action))
    monkeypatch.setattr(window, "_run_command", lambda command, /, **_given: ran.append(command))

    def told(*paths):
        _on_logic_thread(window, app, lambda: window._meson.files_changed(paths))
        return window.of_there.value and "changed after the build" in window.of_text.value

    try:
        with prism.headless(window, timeout=20) as app:
            assert not told("meson.build")
            changed.append("meson.build")
            assert not told("a.cpp")
            assert told("a.cpp", "meson.build") and window.of_text.value.startswith("meson.build changed")
            window.of_no.value += 1
            app.wait_until(lambda: "changed after" not in window.of_text.value or not window.of_there.value, 5)
            assert not told("meson.build")  # said no: not asked again for the same file
            changed.append("src/meson.build")
            assert told("src/meson.build") and "and 1 more" in window.of_text.value
            window.of_yes.value += 1
            app.wait_until(lambda: ran == ["meson.reconfigure"], 5)
            assert told("src/meson.build")
            changed.clear()
            assert not told("meson.build")
    finally:
        window.close()


def test_a_build_that_ran_out_of_memory_is_offered_with_fewer_files_at_once(window, monkeypatch):
    from candide.core import build_limit
    from candide.plugins.meson_jobs import RunResult

    monkeypatch.setattr(build_limit.machine, "memory", lambda: (1 << 40, 7 << 30))
    monkeypatch.setattr(build_limit.machine, "processors", lambda: 8)
    results = [RunResult("ninja", 1, False, 2.0, out_of_memory=True), RunResult("ninja", 0, False, 2.0)]
    ran = []
    run = window.core.commands.run

    def stand_in(name, /, **given):
        return (ran.append(window.core.settings.current.build_jobs) or results.pop(0)) if name == "meson.build" else run(name, **given)

    monkeypatch.setattr(window.core.commands, "run", stand_in)
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: window._run_command("meson.build", worker=window.core.builder))
        app.wait_until(lambda: window.of_there.value and "memory ran out" in window.of_text.value, 5)
        assert window.of_text.value == (
            "The memory ran out while compiling: fewer files at once need less. Settings keeps it so for this project."
        )
        assert window.of_yes.text == "Build again, 3 at once" and "the memory ran out" in window.status.value
        window.of_yes.value += 1
        app.wait_until(lambda: ran == [0, build_limit.BY_MEMORY] and "done" in window.status.value, 5)
        assert window.core.settings.everywhere("build_jobs") == 0  # what is so everywhere does not change
        assert tomllib.loads(window.core.settings.here_file.read_text()) == {"build_jobs": build_limit.BY_MEMORY}
        assert "memory" not in window.of_text.value or not window.of_there.value


def _with_folders(window, monkeypatch, tmp_path, **answers):
    """As if the project had the folders "one" and "two", the second in use."""
    folder = SimpleNamespace(name="two", path=tmp_path / "two")
    monkeypatch.setattr(window.core.workspace, "active_build", folder)
    monkeypatch.setattr(window._meson, "has_folder", lambda _then: True)
    monkeypatch.setattr(window._meson, "call", lambda _action: ["one", "two"])
    run = window.core.commands.run
    monkeypatch.setattr(window.core.commands, "run", lambda name, /, **given: answers["differ"] if name == "meson.compare_folders" else run(name, **given))


def test_two_build_folders_are_compared_as_a_diff(window, monkeypatch, tmp_path):
    chosen = []
    monkeypatch.setattr(window, "_choose", lambda rows, act, _title, _none: chosen.append(rows) or act(rows[0]))
    _with_folders(window, monkeypatch, tmp_path, differ=[("buildtype", "debug", "release"), ("b_lto", "false", "true")])
    shown = []
    monkeypatch.setattr(window._git, "show_text_diff", lambda name, text: shown.append((name, text)))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._build_chosen("Compare Build Folders\u2026"))
        app.wait_until(lambda: shown, 5)
    assert chosen == [["one"]] and shown[0][0] == "one \u2192 two"
    assert shown[0][1].splitlines()[2:] == ["@@ -1,2 +1,2 @@", "-buildtype = debug", "+buildtype = release", "-b_lto = false", "+b_lto = true"]


def test_build_folders_set_up_alike_say_so(window, monkeypatch, tmp_path):
    monkeypatch.setattr(window, "_choose", lambda rows, act, _title, _none: act(rows[0]))
    _with_folders(window, monkeypatch, tmp_path, differ=[])
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._build_chosen("Compare Build Folders\u2026"))
        app.wait_until(lambda: window.status.value == "one and two are set up alike", 5)


def test_a_terminal_with_mesons_environment_waits_for_trust(window, monkeypatch, tmp_path):
    opened, asked = [], []
    monkeypatch.setattr(window._terminals, "open_program", lambda name, argv: opened.append((name, argv)))
    monkeypatch.setattr(window._git, "ask_trust", lambda: asked.append(True))
    _with_folders(window, monkeypatch, tmp_path, differ=[])
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._build_chosen("Terminal With Its Environment"))
        assert asked and not opened
        Trust().trust(tmp_path)
        _on_logic_thread(window, app, lambda: window._build_chosen("Terminal With Its Environment"))
    (name, argv), = opened
    start = argv.index("devenv")
    assert name == "two" and argv[start:start + 5] == ["devenv", "-C", str(tmp_path / "two"), "-w", str(window.core.workspace.root)]
    assert len(argv) > start + 5  # the user's shell


@pytest.mark.parametrize("parts, asked, given", [(["runtime"], 1, ""), (["devel", "runtime"], 2, "devel")])
def test_what_to_install_is_asked_when_there_is_a_choice(window, monkeypatch, tmp_path, parts, asked, given):
    questions, ran = [], []
    monkeypatch.setattr(window, "_choose", lambda rows, act, title: questions.append(rows) or act(rows[-1 if title.startswith("Build") else 1]))
    monkeypatch.setattr(window, "_run_command", lambda command, /, worker=None, **args: ran.append((command, args)))
    monkeypatch.setattr(window._meson, "call", lambda _action: parts)
    monkeypatch.setattr(window._meson, "model", lambda: SimpleNamespace(options=()))
    monkeypatch.setattr(window.core.workspace, "active_build", SimpleNamespace(name="b", path=tmp_path / "b"))
    window._meson.install()
    assert len(questions) == asked and ran == [("meson.install", {"into": "", "part": given})]


def test_the_folder_to_set_up_is_chosen_when_there_are_several(tmp_path):
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "CMakeLists.txt").write_text(f"project({name} CXX)\noption(WITH_{name} \"\" ON)\n")
        (tmp_path / name / "main.cpp").write_text("int main() {}\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran = []
    window._run_command = lambda command, /, **given: ran.append((command, given["name"], given["source"])) or concurrent.futures.Future()
    try:
        with prism.headless(window, timeout=20) as app:
            _on_logic_thread(window, app, lambda: window._meson.show_setup())
            app.wait_until(lambda: window.setup_has_sources.value and window.setup_name.value == "one/build-debug", 5)
            assert window.setup_source.options == ["one", "two"]
            _on_logic_thread(window, app, lambda: setattr(window.setup_source, "value", "two"))
            app.wait_until(lambda: window.setup_name.value == "two/build-debug" and window.setup_said.value == "Options (1 of the project)", 5)
            _on_logic_thread(window, app, lambda: setattr(window.setup_buildtype, "value", "release"))
            app.wait_until(lambda: window.setup_name.value == "two/build-release", 5)
            _on_logic_thread(window, app, lambda: window._meson.form.submit())
            assert ran == [("cmake.setup", "two/build-release", "two")]
            _on_logic_thread(window, app, lambda: window._meson.show_setup())
            app.wait_until(lambda: window.setup_name.value == "one/build-debug", 5)
            _on_logic_thread(window, app, lambda: (setattr(window.setup_popup, "open", False), window._open("two/main.cpp"), window._meson.show_setup()))
            app.wait_until(lambda: window.setup_name.value == "two/build-debug", 5)  # that of the file one reads
    finally:
        window.close()


@pytest.mark.parametrize("several", [False, True])
def test_a_form_submitted_while_the_project_is_read_waits_for_it(tmp_path, monkeypatch, several):
    """Of several folders to set up, the user sees the choice first: a build without one was refused."""
    for name in ("one", "two") if several else (".",):
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / "CMakeLists.txt").write_text("project(p CXX)\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran, read, run = [], threading.Event(), window.core.commands.run
    monkeypatch.setattr(window.core.commands, "run", lambda command, /, **given: (command == "cmake.setup_choices" and read.wait(20), run(command, **given))[1])
    window._run_command = lambda command, /, **given: ran.append((command, given.get("source"))) or concurrent.futures.Future()
    try:
        with prism.headless(window, timeout=20) as app:
            _on_logic_thread(window, app, lambda: window._meson.show_setup())
            _on_logic_thread(window, app, lambda: window._meson.form.submit())
            assert ran == [] and window.setup_popup.open
            read.set()
            if several:
                app.wait_until(lambda: window.setup_has_sources.value and not window.setup_said.value.startswith("Reading"), 5)
                assert ran == [] and window.setup_popup.open
                _on_logic_thread(window, app, lambda: window._meson.form.submit())
            app.wait_until(lambda: ran, 5)
            assert ran[0][0] == "cmake.setup" and not window.setup_popup.open
    finally:
        window.close()


@pytest.mark.skipif(shutil.which("meson") is None, reason="needs meson")
def test_python_modules_that_the_build_asks_for_are_offered(tmp_path):
    (tmp_path / "meson.build").write_text("project('demo')\nimport('python').find_installation('python3', modules: ['nowhere_at_all'])\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=40) as app:
            _on_logic_thread(window, app, lambda: window._run_command("meson.setup", worker=window.core.builder, name="build-debug", buildtype="debug"))
            app.wait_until(lambda: window.of_text.value.startswith("The build needs nowhere_at_all, and the project has no Python environment"), 30)
            assert window.of_yes.text == "Create it\u2026"
    finally:
        window.close()


def test_a_folder_with_nothing_to_build_says_so(tmp_path):
    (tmp_path / "notes.txt").write_text("nothing\n")
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            for asked in ("Build", "New Build Folder\u2026"):
                _on_logic_thread(window, app, lambda: (setattr(window.status, "value", ""), window._build_chosen(asked)))
                assert window.status.value == NOTHING_TO_BUILD and not window.setup_popup.open
    finally:
        window.close()
