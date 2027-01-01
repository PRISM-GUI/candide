"""Assertions proved rather than simulated: SymbiYosys (https://symbiyosys.readthedocs.io) looks at every way the inputs may
change. A module with ports that asserts or covers something is a proof, and so is a .sby file of the project. What is broken
comes with the shortest waves that break it.

A module is read by Yosys, with slang or else with its own reader, which each know things the other does not. GHDL makes VHDL into
Verilog first: Yosys' plugin for it crashes."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace

from candide.plugins.hdl_bench import set_aside
from candide.plugins.hdl_libraries import Libraries
from candide.plugins.hdl_mixed import to_verilog
from candide.plugins.hdl_project import VERILOG, VHDL, Bench, ProjectError, ReadText, is_bench, language_of, modules_with_ports, module_at, without_comments
from candide.plugins.hdl_simulation import FOLDER
from candide.plugins.meson_jobs import Finished

SBY = ".sby"
PROVE = "prove "  # the name of a proof is this and its module's
STEPS = 20
_MOST_SECONDS = 60  # for each question asked
_STEP_NS = 10  # in the waves SymbiYosys writes
_CLAIM = re.compile(r"(?<!initial )\b(?:assert|cover)\b(?:\s+property\b)?\s*\(")
_PSL = re.compile(r"\b(?:assert|cover)\s*(?:\(|\{|(?:always|never|next|eventually)\b)", re.IGNORECASE)
_ENDS = re.compile(r"\bendmodule\b")

# GHDL's Verilog has the assertions as what a simulator is to do.
_PLACE = re.compile(r'\(\* src="(?P<path>[^"]+):(?P<line>\d+)\.(?P<column>\d+)"')
_PLACE_ABOVE = re.compile(r"/\*# (?P<path>.+):(?P<line>\d+):(?P<column>\d+) \*/")
_IF = re.compile(r"\s*if \((?P<false>!)?(?P<wire>\w+)\)\s*$")
_TOLD = re.compile(r'\s*\$(?:fatal\(1, |info\()"assertion(?P<cover>\(cover\))?(?: failure)? (?P<name>.*)"\);\s*$')
_STATEMENT = re.compile(r"\s*(?P<name>\w+): assert (?P<wire>\w+) = '1' severity \w+; --  (?P<kind>assume|cover)\s*$")
_ALWAYS = re.compile(r"\s*(?:\(\*.*\*\) )?always (?P<when>@\*|@\((?:pos|neg)edge \w+\))\s*$")  # at a clock's edge since GHDL 6
_LABEL = "claim_"  # before a name of VHDL, which may be a word of Verilog
_WAITED = "waited_"  # before one GHDL adds: whether what an assertion waits for ever happens

_SAID = re.compile(r"^SBY +\d+:\d+:\d+ \[(?P<task>.*?)\] (?P<said>.*)$")
_TRACE = re.compile(r"summary: (?:counterexample|cover) trace(?P<guess> \[induction\])?: (?P<file>.+)$")
_EVENT = re.compile(r"summary: +(?P<what>failed assertion|reached cover statement) (?P<name>\S+) at (?P<path>.+):(?P<line>\d+)\.(?P<column>\d+)(?:-[\d.]+)?(?: step (?P<step>\d+))?$")
_NOT_REACHED = re.compile(r"summary: +(?P<name>\S+) at (?P<path>.+):(?P<line>\d+)\.(?P<column>\d+)(?:-[\d.]+)?$")
_DONE = re.compile(r"DONE \((?P<how>\w+), rc=\d+\)")
_UNNAMED = re.compile(r"n\d+$|check_.*_\d+$|_witness_")
_SOLVERS = re.compile(r"^\$var \w+ \d+ (\S+) smt_(?:step|clock) \$end$", re.MULTILINE)
_IS_ERROR = re.compile(r":\d+: ?(?:@\w+:\(assertion )?error[:)]|ERROR: ")
_WRONG_AT = re.compile(r"(?P<path>(?:[A-Za-z]:)?[^:]+):\d+")
_TOO_RICH = "encountered unsupported SVA feature"
_SIMPLER = "the free tools do not read |->, |=> and sequences: write this in a block at the clock's edge, as if ($past(a)) assert (b);"


@dataclass(frozen=True)
class Claim:
    """An assertion that is false at `step`, or a cover that is reached there, or never without a step."""

    name: str
    path: str
    line: int
    column: int
    broken: bool = False
    step: int | None = None
    trace: str = ""


@dataclass(frozen=True)
class Verdict:
    claims: tuple[Claim, ...] = ()
    ends: dict[str, str] = field(default_factory=dict)  # how each question ended, as "PASS", "FAIL", "TIMEOUT"


@dataclass(frozen=True)
class Proved:
    finished: Finished
    waves: tuple[pathlib.Path, ...] = ()  # what breaks an assertion before what reaches a cover
    note: str = ""


def claimers(path: str, text: str) -> list[str]:
    """The modules of a file that have something to prove."""
    if language_of(path) == VHDL:
        return modules_with_ports(path, text)[:1] if _PSL.search(re.sub(r"--(?!\s*psl\b).*", "", text, flags=re.IGNORECASE)) else []
    if language_of(path) != VERILOG:
        return []
    code = without_comments(path, text)
    begins = {name: module_at(path, code, name) for name in modules_with_ports(path, text)}
    body = lambda begin: code[begin : end.start() if (end := _ENDS.search(code, begin)) else len(code)]
    return [name for name, begin in begins.items() if begin is not None and _CLAIM.search(body(begin))]


def proofs(root: pathlib.Path, files: Iterable[str], scripts: Iterable[str], read_text: ReadText) -> list[Bench]:
    """Of the design's files and of the project's own .sby files; what one of those proves is not proved twice."""
    scripts = list(scripts)
    said = "\n".join(read_text(root / path) or "" for path in scripts)
    found = [Bench(PROVE + pathlib.PurePath(path).name, path, 0, proof=True) for path in scripts]
    for path in files:
        text = read_text(root / path) or ""
        if pathlib.PurePath(path).name in said:
            continue
        for name in claimers(path, text):
            line = text.count("\n", 0, module_at(path, without_comments(path, text), name) or 0)
            found.append(Bench(PROVE + name, path, line, name, proof=True))
    named = [bench.name for bench in found]
    return [bench if named.count(bench.name) == 1 else replace(bench, name=f"{bench.name} ({bench.path})") for bench in found]


def to_read(root: pathlib.Path, proof: str, sources: list[str], tests: list[str], read_text: ReadText) -> list[str]:
    """The files of the design a proof is about. A test bench is for a simulator: Yosys' own reader refuses what it says. A proof
    that is itself among the tests may use what is beside it."""
    files = dict.fromkeys([*sources, *tests] if proof in tests else [path for path in sources if path not in tests])
    return [path for path in files if path == proof or not is_bench(path, read_text(root / path) or "")]


def as_claims(verilog: str) -> tuple[str, dict[int, tuple[str, int, int]]]:
    """What GHDL wrote, with its assertions said as Yosys reads them, and the place in VHDL of each line that has one."""
    lines, places, place = verilog.split("\n"), {}, ("", 1, 1)
    made: list[str] = []
    for line in lines:
        if at := _PLACE_ABOVE.search(line) or _PLACE.search(line):
            place = (at["path"], int(at["line"]), int(at["column"]))
        said = ""
        if match := _STATEMENT.match(line):
            said = _claim(match["kind"], match["name"], match["wire"])
        elif (match := _TOLD.match(line)) and len(made) >= 2 and (test := _IF.match(made[-1])) and (always := _ALWAYS.match(made[-2])):
            kind, name = ("cover", _WAITED + match["name"].removesuffix("_cover")) if match["cover"] else ("assert", match["name"])
            said = _claim(kind, name, test["wire"], always["when"])
            made[-2:] = ["", ""]
        if said:
            places[len(made) + 1] = place
        made.append(said or line)
    return "\n".join(made), places


def _claim(kind: str, name: str, wire: str, when: str = "@*") -> str:
    return f"  always {when} begin {_LABEL}{re.sub(r'[^A-Za-z0-9_]', '_', name)}: {kind} ({wire}); end"


def read_verdict(lines: Iterable[str]) -> Verdict:
    claims, ends, trace, missing = {}, {}, "", False
    for line in lines:
        if (said := _SAID.match(line)) is None:
            continue
        if done := _DONE.search(said["said"]):
            ends[said["task"]] = done["how"]
        elif found := _TRACE.search(said["said"]):
            trace, missing = "" if found["guess"] else found["file"], False
        elif said["said"].endswith("unreached cover statements:"):
            missing = True
        elif found := _EVENT.search(said["said"]):
            claim = _found(found, found["what"] == "failed assertion", int(found["step"] or 0), trace)
            before = claims.get(_place(claim))
            if trace and (before is None or before.step is None or claim.step < before.step):
                claims[_place(claim)] = claim
        elif missing and (found := _NOT_REACHED.search(said["said"])):
            claim = _found(found, False, None, "")
            claims.setdefault(_place(claim), claim)
    return Verdict(tuple(claims.values()), ends)


def _found(match: re.Match, broken: bool, step: int | None, trace: str) -> Claim:
    name = match["name"].rpartition(".")[2].removeprefix(_LABEL)
    return Claim("" if _UNNAMED.match(name) or "_witness_" in match["name"] else name, match["path"], int(match["line"]), int(match["column"]), broken, step, trace)


def _place(claim: Claim) -> tuple:
    return claim.path, claim.line, claim.column, claim.broken


def message(claim: Claim, steps: int) -> str:
    """As GHDL says an assertion that fails as it runs: with its time in the waves."""
    waited = claim.name.startswith(_WAITED)
    name = claim.name.removeprefix(_WAITED)
    name = "" if _UNNAMED.match(name) else name
    who = f"'{name}'" if name else "this"
    at = f"{claim.path}:{claim.line}:{claim.column}:"
    if claim.broken:
        first = " (a register that is given no first value may have any)" if claim.step <= 1 else ""
        return f"{at}@{claim.step * _STEP_NS}ns:(assertion error): {who} is false at step {claim.step}{first}"
    if waited:
        return f"{at}warning: what {who} waits for never happens in {steps} steps: it says nothing yet"
    return f"{at}error: {who} is never reached in {steps} steps"


_QUESTIONS = """[tasks]
short
reach
whole

