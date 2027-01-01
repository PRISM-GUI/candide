"""Amaranth and LiteX (Migen) for Candide. Runs in the project's Python, from the project's folder, whatever that Python has:
only the standard library is taken for granted here.

simulate BENCH WAVES [--stop FEMTOSECONDS]
    Runs the program BENCH as `python BENCH` does; its simulation writes its waves to WAVES. Of several, WAVES has the first that
    fails, else the last, and each has its own file in the folder `each` beside it, with its number and its test's name.
design SOURCE TOP FOLDER NAME [--platform MODULE:NAME] [--diagram]
    Writes FOLDER/NAME.ys, with which Yosys reads the design, and FOLDER/NAME.pins, the board's pins, when a platform gives them.
    With a platform, FOLDER/NAME.options has the words it gives to Yosys's synth_ command, one a line, then "clock=48.0", in MHz, and
    "free=mspi" for each group of the chip's own pins the design uses: who reads them must check them.
    For a diagram, LiteX's modules stay apart, and a processor gets no program.

--path FOLDER, before the command, is where the project's modules are looked for."""

import sys

sys.path.pop(0)  # this file's own folder

import argparse
import atexit
import contextlib
import importlib
import os
import pathlib
import re
import runpy
import shutil
import traceback
import warnings

HERE = os.getcwd()
PINS = (".cst", ".lpf", ".ccf", ".pcf")
NANOSECOND = 10**6  # in femtoseconds
MOST_KEPT = 50  # simulations of one test bench with a file of their own


def main():
    asked = _arguments()
    sys.path[:0] = [os.path.abspath(folder) for folder in asked.path]
    warnings.showwarning = _warned
    try:
        if asked.what == "simulate":
            return _simulate(asked.bench, os.path.abspath(asked.waves), asked.stop)
        _write_design(asked)
    except Exception as error:
        traceback.print_exc()
        _say(error, asked.source if asked.what == "design" else asked.bench)
        return 1
    return 0


def _arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", action="append", default=[])
    commands = parser.add_subparsers(dest="what", required=True)
    simulate = commands.add_parser("simulate")
    simulate.add_argument("bench")
    simulate.add_argument("waves")
    simulate.add_argument("--stop", type=int, default=0)
    design = commands.add_parser("design")
    for name in ("source", "top", "folder", "name"):
        design.add_argument(name)
    design.add_argument("--platform", default="")
    design.add_argument("--diagram", action="store_true")
    return parser.parse_args()


# What went wrong, said as GHDL says it: file:line:column:error: message, with the time in it for a simulation


def _say(error, program, at=None):
    """`program`: the file to name when no line of the project's own is on the way to the error."""
    path, line, message = _place(error, program)
    kind = "assertion error" if isinstance(error, AssertionError) else "report error"
    print("%s:%d:1:%s %s" % (path, line, "error:" if at is None else "@%dfs:(%s):" % (at, kind), message), flush=True)


def _place(error, program):
    """The innermost line of the project's own code."""
    message = " ".join(str(error).split()) or type(error).__name__
    if not isinstance(error, AssertionError):
        message = "%s: %s" % (type(error).__name__, message)
    if isinstance(error, SyntaxError) and error.filename:
        return _shown(error.filename), error.lineno or 1, message
    lines = [(frame.filename, frame.lineno) for frame in traceback.extract_tb(error.__traceback__)]
    path, line = next((place for place in reversed(lines) if _is_ours(place[0])), (program, 1))
    if isinstance(error, AssertionError) and message == "AssertionError":
        message = _source_line(path, line)
    return _shown(path), line, message


def _source_line(path, line):
    import linecache

    return linecache.getline(path, line).strip() or "AssertionError"


def _is_ours(path):
    path = os.path.abspath(path)
    return path.startswith(HERE + os.sep) and not path.startswith((sys.prefix + os.sep, sys.base_prefix + os.sep)) and path != __file__


