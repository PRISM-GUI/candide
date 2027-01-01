"""What failed here is given to an agent, from the panel that shows it, with a fake one."""

import subprocess
from concurrent.futures import Future

import prism
import pytest

from candide.app import build_window
from candide.core.python_env import PythonProject
from candide.core.commands import CALLER
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.plugins.meson_jobs import RunResult
from candide.ui.failures import what_failed
from test_app_agents import _on_logic_thread, _start_session, window  # noqa: F401  (fixture)
from test_app_tests import meson_window  # noqa: F401  (fixture)

pytestmark = pytest.mark.timeout(60)


@pytest.mark.parametrize(
    "channel, command, what",
    [
        ("build", "ninja -C build", "The build failed"),
        ("build", "/opt/bin/arduino-cli compile --fqbn arduino:avr:uno .", "The build failed"),
        ("build", "/usr/bin/cmake --build b", "The build failed"),
        ("build", "meson test -C build", "The tests failed"),
        ("build", "/opt/bin/ctest --output-junit x", "The tests failed"),
        ("build", "/usr/bin/uv pip install -e .", "The command failed"),
        ("build", "/usr/bin/make -j4 test", "The tests failed"),
        ("build", "make tests/a.o", "The command failed"),
        ("build", "/usr/bin/gmake -j8", "The build failed"),
        ("build", "make all", "The build failed"),
        ("build", "sh ./configure", "The build could not be set up"),
        ("tests", "python -m pytest", "The tests failed"),
        ("run", "python a.py", "The program failed"),
    ],
)
def test_what_failed(channel, command, what):
    assert what_failed(channel, command) == what


def _run(window, title, channel, tone, line="a.txt:1: error: \x1b[31mbad\x1b[0m"):  # noqa: F811
    output = window.core.output
    run = output.start(title, channel)
    output.write(run, [line])
    output.finish(run, "exited with code 1", tone)


@pytest.mark.parametrize(("title", "line", "panel", "said"), [
    ("ninja -C b", "npm error code 1", "build", "The build failed"),
    ("ninja -C b", "src/a.ts(3,4): error TS1005: ';' expected.", "build", "The build failed. F4 goes to the first error"),
    ("ninja -C b", "/opt/a/../bin/ld: error: /opt/arm/lib/libg.a(libc_a-calloc.o) uses VFP register arguments, test/app.elf does not", "build",
     "The linker says: libg.a(libc_a-calloc.o) uses VFP register arguments, app.elf does not"),
    ("collect", "collect2: error: ld returned 1 exit status", "build", "The command failed"),
    ("make test", "\x1b[1mcollected 0 items\x1b[0m", "tests", "pytest found no test"),
    ("make test", "ModuleNotFoundError: No module named 'toml'", "tests", "The tests failed: Python has no module toml"),
    ("npm run build", "Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'esbuild' imported from /p/build.js", "build", "Node says: Cannot find package 'esbuild'"),
    ("npm run build", "  [cause]: Error: Docusaurus found broken links!", "build", "The build says: Docusaurus found broken links!"),
    ("npm run test", 'Error: Failed to resolve import "zod" from "src/a.test.ts". Does the file exist?', "build", 'Vite says: Failed to resolve import "zod" from "src/a.test.ts"'),
    ("npm run build", "Error: Cannot find module './x/y'", "build", "Node says: Cannot find module './x/y'"),
    ("npm run test", "/bin/sh: line 1: openssl: command not found", "tests", "openssl is not found: sudo dnf install openssl"),
    ("npm run test", "Error: spawn openssl ENOENT", "tests", "openssl is not found: sudo dnf install openssl"),
])
def test_why_it_failed_is_said_when_the_output_tells(window, monkeypatch, title, line, panel, said):  # noqa: F811
    monkeypatch.setattr("candide.ui.failures.package_manager", lambda: "dnf")
    monkeypatch.setattr("candide.ui.failures.which", lambda _name: None)
    with prism.headless(window, timeout=30) as app:
        _run(window, title, "build", "error", line)
        app.wait_until(lambda: getattr(window, f"fl_{panel}").value, 5)
        assert getattr(window, f"fl_{panel}_text").value == said