[options]
short: mode bmc
reach: mode cover
whole: mode prove
depth {steps}
timeout {seconds}

[engines]
short: smtbmc --keep-going
reach: smtbmc
whole: abc pdr

[script]
read_rtlil design.il
prep -auto-top

[files]
design.il
"""


class Prover:
    """`run`: a command in a folder of the project, to its end; `program`: where a tool is."""

    def __init__(self, root: pathlib.Path, run: Callable[[tuple[str, ...], pathlib.Path], Finished], program: Callable[[str], str], read_text: ReadText):
        self._root, self._run, self._program, self._read_text = root, run, program, read_text

    def prove(self, proof: Bench, files: list[str], steps: int, libraries: Libraries = Libraries()) -> Proved:
        folder = f"{FOLDER}/proofs/{re.sub(r'[^A-Za-z0-9_]+', '_', proof.name)}"
        shutil.rmtree(self._root / folder, ignore_errors=True)
        (self._root / folder).mkdir(parents=True)
        if proof.path.endswith(SBY):
            return self._as_written(proof, folder)
        return self._module(proof, folder, files, steps or STEPS, libraries)

    def _as_written(self, proof: Bench, folder: str) -> Proved:
        """The project's own questions, asked as they are."""
        script = self._root / proof.path
        tasks = "[tasks]" in (self._read_text(script) or "")
        place = pathlib.PurePath(os.path.relpath(self._root / folder / "run", script.parent)).as_posix()  # it does not quote it: a home with a space would fail
        ran = self._run((self._program("sby"), "-f", *(("--prefix", place) if tasks else ("-d", place)), script.name), script.parent)
        verdict = read_verdict(ran.lines)
        ok = ran.exit_code == 0  # a question may expect to fail
        claims = tuple(replace(claim, path=self._own(claim.path, script.parent)) for claim in verdict.claims)
        lines = [] if ok else [message(claim, 0).replace(" in 0 steps", "") for claim in claims if claim.broken or claim.step is None]
        if not ok and not lines:
            how = "; ".join(f"{pathlib.PurePath(task).name.removeprefix('run_')}: {end}" for task, end in verdict.ends.items() if end != "PASS")
            lines = [*_errors(ran.lines), f"{proof.path}:1:1:error: {how or 'SymbiYosys failed'}"]
        return self._proved([ran], lines, claims, folder, script.parent)

    def _own(self, name: str, folder: pathlib.Path) -> str:
        """SymbiYosys copies the files to one folder: the project's file of that name, the nearest one."""
        name = pathlib.PurePath(name).name
        for place in (folder, *folder.parents):
            if found := next(iter(sorted(each for each in place.rglob(name) if FOLDER not in each.as_posix())), None):
                return found.relative_to(self._root).as_posix()
            if place == self._root:
                break
        return name

    def _module(self, proof: Bench, folder: str, files: list[str], steps: int, libraries: Libraries) -> Proved:
        if wrong := next((path for path in files if '"' in path or "\n" in path), None):
            raise ProjectError(f"Yosys does not read a file named {wrong!r}")
        runs, places, own = [], {}, None
        if proof.language == VHDL:
            made = f"{folder}/design.v"
            runs.append(self._run(to_verilog(self._program("ghdl"), proof.unit, tuple(files), libraries, folder, made, "-fpsl"), self._root))
            if runs[-1].cancelled or runs[-1].exit_code != 0:
                return self._proved(runs, list(runs[-1].lines), (), folder, self._root)
            text, places = as_claims((self._root / made).read_text(encoding="utf-8"))
            (self._root / made).write_text(text, encoding="utf-8")
            own = frozenset(word for path in files for word in re.findall(r"\w+", (self._read_text(self._root / path) or "").lower()))
            files = [made]
        runs.append(self._read(folder, files, "" if places or proof.language == VHDL else proof.unit))
        if runs[-1].cancelled or runs[-1].exit_code != 0:
            return self._proved(runs, _errors(runs[-1].lines), (), folder, self._root)
        (self._root / folder / "design.sby").write_text(_QUESTIONS.format(steps=steps, seconds=_MOST_SECONDS), encoding="utf-8")
        runs.append(self._ask(folder, "short", "reach"))
        verdict = read_verdict(runs[-1].lines)
        if not runs[-1].cancelled and not any(claim.broken for claim in verdict.claims):
            runs.append(self._ask(folder, "whole"))
            whole = read_verdict(runs[-1].lines)
            verdict = Verdict((*verdict.claims, *whole.claims), verdict.ends | whole.ends)
        claims = tuple(sorted((_in_vhdl(claim, places) for claim in verdict.claims), key=lambda claim: (not claim.broken, claim.step is None, claim.step or 0, claim.line)))
        lines = [message(claim, steps) for claim in claims if claim.broken or claim.step is None]
        if not runs[-1].cancelled and not any(claim.broken for claim in claims):
            lines += self._undecided(proof, verdict, runs, steps)
        return self._proved(runs, lines, claims, folder, self._root / folder, own)

    def _undecided(self, proof: Bench, verdict: Verdict, runs: list[Finished], steps: int) -> list[str]:
        at = f"{proof.path}:{proof.line + 1}:1:"
        ends = {task.removeprefix("run_"): end for task, end in verdict.ends.items()}
        if ends.get("short") == "TIMEOUT":
            return [f"{at}warning: neither proved nor broken in {_MOST_SECONDS} seconds: fewer steps (proof_steps in fpga.toml) may be"]
        if ends.get("whole") in ("TIMEOUT", "UNKNOWN"):
            return [f"{at}warning: true for the first {steps} steps, and not proved for all of them in {_MOST_SECONDS} seconds"]
        if "ERROR" in ends.values() or not {"short", "whole"} <= ends.keys():
            return [*_errors(line for run in runs for line in run.lines), f"{at}error: SymbiYosys failed: its words are in the build's output"]
        return []

    def _read(self, folder: str, files: list[str], top: str) -> Finished:
        """What both readers refuse is said in slang's words, unless it is a thing slang cannot do; what only the other one refuses too."""
        listed = f"{folder}/files.f"
        (self._root / listed).write_text("\n".join(f'"{path}"' for path in files) + "\n", encoding="utf-8")
        then = f"prep {f'-top {top}' if top else '-auto-top'}; write_rtlil {folder}/design.il"
        by_slang = " ".join(["read_slang -D FORMAL", *(["--top", top] if top else []), "-f", listed])
        by_yosys = " ".join(["read -formal", *(f'"{path}"' for path in files)])
        first = self._yosys(f"{by_slang}; {then}")
        if first.cancelled or first.exit_code == 0:
            return first
        second = self._yosys(f"{by_yosys}; {then}")
        return second if second.exit_code == 0 or second.cancelled else replace(first, lines=(*first.lines, *_not_said(first.lines, second.lines)))

    def _yosys(self, script: str) -> Finished:
        return self._run((self._program("yosys"), "-Q", "-T", "-q", "-p", script), self._root)

    def _ask(self, folder: str, *questions: str) -> Finished:
        return self._run((self._program("sby"), "-f", "--prefix", "run", "design.sby", *questions), self._root / folder)

    def _proved(self, runs: list[Finished], lines: list[str], claims: Iterable[Claim], folder: str, ran_in: pathlib.Path, own: frozenset[str] | None = None) -> Proved:
        broken = any(map(_IS_ERROR.search, lines))
        finished = Finished(int(broken), runs[-1].cancelled, sum(run.seconds for run in runs), tuple(lines))
        shown = [claim for claim in claims if claim.trace]
        waves = self._waves(shown, folder, ran_in, own) if not runs[-1].cancelled else ()
        return Proved(finished, waves, _note(shown[0]) if waves else "")

    def _waves(self, claims: list[Claim], folder: str, ran_in: pathlib.Path, own: frozenset[str] | None) -> tuple[pathlib.Path, ...]:
        """A file for each trace, named by what it shows."""
        each = self._root / folder / "each"
        each.mkdir()
        made: dict[str, pathlib.Path] = {}
        for claim in claims:
            if claim.trace in made or not (ran_in / claim.trace).is_file():
                continue
            what = re.sub(r"\W", "", claim.name.removeprefix(_WAITED)) or f"line {claim.line}"
            waves = made[claim.trace] = each / f"{len(made) + 1} {'breaks' if claim.broken else 'reaches'} {what}.vcd"
            waves.write_text(of_the_design((ran_in / claim.trace).read_text(encoding="utf-8")), encoding="utf-8")
            if own is not None:
                set_aside(waves, own)
        return tuple(made.values())