def _shown(path):
    path = os.path.abspath(path)
    return os.path.relpath(path, HERE).replace(os.sep, "/") if path.startswith(HERE + os.sep) else path


def _warned(message, category, filename, lineno, file=None, line=None):
    kind = "warning" if _is_ours(filename) else "note"
    print("%s:%d:1:%s: %s: %s" % (_shown(filename), lineno, kind, category.__name__, " ".join(str(message).split())), file=sys.stderr, flush=True)


# Simulating


class _Stopped(BaseException):
    """The time asked for is over; no `except Exception` of a test bench keeps it."""


class _Waves:
    """Where the simulations of a test bench write, each in its own file; `path` is that of the first that fails, else of the last."""

    def __init__(self, path, stop):
        self.path, self.stop = path, stop
        self.count = 0
        self.failures = []  # each with its time
        self._to_copy = ""  # where a file cannot have two names
        atexit.register(self._copy)

    @property
    def ran(self):
        return self.count > 0

    @property
    def wanted(self):
        return not self.failures

    def next_file(self):
        self.count += 1
        folder = os.path.join(os.path.dirname(self.path), "each")
        os.makedirs(folder, exist_ok=True)
        file = os.path.join(folder, " ".join(filter(None, [str(self.count), _test_running()])) if self.count <= MOST_KEPT else "later") + ".vcd"
        _remove(file)
        return file

    def show(self, file):
        """It is being written, or is."""
        _remove(self.path)
        self._to_copy = ""
        try:
            os.link(file, self.path)
        except OSError:
            self._to_copy = file

    def failed(self, error, at):
        if not isinstance(error, _Stopped) and all(error is not known for known, _ in self.failures):
            self.failures.append((error, at))

    def _copy(self):
        if self._to_copy:
            shutil.copyfile(self._to_copy, self.path)


def _test_running():
    """As pytest says it, "test/a.py::test_add[3] (call)"."""
    return re.sub(r"[^\w\[\]-]", "_", os.environ.get("PYTEST_CURRENT_TEST", "").rpartition("::")[2].rpartition(" (")[0])[:60]


def _remove(path):
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


def _simulate(bench, path, stop):
    os.environ.pop("PYTEST_CURRENT_TEST", None)  # of what started Candide
    waves = _Waves(path, stop)
    _watch_amaranth(waves)
    for module in ("migen.sim.core", "litex.gen.sim.core"):
        _watch_migen(waves, module)
    sys.argv = [bench]
    sys.path.insert(0, os.path.dirname(os.path.abspath(bench)))
    code = _run(bench, waves)
    if code != 0:
        for error, at in waves.failures:
            _say(error, bench, at)
    elif not waves.ran:
        print("%s:1:1:error: it simulated nothing" % bench, flush=True)
        return 1
    return code


def _run(bench, waves):
    try:
        names = runpy.run_path(bench, run_name="__main__")
        if not waves.ran and any(name.lower().startswith("test") for name in names):
            return _run_tests(bench)
        return 0
    except _Stopped:
        print("Stopped after %g ms" % (waves.stop / 10**12), flush=True)
        return 0
    except SystemExit as end:
        return end.code if isinstance(end.code, int) else int(end.code is not None)
    except Exception as error:
        traceback.print_exc()
        if not waves.failures:
            _say(error, bench)
        return 1


def _run_tests(bench):
    """For a file of tests that is no program."""
    try:
        import pytest
    except ImportError:
        print("%s:1:1:error: it has tests, and pytest is not in the project's Python environment" % bench, flush=True)
        return 1
    return int(pytest.main([bench, "-q", "-p", "no:cacheprovider"]))


