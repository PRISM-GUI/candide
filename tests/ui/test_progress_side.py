"""The bar of the status bar while something is built or tested."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def _shown(window):
    return window.pb_there.value and ("busy" if window.pb_bar.busy else (window.pb_text.value, round(window.pb_bar.value, 2)))


def test_the_bar_follows_the_build_and_goes_with_it(window):
    output = window.core.output
    with prism.headless(window, timeout=20) as app:
        run = output.start("ninja")
        app.wait_until(lambda: _shown(window) == "busy", 5)
        output.write(run, ["[30/120] Compiling a.o"])
        app.wait_until(lambda: _shown(window) == ("30 of 120", 0.25), 5)
        output.write(run, ["a warning"])
        output.write(run, ["[60/120] Compiling b.o"])
        app.wait_until(lambda: _shown(window) == ("60 of 120", 0.5), 5)
        output.finish(run, "done")
        app.wait_until(lambda: not window.pb_there.value, 5)


def test_of_two_at_once_the_last_begun_is_shown_then_the_other(window):
    output = window.core.output
    with prism.headless(window, timeout=20) as app:
        build, tests = output.start("ninja"), output.start("pytest", channel="tests")
        output.write(build, ["[30/120] a"])
        output.write(tests, ["tests/test_a.py ..F    [ 40%]"])
        app.wait_until(lambda: _shown(window) == ("40 %", 0.4), 5)
        output.finish(tests, "done")
        app.wait_until(lambda: _shown(window) == ("30 of 120", 0.25), 5)
        output.finish(build, "done")
        app.wait_until(lambda: not window.pb_there.value, 5)


def test_a_program_that_runs_has_no_bar(window):
    output = window.core.output
    with prism.headless(window, timeout=20) as app:
        program, build = output.start("app", channel="run"), output.start("ninja")
        app.wait_until(lambda: window.pb_there.value, 5)
        output.finish(build, "done")
        app.wait_until(lambda: not window.pb_there.value, 5)
        output.finish(program, "done")


def test_a_window_opened_during_a_build_shows_how_far_it_is(tmp_path):
    core = open_workspace(tmp_path)
    core.output.finish(core.output.start("pytest", channel="tests"), "done")
    run = core.output.start("ninja")
    core.output.write(run, ["[30/120] Compiling a.o"])
    window = build_window(core)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: _shown(window) == ("30 of 120", 0.25), 5)
            core.output.finish(run, "done")
            app.wait_until(lambda: not window.pb_there.value, 5)
    finally:
        window.close()


def test_what_is_said_of_a_finished_build_does_not_bring_the_bar_back(window):
    output = window.core.output
    with prism.headless(window, timeout=20) as app:
        first, second = output.start("ninja"), output.start("ninja -C other")
        app.wait_until(lambda: window.pb_there.value, 5)
        output.finish(first, "done")
        output.write(first, ["Next, once this is done: ninja test"])
        output.finish(second, "done")
        app.wait_until(lambda: not window.pb_there.value, 5)


def test_of_two_builds_begun_before_the_window_the_older_is_followed_once_it_says_more(tmp_path):
    core = open_workspace(tmp_path)
    older, newer = core.output.start("ninja"), core.output.start("ninja -C other")
    window = build_window(core)
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: _shown(window) == "busy", 5)
            core.output.finish(newer, "done")
            core.output.write(older, ["[30/120] Compiling a.o"])
            app.wait_until(lambda: _shown(window) == ("30 of 120", 0.25), 5)
            core.output.finish(older, "done")
            app.wait_until(lambda: not window.pb_there.value, 5)
    finally:
        window.close()