def of_the_design(vcd: str) -> str:
    """Waves without the solver's own count of the steps."""
    solvers = {match[1] for match in _SOLVERS.finditer(vcd)}
    changes = {f"1{name}" for name in solvers}
    return "\n".join(line for line in vcd.split("\n") if not (_SOLVERS.match(line) or line in changes or (line[:1] == "b" and line.partition(" ")[2] in solvers)))


def _in_vhdl(claim: Claim, places: dict[int, tuple[str, int, int]]) -> Claim:
    if claim.line not in places:
        return claim
    path, line, column = places[claim.line]
    return replace(claim, path=path, line=line, column=column)


def _errors(lines: Iterable[str]) -> list[str]:
    """What the tools said, without who said it and when."""
    plain = (match["said"].partition(": ")[2] if (match := _SAID.match(line)) else line for line in lines)
    return [line.replace(_TOO_RICH, _SIMPLER) for line in plain if "ERROR" in line or "error:" in line]


def _not_said(by_slang: Iterable[str], by_yosys: Iterable[str]) -> list[str]:
    """The errors of Yosys' own reader that are not slang's in other words."""
    said = _errors(by_slang)
    files = {match["path"] for line in said if (match := _WRONG_AT.match(line))}
    cannot = any("unsupported" in line for line in said)
    return [line for line in _errors(by_yosys) if (match := _WRONG_AT.match(line)) and (cannot or match["path"] not in files)]


def _note(claim: Claim) -> str:
    who = f"'{name}'" if (name := claim.name.removeprefix(_WAITED)) else f"line {claim.line}"
    return f"The shortest way to make {who} false" if claim.broken else f"A way to reach {who}"
