"""An Amaranth and a Migen of a few lines, for the tests: what Candide's helper calls, and no more."""

import os
import pathlib
import sys

AMARANTH = {
    "__init__.py": "class Elaboratable: pass\n",
    "hdl.py": "class Signal: pass\n",
    "sim.py": """
import contextlib, pathlib

class _Engine:
    now = 0

class Simulator:
    def __init__(self, dut):
        self._bench, self._engine, self._vcd = None, _Engine(), []
    def add_testbench(self, bench):
        self._make, self._bench = bench, bench()
    def advance(self):
        wait = next(self._bench, None)
        if wait is None:
            return False
        self._engine.now += wait
        for file in self._vcd:
            print("#%d" % self._engine.now, file=file)
        return True
    def run(self):
        while self.advance():
            pass
    def reset(self):
        self._bench, self._engine.now = self._make(), 0
    @contextlib.contextmanager
    def write_vcd(self, path):
        assert self._engine.now == 0
        with open(path, "w") as file:
            print("$timescale 1 fs $end\\n$var wire 1 ! led $end\\n$enddefinitions $end\\n#0", file=file)
            self._vcd.append(file)
            yield
            self._vcd.remove(file)
""",
    "back/__init__.py": "",
    "back/rtlil.py": """
def convert(top, name, ports=None):
    return f'module {name} {type(top).__name__} \\\\src "{type(top).elaborate.__code__.co_filename}:7"'
""",
    "vendor.py": """
import os, pathlib
class Plan:
    def __init__(self, files):
        self.files = files
    def extract(self, folder):
        for name, text in self.files.items():
            pathlib.Path(folder, name).write_text(text)
class Platform:
    def build(self, top, name, do_build):
        assert not do_build
        top.elaborate(self)
        return Plan({name + ".il": "made", name + ".cst": "IO_LOC", name + ".debug.v": "", "pll.v": "",
                     name + ".ys": "read_rtlil x\\nsynth_ecp5 " + getattr(self, "synth_opts", "") + " -top " + name + "\\n"})
""",
}
MIGEN = {
    "__init__.py": "class Module: pass\nclass Signal: pass\n",
    "sim/__init__.py": "from .core import run_simulation\n",
    "sim/core.py": """
class _Waves:
    def __init__(self, name):
        self.name, self.t, self.lines = name, 0, ["$var wire 1 ! led $end", "$enddefinitions $end"]
    def delay(self, time):
        self.t += time
        self.lines.append("#%d" % self.t)

class Simulator:
    def __init__(self, dut, bench, clocks={"sys": 10}, vcd_name=None, special_overrides={}):
        self.bench, self.vcd = bench, _Waves(vcd_name)
    def run(self):
        for wait in self.bench:
            self.vcd.delay(wait)
    def close(self):
        if self.vcd.name:
            open(self.vcd.name, "w").write("\\n".join(self.vcd.lines) + "\\n")
    def __enter__(self):
        return self
    def __exit__(self, *_error):
        self.close()

def run_simulation(*args, **more):
    with Simulator(*args, **more) as simulator:
        simulator.run()
""",
}


def make_environment(root: pathlib.Path, **libraries: dict) -> pathlib.Path:
    """An environment of the project with these packages in it; returns its Python."""
    folder = root / ".venv"
    if os.name == "nt":
        import venv

        venv.create(folder)
        packages, python = folder / "Lib/site-packages", folder / "Scripts/python.exe"
    else:
        packages, python = folder / "lib" / "python{}.{}".format(*sys.version_info) / "site-packages", folder / "bin/python"
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        (folder / "pyvenv.cfg").write_text(f"home = {pathlib.Path(sys.executable).parent}\n")
    for name, files in libraries.items():
        (packages / f"{name}-1.dist-info").mkdir(parents=True)
        for path, text in files.items():
            (packages / name / path).parent.mkdir(parents=True, exist_ok=True)
            (packages / name / path).write_text(text)
    return python