def _watch_amaranth(waves):
    try:
        from amaranth.sim import Simulator
    except ImportError:
        return
    advance, reset = Simulator.advance, Simulator.reset
    writing = contextlib.ExitStack()
    written = []  # the simulator whose waves are written

    def close():
        written.clear()
        writing.close()

    def watched(simulator):
        if simulator not in written and _now(simulator) == 0:
            close()
            file = waves.next_file()
            writing.enter_context(simulator.write_vcd(file))
            written.append(simulator)
            if waves.wanted:
                waves.show(file)
        if waves.stop and _now(simulator) >= waves.stop:
            close()
            raise _Stopped
        try:
            return advance(simulator)
        except BaseException as error:
            waves.failed(error, _now(simulator))
            close()
            raise

    def started_again(simulator):
        close()
        reset(simulator)

    Simulator.advance, Simulator.reset = watched, started_again
    atexit.register(close)


def _now(simulator):
    engine = simulator._engine
    now = getattr(engine, "now", None)
    return now if now is not None else getattr(getattr(engine, "_timeline", None), "now", 0) or 0


def _watch_migen(waves, module):
    """Migen writes its waves when the simulation ends, and its times are taken for nanoseconds, as LiteX does."""
    try:
        Simulator = importlib.import_module(module).Simulator
    except ImportError:
        return
    begin, run, close = Simulator.__init__, Simulator.run, Simulator.close

    def begun(self, fragment_or_module, generators, clocks={"sys": 10}, vcd_name=None, *more, **others):
        self.candide_file, self.candide_shown, self.candide_theirs = waves.next_file(), waves.wanted, vcd_name
        begin(self, fragment_or_module, generators, clocks, self.candide_file, *more, **others)

    def ran(self):
        delay = self.vcd.delay

        def delayed(time):
            delay(time)
            if waves.stop and getattr(self.vcd, "t", 0) * NANOSECOND >= waves.stop:
                raise _Stopped

        self.vcd.delay = delayed
        try:
            run(self)
        except BaseException as error:
            waves.failed(error, getattr(self.vcd, "t", 0) * NANOSECOND)
            raise

    def closed(self):
        close(self)
        _add_timescale(self.candide_file, _states_of(getattr(self.vcd, "codes", {})))
        if self.candide_shown:
            waves.show(self.candide_file)
        if self.candide_theirs is not None:
            shutil.copyfile(self.candide_file, self.candide_theirs)

    Simulator.__init__, Simulator.run, Simulator.close = begun, ran, closed


def _states_of(codes):
    """By a signal's code in the file, what each value of a state machine is called: LiteX writes its number, Migen its name as bits."""
    named = {code: (len(signal), signal._enumeration) for signal, code in codes.items() if hasattr(signal, "_enumeration")}
    return {code: _spellings(width, names) for code, (width, names) in named.items()}


def _spellings(width, names):
    numbers = {"{:0{}b}".format(number, width): name for number, name in names.items()}
    return {**numbers, **{"".join("{:08b}".format(byte) for byte in name.encode()): name for name in names.values()}}


def _with_names(line, states):
    """A line of the file, with the name of a state for its number."""
    words = line.split()
    if line.startswith("$var") and len(words) > 4 and words[3] in states:
        return "$var string 1 %s\n" % " ".join(words[3:])
    bits, code = (words[0][1:], words[1]) if line.startswith("b") and len(words) == 2 else (line[:1], line[1:].strip())
    name = states.get(code, {}).get(bits)
    return line if name is None else "s%s %s\n" % (re.sub(r"\s", "_", name), code)


def _add_timescale(path, states):
    file = pathlib.Path(path)
    with file.open(encoding="utf-8") as old, open(path + ".new", "w", encoding="utf-8") as new:
        first = old.readline()
        if not first.startswith("$timescale"):
            new.write("$timescale 1ns $end\n")
        new.write(_with_names(first, states))
        if states:
            new.writelines(_with_names(line, states) for line in old)
        else:
            shutil.copyfileobj(old, new)
    os.replace(path + ".new", path)


# The design, for Yosys