@pytest.mark.parametrize("line", ["Exit: Please install tmux", "!!!!!!!!!! _pytest.outcomes.Exit: Please install tmux !!!!!!!!!!!"])
def test_what_a_conftest_says_when_it_ends_the_tests(window, line):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _run(window, "python -m pytest", "tests", "error", line)
        app.wait_until(lambda: window.fl_tests.value, 5)
        assert window.fl_tests_text.value == "The tests say: Please install tmux"


def test_what_a_build_script_of_a_crate_says_is_shown(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        said = ["error: failed to run custom build command for `x v1 (/p)`", "  --- stderr", "  thread 'main' (4) panicked at build.rs:4:2:", "  no key was given"]
        output = window.core.output
        run = output.start("cargo build", "build")
        output.write(run, said)
        output.finish(run, "exited with code 101", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "The build script of x says: no key was given"


def test_what_stopped_vite_is_said(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        lines = "\x1b[31mx\x1b[39m Build failed in 483ms\n\x1b[31merror during build:\n\x1b[31mCould not resolve \"../logo.png\" from \"src/a.tsx\"\x1b[31m\nfile: /p/src/a.tsx"
        output = window.core.output
        run = output.start("npm run build", "build")
        output.write(run, lines.split("\n"))
        output.finish(run, "exited with code 1", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == 'The build says: Could not resolve "../logo.png" from "src/a.tsx"'


def test_the_browsers_of_playwright_are_named_after_hundreds_of_tests(window):  # noqa: F811
    """What it says of them comes with the first failure, and pytest cuts its last lines short."""
    said = ["E  playwright._impl._errors.Error: BrowserType.launch: Executable doesn't exist at /x", "E  \u2551 Please run the following command to download new browsers: \u2551"]
    said += ["E  \u2551     playwright install    \u2551"]
    with prism.headless(window, timeout=30) as app:
        output = window.core.output
        run = output.start("python -m pytest", "tests")
        output.write(run, [*said, *["ERROR a.py::b - playwright._impl._errors.Error: BrowserType.launch: Executable doesn't exis..."] * 400])
        output.finish(run, "exited with code 1", "error")
        app.wait_until(lambda: window.fl_tests.value, 5)
        assert window.fl_tests_text.value == "Playwright's browsers are not on this computer: playwright install"


def test_what_a_go_package_lacks_may_be_far_above_the_last_line(tmp_path, monkeypatch):
    """As operator-sdk: SQLite's warnings come after it, of another package."""
    monkeypatch.setattr("candide.ui.failures.package_manager", lambda: "dnf")
    (tmp_path / "go.mod").write_text("module example.org/a\n\ngo 1.22\n")
    (tmp_path / "a.go").write_text("package a\n")
    window = build_window(open_workspace(tmp_path))  # noqa: F811
    try:
        assert window._meson.system == "go"
        with prism.headless(window, timeout=30) as app:
            output = window.core.output
            run = output.start("go build ./...", "build")
            output.write(run, ["# [pkg-config --cflags  -- gpgme]", "Package gpgme was not found in the pkg-config search path.", *["sqlite3-binding.c:1:1: warning: a"] * 500])
            output.finish(run, "exited with code 1", "error")
            app.wait_until(lambda: window.fl_build.value, 5)
            assert window.fl_build_text.value.startswith("gpgme is not found: sudo dnf install ")
    finally:
        window.close()


def test_a_failure_offers_an_agent_until_the_next_run(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _run(window, "ninja -C b", "build", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "The build failed. F4 goes to the first error" and not window.fl_run.value and not window.fl_tests.value
        window.core.output.start("ninja -C b", "build")
        app.wait_until(lambda: not window.fl_build.value, 5)
        _run(window, "python -m pytest", "tests", "error")
        app.wait_until(lambda: window.fl_run.value and window.fl_tests.value, 5)
        _run(window, "python a.py", "run", "muted")
        app.wait_until(lambda: not window.fl_run.value, 5)
        assert window.fl_tests.value  # the tests still fail


def test_the_tests_failure_is_said_once_beside_a_docked_tests_panel(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert False\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))  # noqa: F811

    def dock():
        window._reveal_panel("tests")
        window.layout.auto_hidden = [each for each in window.layout.auto_hidden if each["name"] != "tests"]

    try:
        with prism.headless(window, timeout=30) as app:
            _run(window, "python -m pytest", "tests", "error")
            app.wait_until(lambda: window.fl_run.value and window.fl_tests.value, 5)  # one of them slides over the files
            _on_logic_thread(window, app, dock)
            _run(window, "python -m pytest", "tests", "error")
            app.wait_until(lambda: not window.fl_run.value, 5)
            assert window.fl_tests.value
    finally:
        window.close()


def test_a_program_that_failed_is_debugged_to_the_place(tmp_path):
    pytest.importorskip("debugpy")
    (tmp_path / "bad.py").write_text("def half(count):\n    return 10 / count\n\n\nhalf(0)\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))  # noqa: F811
    try:
        with prism.headless(window, timeout=60) as app:
            window._post(lambda: window._open("bad.py"))
            app.wait_until(lambda: window._path == "bad.py", 10)
            assert not window.fl_run_program.value
            window._post(window._runs.file)
            app.wait_until(lambda: window.fl_run.value and window.fl_run_program.value, 30)
            window.fl_run_debug.value += 1
            app.wait_until(lambda: window.core.debugger.state.status == "paused", 40)
            state = window.core.debugger.state
            assert "division by zero" in state.exception and state.frames[0].line == 1
            window._debug.chosen("Stop")
            app.wait_until(lambda: window.core.debugger.state.status == "ended", 20)
            _run(window, "something else", "run", "error")
            window._post(window._runs.not_in_terminal)
            _run(window, "something else", "run", "error")
            app.wait_until(lambda: not window.fl_run_program.value, 10)
    finally:
        window.close()


def test_a_tool_that_is_not_installed_is_named_beside_the_offer(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        said = "cargo is not installed: File > Set Up Tools says how to get it"
        _run(window, "cargo build", "build", "error", said)
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == said


def test_the_autotools_are_offered_as_a_command(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.failures.package_manager", lambda: "apt")
    with prism.headless(window, timeout=30) as app:
        _run(window, "autoreconf -i", "build", "error", "autoreconf is not installed: File > Set Up Tools says how to get it")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "autoreconf is not installed: sudo apt install autoconf automake libtool"
        assert window.fl_build_lacks.value == prism.has_terminal


def test_the_library_that_a_build_lacks_is_offered_as_a_command_to_read(window, monkeypatch):  # noqa: F811
    from candide.ui import failures

    typed = []
    monkeypatch.setattr(failures, "package_manager", lambda: "apt")
    monkeypatch.setattr(window._terminals, "type", lambda command: typed.append(command))
    with prism.headless(window, timeout=30) as app:
        _run(window, "meson setup build", "build", "error", 'meson.build:9:9: ERROR: Dependency "fmt" not found (tried pkg-config and cmake)')
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "fmt is not found: sudo apt install libfmt-dev" and window.fl_build_lacks.value
        window.fl_build_get.value += 1
        app.wait_until(lambda: typed == ["sudo apt install libfmt-dev"], 5)
        _run(window, "ninja -C b", "build", "error")
        app.wait_until(lambda: not window.fl_build_lacks.value, 5)
        assert window.fl_build_text.value.startswith("The build failed")


def test_what_no_package_has_is_said_with_its_page(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _run(window, "cmake -S . -B build", "build", "error", '  Could not find a package configuration file provided by "Zephyr" with any of')
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value.startswith("Zephyr is not found: https://docs.zephyrproject.org/") and not window.fl_build_lacks.value


def test_what_starts_a_program_of_a_board_is_offered(window, monkeypatch):  # noqa: F811
    typed = []
    monkeypatch.setattr(window._terminals, "type", lambda command: typed.append(command))
    with prism.headless(window, timeout=30) as app:
        said = "error: could not execute process `probe-rs run --chip RP2040 target/thumbv6m-none-eabi/debug/app` (never executed)"
        _run(window, "cargo run --bin app", "run", "error", said)
        app.wait_until(lambda: window.fl_run.value and window.fl_run_lacks.value, 5)
        assert window.fl_run_text.value == "probe-rs, which starts it, is not installed: cargo install --locked probe-rs-tools"
        window.fl_run_get.value += 1
        app.wait_until(lambda: typed == ["cargo install --locked probe-rs-tools"], 5)
        _run(window, "./app", "run", "error", "fatal error: fmt/core.h: No such file or directory")
        app.wait_until(lambda: not window.fl_run_lacks.value, 5)
        assert window.fl_run_text.value.startswith("The program failed")


def test_a_program_that_the_tests_start_is_offered(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.failures.which", lambda name: None if name in ("podman", "poetry") else f"/usr/bin/{name}")
    monkeypatch.setattr("candide.ui.failures.package_manager", lambda: "dnf")
    said = "\x1b[31mE   FileNotFoundError: [Errno 2] No such file or directory: '{}'\x1b[0m"
    with prism.headless(window, timeout=30) as app:
        _run(window, "python -m pytest", "tests", "error", said.format("podman"))
        app.wait_until(lambda: window.fl_tests_text.value == "podman is not installed: sudo dnf install podman" and window.fl_run_lacks.value, 5)
        _run(window, "python -m pytest", "tests", "error", said.format("poetry"))
        app.wait_until(lambda: window.fl_tests_text.value == "poetry is not installed: sudo dnf install poetry", 5)
        _run(window, "python -m pytest", "tests", "error", said.format("git"))  # there: it is a file that was not found
        app.wait_until(lambda: window.fl_tests_text.value.startswith("The tests failed") and not window.fl_run_lacks.value, 5)


def test_configure_says_itself_why_it_stops(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _run(window, "sh ./configure", "build", "error", "configure: error: \"yacc not found\"")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == 'configure says: "yacc not found"'


@pytest.mark.parametrize(("line", "shown"), [
    ("mk/check.mk:25: *** Run 'make sdk' to install the toolchain.  Stop.", "make says: Run 'make sdk' to install the toolchain"),
    ("make[1]: *** No rule to make target 'nope.c', needed by 'all'.  Stop.", "make says: No rule to make target 'nope.c', needed by 'all'"),
    ("make: *** [Makefile:2: all] Error 1", "The build failed"),
])
def test_make_says_itself_why_it_stops(window, line, shown):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _run(window, "make -j8", "build", "error", line)
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == shown


def test_the_browsers_that_tests_lack_are_offered(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        said = "to download new browsers: \u2551 \u2551 \u2551     pnpm exec playwright install    \u2551"
        _run(window, "pnpm run test", "build", "error", said)
        app.wait_until(lambda: window.fl_build.value and window.fl_build_lacks.value, 5)
        assert window.fl_build_text.value == "Playwright's browsers are not on this computer: pnpm exec playwright install"
        _run(window, "python -m pytest", "tests", "error", said.replace("pnpm exec ", ""))
        app.wait_until(lambda: window.fl_run.value and window.fl_run_lacks.value, 5)
        assert window.fl_run_text.value == "Playwright's browsers are not on this computer: playwright install"


def test_the_ansible_collection_that_tests_lack_is_named(window):  # noqa: F811
    lacks = "E   ModuleNotFoundError: No module named 'ansible_collections.community.internal_test_tools'"
    with prism.headless(window, timeout=30) as app:
        _run(window, "python -m pytest", "tests", "error", lacks)
        app.wait_until(lambda: window.fl_run.value and "collection" in window.fl_run_text.value, 5)
        assert window.fl_run_text.value == "The tests need the Ansible collection community.internal_test_tools" and not window.fl_run_lacks.value
        (window.core.workspace.root / "requirements.yml").write_text("collections:\n  - community.internal_test_tools\n")
        _run(window, "python -m pytest", "tests", "error", lacks)
        app.wait_until(lambda: window.fl_run_lacks.value, 5)
        assert window.fl_run_text.value.endswith("community.internal_test_tools: ansible-galaxy collection install community.internal_test_tools")


def test_the_file_that_names_a_compiler_that_is_not_there_opens(window):  # noqa: F811
    root = window.core.workspace.root
    (root / "sparc.ini").write_text("[binaries]\nc = '/opt/none/sparc-rtems-gcc'\n")
    with prism.headless(window, timeout=30) as app:
        _run(window, "meson setup build --cross-file=sparc.ini", "build", "error", "meson.build:1:0: ERROR: Unknown compiler(s): [['/opt/none/sparc-rtems-gcc']]")
        app.wait_until(lambda: window.fl_build.value and window.fl_build_named.value, 5)
        assert window.fl_build_text.value == "The compiler /opt/none/sparc-rtems-gcc, which sparc.ini names, is not there"
        assert window.fl_build_file.text == "Open sparc.ini" and not window.fl_build_lacks.value
        window.fl_build_file.value += 1
        app.wait_until(lambda: window.current_path == "sparc.ini", 5)
        _run(window, "meson setup build", "build", "error", "meson.build:3:6: ERROR: Include dir /opt/bcc does not exist.")
        app.wait_until(lambda: window.fl_build_text.value == "The build could not be set up: Include dir /opt/bcc does not exist.", 5)
        _run(window, "cmake -S . -B b", "build", "error", "CMake Error: CMAKE_C_COMPILER not set, after EnableLanguage")
        app.wait_until(lambda: window.fl_build_text.value == "The build could not be set up: CMAKE_C_COMPILER not set, after EnableLanguage", 5)
        _run(window, "ninja -C b", "build", "error")
        app.wait_until(lambda: not window.fl_build_named.value, 5)


def test_a_build_that_fails_in_an_old_library_updates_it_then_builds(meson_window, monkeypatch):  # noqa: F811
    window = meson_window
    wrap = window.core.workspace.root / "subprojects" / "catch2.wrap"
    wrap.parent.mkdir()
    write = lambda version: wrap.write_text(f"[wrap-file]\ndirectory = Catch2-{version}\nwrapdb_version = {version}-1\n")  # noqa: E731
    write("3.2.0")
    ran, newest = [], ["3.2.0"]

    def run(command, /, worker=None, **given):
        ran.append(command)
        done = Future()
        done.set_result(RunResult(command, 0, False, 0.1))
        return done

    real = window.core.commands.run
    update = lambda **given: (ran.append(given["name"]), write(newest[0]), {})[2]  # noqa: E731
    monkeypatch.setattr(window.core.commands, "run", lambda name, /, **given: update(**given) if name == "meson.wrap_update" else real(name, **given))
    monkeypatch.setattr(window, "_run_command", run)
    with prism.headless(window, timeout=30) as app:
        _run(window, "ninja -C b", "build", "error", "../subprojects/Catch2-3.2.0/src/a.hpp:47:14: \x1b[31merror: \x1b[mno type")
        app.wait_until(lambda: window.fl_build.value and window.fl_build_old.value, 5)
        assert window.fl_build_text.value == "The build failed in catch2 3.2.0-1, a library in subprojects/: a newer one may compile"
        window.fl_build_update.value += 1
        app.wait_until(lambda: window.status.value == "catch2 3.2.0-1 is the newest there is on WrapDB", 5)
        assert ran == ["catch2"]
        newest[0] = "3.16.1"
        window.fl_build_update.value += 1
        app.wait_until(lambda: ran == ["catch2", "catch2", "meson.reconfigure", "meson.build"], 5)
        _run(window, "ninja -C b", "build", "error", "../src/a.cpp:1:1: error: mine")
        app.wait_until(lambda: not window.fl_build_old.value, 5)


def test_old_c_that_a_new_compiler_refuses_is_built_as_it_was_written(meson_window, monkeypatch):  # noqa: F811
    window, ran = meson_window, []

    def run(command, /, worker=None, **given):
        ran.append((command, given))
        done = Future()
        done.set_result(RunResult(command, 0, False, 0.1))
        return done

    monkeypatch.setattr(window, "_run_command", run)
    with prism.headless(window, timeout=30) as app:
        _run(window, "ninja -C b", "build", "error", "../a.c:4:7: \x1b[31merror: \x1b[mtoo many arguments to function \u2018f\u2019; expected 0, have 2")
        app.wait_until(lambda: window.fl_build.value and window.fl_build_c.value, 5)
        assert window.fl_build_text.value.startswith("This C is older than C23") and window.fl_build_allow.text == "Build as C17"
        window.fl_build_allow.value += 1
        app.wait_until(lambda: len(ran) == 2, 5)
        assert ran == [("meson.configure_all", {"values": {"c_std": "gnu17"}}), ("meson.build", {})]
        _run(window, "ninja -C b", "build", "error", "../a.c:4:7: error: mine")
        app.wait_until(lambda: not window.fl_build_c.value, 5)


def test_a_program_that_comes_with_a_package_is_installed_in_the_projects_environment(window, monkeypatch):  # noqa: F811
    if window._python is None:
        pytest.skip("no Python plugin here")
    monkeypatch.setattr(window._python, "bringing", lambda name: "uv pip install --python .venv shiboken6_generator" if name == "shiboken6" else "")
    with prism.headless(window, timeout=30) as app:
        _run(window, "meson setup build", "build", "error", "meson.build:9:9: ERROR: Program 'shiboken6' not found or not executable")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "shiboken6 is not found: uv pip install --python .venv shiboken6_generator"


def test_what_comes_with_an_environment_that_is_not_made_offers_to_make_it(window, monkeypatch):  # noqa: F811
    if window._python is None:
        pytest.skip("no Python plugin here")
    monkeypatch.setattr(window._python._envs, "project", lambda: PythonProject(package=True, builders=("scikit-build-core", "pybind11>=3.0")))
    monkeypatch.setattr("candide.ui.failures.package_manager", lambda: "dnf")
    lines = {"pybind11": "is not found: it comes with the project's Python environment, which is not made yet", "MbedTLS": "is not found: sudo dnf install 'cmake(MbedTLS)'"}
    with prism.headless(window, timeout=30) as app:
        for name, said in lines.items():
            _on_logic_thread(window, app, lambda: window._offers.withdraw("python.environment"))  # done before the next failure: what is shown late is the last one
            _run(window, "cmake -S . -B b", "build", "error", f'  Could not find a package configuration file provided by "{name}" with any')
            app.wait_until(lambda: window.fl_build_text.value == f"{name} {said}", 5)
            assert ("python.environment" in window._offers._waiting) == (name == "pybind11")


def test_an_agents_own_failure_is_not_offered(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        caller = CALLER.set(1)
        try:
            _run(window, "ninja -C b", "build", "error")
        finally:
            CALLER.reset(caller)
        _run(window, "python a.py", "run", "error")
        app.wait_until(lambda: window.fl_run.value, 5)
        assert not window.fl_build.value


def _asked(window, app):  # noqa: F811
    _run(window, "ninja -C b", "build", "error")
    app.wait_until(lambda: window.fl_build.value, 5)
    window.fl_build_ask.value += 1
    app.wait_until(lambda: window.ag_popup.open, 5)


def test_the_user_reads_and_changes_what_the_agent_is_told(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _asked(window, app)
        assert window.ag_issue.value == "To repair: The build failed" and window.ag_place.value == "This folder"
        assert "> $ ninja -C b" in window.ag_task.value and "> a.txt:1: error: bad" in window.ag_task.value
        window.ag_task.value = "only this"
        _start_session(window, app)
        app.wait_until(lambda: "only this" in window.ag_transcript.text, 10)
        assert "ninja" not in window.ag_transcript.text


def test_the_open_conversation_can_take_it(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, window._agents._plus)
        running = _start_session(window, app)
        app.wait_until(lambda: running.session is not None, 10)
        window.core.agents.set_auto(running.id, True)
        _asked(window, app)
        assert not window.ag_new_auto.value
        assert window.ag_agent.value.endswith("(goes on)") and "Fake" in window.ag_agent.options
        window.ag_task.value = "go on then"
        window.ag_start.value += 1
        app.wait_until(lambda: "go on then" in window.ag_transcript.text, 10)
        assert not running.session.auto  # as the popup said: what a program printed may ask for anything
        assert not window.ag_auto.value
        assert [each.id for each in window.core.agents.running()] == [running.id]
        _on_logic_thread(window, app, window._agents._plus)
        assert window.ag_agent.options == ["Fake"]


@pytest.fixture
def tested(window, tmp_path):  # noqa: F811
    """The same project with tests, opened once they are written."""
    window.close()
    (tmp_path / "test_one.py").write_text("def test_bad():\n    assert 1 == 2\n\n\ndef test_other():\n    assert 'x' == 'other'\n")
    again = build_window(open_workspace(tmp_path))
    yield again
    again.close()


def test_one_failed_test_is_given_with_what_pytest_printed_about_it(tested):
    menus = []
    with prism.headless(tested, timeout=60) as app:
        tested._post(tested._tests.run)
        app.wait_until(lambda: "2 failed" in tested.tests_summary.value and tested.tests_idle.value, 30)
        file = tested.tests_source.root_at(0)
        for row in (file, tested.tests_source.child_at(file, 0)):
            tested.tests_rows.selected = row
            _on_logic_thread(tested, app, lambda: menus.append(tested._tests._menu()))
        assert ["Ask an agent\u2026" in menu for menu in menus] == [False, True]  # a file: which of its tests?
        tested._post(lambda: tested._tests._chosen("Ask an agent\u2026"))
        app.wait_until(lambda: tested.ag_popup.open, 5)
        told = tested.ag_task.value
        assert "assert 1 == 2" in told and "other" not in told and "pytest test_one.py::test_bad" in told


def test_the_agent_is_told_which_files_changed_since_it_last_worked(window, tmp_path):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = window._git
        assert side.git is not None
        (tmp_path / "before.txt").write_text("already modified when it worked\n")
        start = window.core.output.start("ninja -C b", "build")
        app.wait_until(lambda: "build" in window._failures._began, 5)
        window._failures._began["build"][1].result(10)
        window.core.output.finish(start, "done", "muted")
        app.wait_until(lambda: window._failures._good.get(("build", "ninja -C b")), 5)
        (tmp_path / "after.txt").write_text("the cause\n")
        _asked(window, app)
        told = window.ag_task.value
        assert "The same command worked before" in told and "> 'after.txt'" in told and "before.txt" not in told


def test_the_problems_of_a_file_are_given_to_an_agent(window):  # noqa: F811
    facts = [Fact("diagnostic", Location("a.py", Range(Position(n, 0), Position(n, 0))), "test", None, f"m{n}") for n in (0, 1)]
    with prism.headless(window, timeout=30) as app:
        window.core.facts.replace("test", "a.py", facts)
        source = window.problems_source
        app.wait_until(lambda: len(source.all()) == 2, 5)
        window._post(lambda: window.problems.reveal(source.root_at(0)))
        app.wait_until(lambda: window.problems.selected == source.root_at(0), 5)
        assert window._marks.problems_menu_items()[-1] == "Ask an agent\u2026"
        window._post(lambda: window._marks.problems_menu_choice("Ask an agent\u2026"))
        app.wait_until(lambda: window.ag_popup.open, 5)
        assert window.ag_issue.value == "To repair 2 problems"
        assert "> a.py:1:1: note: m0\n> a.py:2:1: note: m1" in window.ag_task.value


@pytest.fixture
def in_git(tmp_path):
    """A repository with a test that passes."""
    (tmp_path / "test_one.py").write_text("from code_of import two\n\n\ndef test_two():\n    assert two() == 2\n")
    (tmp_path / "code_of.py").write_text("def two():\n    return 2\n")
    for argv in (["init", "-q"], ["config", "user.name", "Ada"], ["config", "user.email", "ada@example.com"], ["add", "-A"], ["commit", "-qm", "one"]):
        subprocess.run(["git", *argv], cwd=tmp_path, check=True, capture_output=True)
    Trust().trust(tmp_path)
    return tmp_path


def _ran(window, app, summary):  # noqa: F811
    window._post(window._tests.run)
    app.wait_until(lambda: window.tests_summary.value == summary and window.tests_idle.value, 30)


def test_a_failed_test_is_given_with_what_changed_since_it_passed_in_an_earlier_window(window, in_git, monkeypatch):  # noqa: F811
    window.close()
    first = build_window(open_workspace(in_git))
    with prism.headless(first, timeout=60) as app:
        _ran(first, app, "1 passed")
        key = ("test", "python -m pytest test_one.py::test_two")
        app.wait_until(lambda: first._failures._good.get(key), 10)
        app.wait_until(lambda: "test_two" in _text(in_git / ".candide" / "last_good.kept"), 10)
    first.close()
    (in_git / "code_of.py").write_text("def two():\n    return 22222\n")
    again = build_window(open_workspace(in_git))
    asked = []
    monkeypatch.setattr(again._failures, "_give", lambda task, *_, **__: asked.append(task))
    with prism.headless(again, timeout=60) as app:
        _ran(again, app, "1 failed")
        again._post(lambda: again._tests._ask_about(again._tests._known()["test_one.py::test_two"]))
        app.wait_until(lambda: asked, 10)
        assert "worked before" in asked[0].prompt and "> 'code_of.py'" in asked[0].prompt and "'test_one.py'" not in asked[0].prompt
    again.close()


def _text(file):
    return file.read_text() if file.exists() else ""


def test_a_script_that_fails_before_the_packages_are_there_says_so(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts": {"build": "webpack"}, "devDependencies": {"webpack": "5"}}')
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=30) as app:
            app.wait_until(lambda: next(iter(window._offers._waiting), "") == "node.packages", 20)
            _run(window, "npm run build", "build", "error", "sh: line 1: webpack: command not found")
            app.wait_until(lambda: window.fl_build.value, 5)
            assert window.fl_build_text.value == "The project's packages are not installed: npm install"
    finally:
        window.close()


@pytest.mark.parametrize(("command", "lines", "expected"), [
    ("yarn install", ["error Invariant Violation: could not find a copy of vite"], "The packages are not installed. yarn says: Invariant Violation: could not find a copy of vite"),
    ("npm install", ["npm error code 1", "npm error path /p/node_modules/canvas", "npm error command failed"], "The packages are not installed: the install script of canvas failed"),
    ("npm run build", ["error during build:", "  Build failed with 1 error:", "", '  [MISSING_EXPORT] "b" is not exported by "src/b.ts".'], 'The build says: "b" is not exported by "src/b.ts".'),
])
def test_what_stopped_the_tools_of_javascript_is_said(window, command, lines, expected):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        run = window.core.output.start(command, "build")
        window.core.output.write(run, lines)
        window.core.output.finish(run, "exited with code 1", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == expected
