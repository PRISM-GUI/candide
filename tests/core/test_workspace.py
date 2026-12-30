import os
import pathlib
import sys
import threading
import time

import pytest

from candide.core.workspace import BuildFolder, Workspace, _Listing, _nobody_looks_into, is_library, project_python


def test_files_skip_vcs_caches_and_build_folders(tmp_path: pathlib.Path):
    (tmp_path / "a.py").write_text("")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.py").write_text("")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "c.pyc").write_text("")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "d.py").write_text("")
    (tmp_path / "builddir" / "meson-info").mkdir(parents=True)
    (tmp_path / "builddir" / "out.o").write_text("")

    assert Workspace(tmp_path).files() == ["a.py", "sub/b.py"]


def test_folders_are_listed_empty_or_not_but_those_nobody_looks_into(tmp_path: pathlib.Path):
    for folder in ("empty", "sub/deep", ".git/refs", "__pycache__", "env/lib", "builddir/meson-info"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "env" / "pyvenv.cfg").write_text("")
    (tmp_path / "sub" / "b.py").write_text("")

    workspace = Workspace(tmp_path)
    assert workspace.folders() == ["empty", "sub", "sub/deep"]
    assert workspace.files() == ["sub/b.py"]


@pytest.mark.timeout(30)
def test_a_folder_made_and_removed_while_watching_is_told(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    workspace.observe(seen.append)
    workspace.watch()
    try:
        assert workspace.folders() == []
        deadline = time.monotonic() + 4
        while not seen and time.monotonic() < deadline:
            (tmp_path / "new").mkdir(exist_ok=True)
            time.sleep(0.1)
        assert workspace.folders() == ["new"]
        time.sleep(0.5)  # what comes and goes within a moment is not told on a Mac
        (tmp_path / "new").rmdir()
        gone_by = time.monotonic() + 15  # its own time: a slow first event left the second almost none
        while workspace.folders() and time.monotonic() < gone_by:
            time.sleep(0.05)
        assert workspace.folders() == []
    finally:
        workspace.stop()


@pytest.mark.timeout(10)
def test_a_new_file_is_reported_by_watch(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    workspace.observe(seen.append)
    workspace.watch()
    try:
        deadline = time.monotonic() + 8
        while not seen and time.monotonic() < deadline:
            (tmp_path / "new.py").write_text("x = 1")
            time.sleep(0.1)
    finally:
        workspace.stop()

    assert any("new.py" in paths for paths in seen)


@pytest.mark.timeout(10)
def test_ignored_folders_are_not_reported_by_watch(tmp_path: pathlib.Path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / "builddir" / "meson-info").mkdir(parents=True)
    (tmp_path / "builddir" / "meson-info" / "intro.json").write_text("{}")
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    workspace.observe(seen.append)
    workspace.watch()
    try:
        deadline = time.monotonic() + 8
        while (
            not any("keep.py" in paths for paths in seen)
            and time.monotonic() < deadline
        ):
            (tmp_path / ".venv" / "x.py").write_text("x")
            (tmp_path / "builddir" / "out.o").write_text("o")
            (tmp_path / "keep.py").write_text("k")
            time.sleep(0.1)
    finally:
        workspace.stop()

    assert any("keep.py" in paths for paths in seen)
    assert not any(
        path.startswith((".venv/", "builddir/")) for paths in seen for path in paths
    )


@pytest.mark.timeout(10)
def test_a_raising_observer_does_not_stop_the_watcher(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []

    def explode(paths: set[str]) -> None:
        raise RuntimeError("boom")

    workspace.observe(explode)
    workspace.observe(seen.append)
    workspace.watch()
    try:
        deadline = time.monotonic() + 4
        while (
            not any("new.py" in paths for paths in seen) and time.monotonic() < deadline
        ):
            (tmp_path / "new.py").write_text("x = 1")
            time.sleep(0.1)
    finally:
        workspace.stop()

    assert any("new.py" in paths for paths in seen)


def test_watch_twice_keeps_one_thread(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    workspace.watch()
    try:
        thread = workspace._thread
        workspace.watch()
        assert workspace._thread is thread
    finally:
        workspace.stop()


@pytest.mark.timeout(10)
def test_a_project_that_cannot_be_watched_lists_its_files_afresh(tmp_path, monkeypatch):
    """Nothing would say the list is stale, so each ask walks."""
    import prism

    def refuse(*_args, **_how):
        raise OSError("this project cannot be watched")

    monkeypatch.setattr(prism, "watch", refuse)
    (tmp_path / "a.py").write_text("")
    workspace = Workspace(tmp_path)
    workspace.watch()
    assert workspace.files() == ["a.py"]
    (tmp_path / "b.py").write_text("")
    _until(lambda: workspace.files() == ["a.py", "b.py"], 2)


def test_active_build_starts_empty_and_notifies_on_change(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[BuildFolder | None] = []
    workspace.observe_build(seen.append)
    folder = BuildFolder(tmp_path / "builddir", "builddir", None, [])

    assert workspace.active_build is None

    workspace.set_active_build(folder)
    assert workspace.active_build is folder

    workspace.set_active_build(None)
    assert seen == [folder, None]


def test_observe_build_returns_an_unsubscribe(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[BuildFolder | None] = []
    unsubscribe = workspace.observe_build(seen.append)
    folder = BuildFolder(tmp_path / "builddir", "builddir", None, [])

    workspace.set_active_build(folder)
    unsubscribe()
    workspace.set_active_build(None)

    assert seen == [folder]


def test_observe_returns_an_unsubscribe(tmp_path: pathlib.Path):
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    unsubscribe = workspace.observe(seen.append)

    unsubscribe()
    unsubscribe()

    assert workspace._observers == []
    assert seen == []


@pytest.mark.timeout(15)
def test_the_facts_database_is_skipped_by_files_and_the_watcher(
    tmp_path: pathlib.Path,
):
    from candide.core.core import open_workspace
    from candide.core.facts import Fact
    from candide.core.location import Location, Position, Range

    (tmp_path / "a.py").write_text("")
    core = open_workspace(tmp_path)
    seen: list[set[str]] = []
    try:
        core.facts.replace(
            "test",
            "a.py",
            [
                Fact(
                    kind="note",
                    location=Location("a.py", Range(Position(0, 0), Position(0, 0))),
                    source="test",
                    version=1,
                )
            ],
        )
        core.workspace.observe(seen.append)

        deadline = time.monotonic() + 8
        while not seen and time.monotonic() < deadline:
            (tmp_path / "keep.py").write_text("x = 1")
            (tmp_path / ".candide" / "junk").write_text("data")
            time.sleep(0.1)

        files = core.workspace.files()
        assert not [path for path in files if path.startswith(".candide/")]
        assert any("keep.py" in batch for batch in seen)
        assert all(
            not path.startswith(".candide/") for batch in seen for path in batch
        )
    finally:
        core.close()


@pytest.mark.timeout(10)
def test_while_watching_the_list_is_read_once_and_follows_changes(tmp_path, monkeypatch):
    from candide.core import workspace as module

    walks = []
    walk = module._walk
    monkeypatch.setattr(module, "_walk", lambda root: walks.append(root) or walk(root))
    (tmp_path / "a.py").write_text("")
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    workspace.observe(seen.append)
    workspace.watch()
    try:
        assert workspace.files() == ["a.py"]
        assert workspace.files() == ["a.py"]
        assert len(walks) == 1
        deadline = time.monotonic() + 8
        while not seen and time.monotonic() < deadline:
            (tmp_path / "b.py").write_text("")
            time.sleep(0.1)
        assert workspace.files() == ["a.py", "b.py"]
    finally:
        workspace.stop()


def test_a_virtualenv_of_any_name_is_skipped(tmp_path: pathlib.Path):
    (tmp_path / "a.py").write_text("")
    (tmp_path / "env3.12" / "lib").mkdir(parents=True)
    (tmp_path / "env3.12" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (tmp_path / "env3.12" / "lib" / "site.py").write_text("")

    assert Workspace(tmp_path).files() == ["a.py"]


def _venv(root: pathlib.Path, name: str) -> pathlib.Path:
    folder = root / name
    (folder / "bin").mkdir(parents=True)
    (folder / "pyvenv.cfg").write_text("home = /usr/bin\n")
    python = folder / "bin" / "python"
    python.write_text("")
    return python


def test_the_project_python_is_the_virtualenv_in_the_root_whatever_its_name(tmp_path: pathlib.Path):
    python = _venv(tmp_path, "env")

    assert project_python(tmp_path) == python


def test_the_project_python_prefers_dot_venv_among_several(tmp_path: pathlib.Path):
    _venv(tmp_path, "aaa")
    python = _venv(tmp_path, ".venv")

    assert project_python(tmp_path) == python


def test_the_project_python_is_candides_own_without_a_virtualenv(tmp_path: pathlib.Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "plain").mkdir()  # a folder without pyvenv.cfg is no virtualenv

    assert project_python(tmp_path) == pathlib.Path(sys.executable)


def test_a_virtualenv_without_its_python_is_skipped(tmp_path: pathlib.Path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("")
    python = _venv(tmp_path, "other")

    assert project_python(tmp_path) == python


def test_a_library_file_is_outside_the_root_or_in_a_virtualenv_or_in_site_packages(tmp_path: pathlib.Path):
    root = tmp_path / "project"
    (root / "env" / "lib").mkdir(parents=True)
    (root / "env" / "pyvenv.cfg").write_text("")
    (root / "src").mkdir()
    (root / "vendor" / "site-packages").mkdir(parents=True)
    outside = tmp_path / "os.py"

    assert is_library(root, str(outside))
    assert is_library(root, "env/lib/api.py")
    assert is_library(root, str(root / "env" / "lib" / "api.py"))
    assert is_library(root, "vendor/site-packages/api.py") and is_library(root, "node_modules/.pnpm/vitest@5/node_modules/vitest/index.js")
    assert not is_library(root, "src/main.py")
    assert not is_library(root, str(root / "src" / "main.py"))


def test_an_agents_worktree_uses_its_projects_virtualenv(tmp_path: pathlib.Path):
    python = _venv(tmp_path, ".venv")
    worktree = tmp_path / ".candide" / "worktrees" / "fix"
    worktree.mkdir(parents=True)
    assert project_python(worktree) == python
    own = _venv(worktree, "env")
    assert project_python(worktree) == own


def test_a_cmake_build_folder_is_skipped_whatever_its_name(tmp_path: pathlib.Path):
    (tmp_path / "CMakeLists.txt").write_text("")
    (tmp_path / "out" / "src").mkdir(parents=True)
    (tmp_path / "out" / "CMakeCache.txt").write_text("")
    (tmp_path / "out" / "src" / "a.o").write_text("")
    assert Workspace(tmp_path).files() == ["CMakeLists.txt"]


@pytest.fixture
def told(tmp_path):
    """Starts to watch, once the test has made its files; what is told since."""
    workspace, paths = Workspace(tmp_path), []
    workspace.observe(paths.append)

    def start(after: str = "ready.txt") -> list[set[str]]:
        """Once a change is seen, so that all that come next are."""
        workspace.files()
        workspace.watch()
        workspace.files()
        _until(lambda: (tmp_path / after).write_text(str(time.time())) and any(after in each for each in paths))
        time.sleep(1.5 if sys.platform == "darwin" else 0.3)  # a slow Mac tells it twice
        paths.clear()
        return paths

    start.workspace = workspace
    yield start
    workspace.stop()


def _until(done, seconds: float = 8) -> None:
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_what_a_build_writes_is_not_told(tmp_path, told):
    build = tmp_path / "build" / "src" / "deep"
    build.mkdir(parents=True)
    (tmp_path / "build" / "CMakeCache.txt").write_text("")
    paths = told()
    for number in range(300):
        (build / f"{number}.o").write_text("")
    (tmp_path / "a.py").write_text("")
    _until(lambda: paths)
    assert paths == [{"a.py"}]


def test_the_files_of_a_folder_that_goes_are_told_one_by_one(tmp_path, told):
    (tmp_path / "src" / "deep").mkdir(parents=True)
    (tmp_path / "src" / "deep" / "a.py").write_text("")
    paths = told()
    (tmp_path / "src").rename(tmp_path / "lib")
    _until(lambda: "lib/deep/a.py" in set().union(*paths))
    assert {"src", "src/deep", "src/deep/a.py", "lib", "lib/deep"} <= set().union(*paths)


def test_many_files_that_come_together_are_told_together(tmp_path, told):
    paths = told()
    for number in range(500):
        (tmp_path / f"{number}.py").write_text("")
    _until(lambda: len(set().union(*paths)) == 500)
    assert len(paths) < 6


def test_changes_the_system_lost_are_found_by_their_time(tmp_path, told):
    (tmp_path / "src").mkdir()
    for name in ("src/old.py", "src/new.py", "beside.py"):
        (tmp_path / name).write_text("")
    paths = told()
    old = time.time() - 60
    os.utime(tmp_path / "src/old.py", (old, old))
    time.sleep(2 if sys.platform == "darwin" else 0.3)  # a Mac tells later what was written
    paths.clear()
    told.workspace._told.put([(str(tmp_path.resolve() / "src"), "rescan")])
    _until(lambda: paths)
    assert paths == [{"src/new.py"}]


@pytest.mark.timeout(10)
def test_the_files_are_ready_when_a_change_is_told(tmp_path, monkeypatch):
    """Whoever is told, the window, does not walk the project itself."""
    from candide.core import workspace as module

    walkers, tree = [], module._walk
    monkeypatch.setattr(module, "_walk", lambda root: walkers.append(threading.current_thread()) or tree(root))
    workspace = Workspace(tmp_path)
    seen: list[set[str]] = []
    workspace.observe(seen.append)
    workspace.watch()
    try:
        workspace.files()
        deadline = time.monotonic() + 8
        while not seen and time.monotonic() < deadline:
            (tmp_path / "b.py").write_text("")
            time.sleep(0.1)
        workspace.files()
        assert threading.current_thread() not in walkers[1:]
    finally:
        workspace.stop()


def test_sources_built_in_place_stay_in_the_project(tmp_path: pathlib.Path, told):
    (tmp_path / "x").mkdir()
    for name in ("CMakeLists.txt", "CMakeCache.txt", "a.cpp"):
        (tmp_path / "x" / name).write_text("")
    assert "x/a.cpp" in Workspace(tmp_path).files()
    paths = told()
    (tmp_path / "x" / "a.cpp").write_text("int a;")
    _until(lambda: paths)
    assert paths == [{"x/a.cpp"}]


def test_a_folder_that_becomes_a_build_folder_is_told(tmp_path: pathlib.Path, told):
    """Else the files listed before stay in the project for ever."""
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "a.o").write_text("")
    paths = told()
    assert "build/a.o" in told.workspace.files()
    (tmp_path / "build" / "CMakeCache.txt").write_text("")
    _until(lambda: "build/a.o" in set().union(*paths))
    assert "build/a.o" not in told.workspace.files()


def test_a_file_made_while_the_watching_starts_is_seen(tmp_path, monkeypatch):
    import prism

    real = prism.watch

    def late(*args, **how):
        (tmp_path / "late.py").write_text("x\n")
        return real(*args, **how)

    monkeypatch.setattr(prism, "watch", late)
    workspace = Workspace(tmp_path)
    changed = threading.Event()
    workspace.observe(lambda paths: changed.set() if "late.py" in paths else None)
    workspace._listed = _Listing([], [])  # before the file was made
    workspace.watch()
    try:
        assert changed.wait(5)
        assert workspace.files() == ["late.py"]
    finally:
        workspace.stop()


def test_those_who_ask_together_wait_for_one_walk(tmp_path, monkeypatch):
    from candide.core import workspace as module

    (tmp_path / "a.py").write_text("")
    walks, walk = [], module._walk
    monkeypatch.setattr(module, "_walk", lambda root: (walks.append(1), time.sleep(0.2), walk(root))[2])
    workspace = Workspace(tmp_path)
    workspace._thread = threading.current_thread()  # as while watching
    found = []
    askers = [threading.Thread(target=lambda: found.append(workspace.files())) for _ in range(5)]
    for each in askers:
        each.start()
    for each in askers:
        each.join()
    assert found == [["a.py"]] * 5 and len(walks) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="links need a right there")
def test_a_link_to_a_folder_is_neither_listed_nor_followed(tmp_path: pathlib.Path):
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "a.py").write_text("")
    (tmp_path / "linked").symlink_to(tmp_path / "real")
    (tmp_path / "up").symlink_to(tmp_path)
    (tmp_path / "round").symlink_to(tmp_path / "round")
    (tmp_path / "one.py").symlink_to(tmp_path / "real" / "a.py")
    workspace = Workspace(tmp_path)
    assert workspace.files() == ["one.py", "real/a.py", "round"] and workspace.folders() == ["real"]


def test_an_arduino_build_folder_is_skipped(tmp_path):
    (tmp_path / "blink.ino").write_text("")
    (tmp_path / "build" / "arduino" / "sketch").mkdir(parents=True)
    (tmp_path / "build" / "arduino" / "build.options.json").write_text("{}")
    (tmp_path / "build" / "arduino" / "sketch" / "blink.ino.cpp").write_text("")
    assert Workspace(tmp_path).files() == ["blink.ino"]


@pytest.mark.parametrize("path", ["//server/share/a.cpp", "\\\\server\\share\\a.cpp"], ids=["slashes", "backslashes"])
def test_a_file_of_another_computer_is_a_librarys_without_asking_that_computer(tmp_path, monkeypatch, path):
    monkeypatch.setattr(pathlib.Path, "resolve", lambda *_a, **_k: pytest.fail("the disk was asked"))
    assert is_library(tmp_path, path)


def test_what_vivado_writes_beside_its_project_is_skipped(tmp_path):
    for path in ("a/adc.xpr", "a/adc.srcs/top.vhd", "a/adc.runs/impl_1/rundef.js", "a/adc.cache/x", "a/other.runs/kept", "db/kept"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).touch()
    assert Workspace(tmp_path).files() == ["a/adc.srcs/top.vhd", "a/adc.xpr", "a/other.runs/kept", "db/kept"]
    assert _nobody_looks_into(str(tmp_path / "a" / "adc.runs")) and not _nobody_looks_into(str(tmp_path / "a" / "other.runs"))