def _write_design(asked):
    top = getattr(_module_of(asked.source, asked.path), asked.top)
    platform = _platform(asked.platform) if asked.platform else None
    os.makedirs(asked.folder, exist_ok=True)
    if "migen" in sys.modules and issubclass(top, sys.modules["migen"].Module):
        reads, pins, options = _from_migen(top, platform, asked.folder, asked.name, asked.diagram)
    else:
        reads, pins, options = _from_amaranth(top, platform, asked.folder, asked.name)
    made = os.path.join(asked.folder, asked.name)
    pathlib.Path(made + ".ys").write_text("\n".join(reads) + "\n", encoding="utf-8")
    if pins is not None:
        pathlib.Path(made + ".pins").write_text(pins, encoding="utf-8")
    pathlib.Path(made + ".options").write_text("\n".join(options), encoding="utf-8")


def _synthesis_options(script):
    """Of the script the library wrote for Yosys."""
    found = re.search(r"^\s*synth_\w+[ \t]+(.*)$", script, re.MULTILINE)
    return found[1].split() if found else []


def _freed(words):
    """Of an option such as use_mspi_as_gpio: the chip's own pins that the design takes for itself."""
    return sorted({"free=" + name for name in re.findall(r"(?:use_|--)(\w+?)_as_gpio", " ".join(words))})


def _module_of(source, folders):
    """By the name the project's own files import it by."""
    path = pathlib.Path(source).resolve()
    folder = next(folder for folder in map(pathlib.Path, map(os.path.abspath, [*folders, "."])) if folder.resolve() in path.parents)
    return importlib.import_module(".".join(path.relative_to(folder.resolve()).with_suffix("").parts))


def _platform(name):
    module, _, attribute = name.partition(":")
    return getattr(importlib.import_module(module), attribute)()


def _signals_of(top, kinds):
    """The ports of a module that names none: the signals it has as attributes."""
    return {name: value for name, value in vars(top).items() if isinstance(value, kinds) and not name.startswith("_")}


def _from_amaranth(top_class, platform, folder, name):
    from amaranth.back import rtlil
    from amaranth.hdl import Signal

    top, il = top_class(), os.path.join(folder, name + ".il")
    if platform is None:
        named = hasattr(top, "signature")
        text = rtlil.convert(top, name=name, ports=None if named else list(_signals_of(top, Signal).values()))
        pathlib.Path(il).write_text(_with_our_places(text), encoding="utf-8")
        return ["read_rtlil " + _quoted(il)], None, []
    plan = platform.build(top, name, do_build=False)
    plan.extract(folder)
    pathlib.Path(il).write_text(_with_our_places(_text(plan.files[name + ".il"])), encoding="utf-8")
    others = [os.path.join(folder, file) for file in plan.files if file.endswith((".v", ".sv")) and not file.endswith(".debug.v")]
    pins = next((text for file, text in plan.files.items() if file.endswith(PINS)), None)
    options = _synthesis_options(_text(plan.files.get(name + ".ys", "")))
    options += _freed(_text(text) for file, text in plan.files.items() if file.endswith(".sh"))
    return [*("read_verilog -sv " + _quoted(file) for file in others), "read_rtlil " + _quoted(il)], _text(pins), options


def _with_our_places(rtlil):
    """The lines of the project's code named from its folder; those of a library stay as they are."""
    return re.sub(r'(\\src ")((?:[A-Za-z]:[\\/])?[^":|]+)', lambda found: found[1] + (_shown(found[2]) if _is_ours(found[2]) else found[2]), rtlil)


