import pathlib
import threading

from candide.core.output import Output
from candide.plugins.meson_jobs import Jobs


class _Missing:
    def run(self, argv, cwd, on_line):
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    def read_text(self, path):
        return None


def test_a_command_that_cannot_start_ends_cleanly_and_says_why(tmp_path):
    output = Output()
    events = []
    output.observe(events.append)
    before = threading.active_count()
    finished = Jobs(_Missing(), output).run("builddir", ["meson", "compile"], tmp_path, cancellable=True)
    assert finished.exit_code == -1
    assert not finished.cancelled
    assert [event.kind for event in events] == ["start", "lines", "finish"]
    assert "cannot run meson" in events[1].lines[0]
    assert events[2].summary.startswith("failed")
    assert threading.active_count() == before  # the batching thread is gone


def test_meson_on_the_path_comes_first(monkeypatch):
    from candide.plugins import meson

    monkeypatch.setattr(meson.shutil, "which", lambda name: f"/opt/bin/{name}")
    assert meson.meson_program() == ["/opt/bin/meson"]


def test_without_meson_on_the_path_the_bundled_one_runs(monkeypatch):
    import sys

    from candide.plugins import meson

    monkeypatch.setattr(meson.shutil, "which", lambda name: None)
    assert meson.meson_program() == [sys.executable, "-m", "mesonbuild.mesonmain"]


def test_without_ninja_on_the_path_meson_is_told_the_bundled_one(monkeypatch):
    from candide.plugins import meson

    monkeypatch.setattr(meson.shutil, "which", lambda name: None)
    monkeypatch.delenv("NINJA", raising=False)
    env = meson.ninja_env()
    assert pathlib.Path(env["NINJA"]).name.startswith("ninja")
    assert pathlib.Path(env["NINJA"]).exists()
    monkeypatch.setattr(meson.shutil, "which", lambda name: "/usr/bin/ninja")
    assert meson.ninja_env() == {}