def _from_migen(top_class, platform, folder, name, diagram):
    if platform is None:
        return _module_alone(top_class, folder, name, diagram), None, []
    top = top_class(platform)
    more = _kept_apart(top) if diagram else {}
    if hasattr(top, "cpu_type"):
        made = _build_soc(top, folder, name, compiled=not diagram, **more)
    else:
        made = folder
        platform.build(top, build_dir=folder, build_name=name, run=False, **more)
    if diagram:
        _name_instances_apart(os.path.join(made, name + ".v"))
    folders = "".join(" -I" + _quoted(each) for each in platform.verilog_include_paths)
    reads = ["read_verilog -sv%s %s" % (folders, _quoted(_shown(os.path.join(made, path)))) for path, language, *_ in platform.sources if language]
    pins = next((path for path in pathlib.Path(made).iterdir() if path.stem == name and path.suffix in PINS), None)
    script = pathlib.Path(made, name + ".ys")
    options = _synthesis_options(script.read_text(encoding="utf-8") if script.is_file() else "")
    options += _freed(option for option, wanted in getattr(platform.toolchain, "options", {}).items() if wanted)
    if getattr(top, "sys_clk_freq", 0):
        options.append("clock=%s" % (top.sys_clk_freq / 1e6))
    return [*reads, *_AS_LITEX_DOES], None if pins is None else pins.read_text(encoding="utf-8"), options


# Yosys keeps what is marked `keep = 1`, not "true"; GateMate has no memory made of its logic.
_AS_LITEX_DOES = (
    'attrmap -tocase keep -imap keep="true" keep=1 -imap keep="false" keep=0 -remove keep=0',
    "setattr -unset ram_style a:ram_style=distributed",
)


def _build_soc(soc, folder, name, compiled, **more):
    """With the processor's first program, which LiteX compiles and puts in the design."""
    from litex.soc.integration.builder import Builder

    os.environ["PATH"] = os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")])  # its makefiles run python3
    builder = Builder(soc, output_dir=os.path.join(folder, "soc"), compile_software=compiled)
    builder.build(build_name=name, run=False, **more)
    return builder.gateware_dir


def _kept_apart(top):
    """What tells LiteX to write a module of Verilog for each of its own."""
    from litex.gen import LiteXContext

    LiteXContext.top = top
    return {"hierarchical": True}


_DECLARED = re.compile(r"^\s*(?:\(\*.*?\*\)\s*)*(?:(?:input|output|inout)\s+)?(?:wire|reg)\s+(?:signed\s+)?(?:\[[^\]]*\]\s*)?(\w+)", re.MULTILINE)
_INSTANCE = re.compile(r"^(\w+__\w+) (\w+)(?= ?\()", re.MULTILINE)  # of a module LiteX kept apart: Top__irq irq (


def _name_instances_apart(file):
    """LiteX names an instance as the attribute that holds it, even where a wire of that module has the name: Yosys then takes
    the one for the other, and stops. Nothing refers to an instance by its name, so it is the one to change."""
    path = pathlib.Path(file)
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        path.write_text(re.sub(r"^module .*?^endmodule", _with_names_apart, text, flags=re.MULTILINE | re.DOTALL), encoding="utf-8")


def _with_names_apart(module):
    wires = set(_DECLARED.findall(module[0]))
    taken = wires | {name for _, name in _INSTANCE.findall(module[0])}

    def renamed(instance):
        name = instance[2]
        if name in wires:
            while name in taken:
                name += "_"
            taken.add(name)
        return instance[1] + " " + name

    return _INSTANCE.sub(renamed, module[0])


def _module_alone(top_class, folder, name, diagram):
    from migen.fhdl.structure import ClockDomain, Signal

    top = top_class()
    ports = set(_signals_of(top, Signal).values())
    if not hasattr(top, "cd_sys"):
        top.clock_domains.cd_sys = ClockDomain()
        ports |= {top.cd_sys.clk, top.cd_sys.rst}
    try:
        from litex.gen.fhdl import verilog

        more = _kept_apart(top) if diagram else {}
    except ImportError:
        from migen.fhdl import verilog

        more = {}
    file = os.path.join(folder, name + ".v")
    verilog.convert(top, ports, name=name, **more).write(file)
    if more:
        _name_instances_apart(file)
    return ["read_verilog -sv " + _quoted(file)]


def _text(content):
    return content.decode("utf-8") if isinstance(content, bytes) else content


def _quoted(path):
    return '"%s"' % path.replace(os.sep, "/")


if __name__ == "__main__":
    sys.exit(main())
