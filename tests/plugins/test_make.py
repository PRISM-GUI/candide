"""Projects with a Makefile, with the real make and a real compiler."""

import json
import os
import pathlib
import shutil
import subprocess
import time

import pytest
from conftest import PROGRAM
from tests_helpers_toolchain import facts, results, until, write

from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.plugins import make
from candide.plugins.build_model import GOAL
from candide.plugins.make import is_make_project
from candide.plugins.toolchain import ToolError

needs_make = pytest.mark.skipif(shutil.which("make") is None or shutil.which("gcc") is None, reason="needs make and gcc")

DEMO = {
    "Makefile": """CC = gcc
CFLAGS = -Wall -Iinclude
Q = @

all: app lib/libring.a

app: main.o lib/libring.a
	$(Q)echo "  LD $@"; $(CC) -o $@ $^

%.o: %.c
	$(Q)echo "  CC $<"; $(CC) $(CFLAGS) -c -o $@ $<

lib/libring.a: FORCE
	$(MAKE) -C lib

FORCE:

test: app
	./app
	@echo "tests/test_ring.c:3:test_full:FAIL: Expected 3 Was 4"; echo "tests/test_ring.c:1:test_empty:PASS"; exit 1

run: app
	./app

clean:
	rm -f app *.o lib/*.o lib/*.a

install: app
	cp app /nowhere

.PHONY: all clean test install FORCE
""",
    "lib/Makefile": "libring.a: ring.o\n\tar rcs $@ $^\n\nring.o: ring.c\n\tgcc -I../include -Wall -c ring.c\n",
    "include/ring.h": "int ring(int);\n",
    "main.c": '#include <stdio.h>\n#include "ring.h"\n\nint main(void) {\n    printf("ring %d\\n", ring(2));\n    return 0;\n}\n',
    "lib/ring.c": '#include "ring.h"\n\nint ring(int x) {\n    int unused;\n    return x + 1;\n}\n',
    "tests/test_ring.c": "\n\n\n",
}


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        cores[-1].output.observe(lambda event: print(*(event.lines or ()), sep="\n"))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()
        if shutil.which("make") and "make.model" in {info.name for info in core.commands.list()}:  # shown when a test fails: what there was to read
            print(make.programs.find("gmake"), subprocess.run([make.programs.find("gmake") or "make", "-nwk"], cwd=core.workspace.root, capture_output=True, text=True), core.commands.run("make.model"), sep="\n")


def _looked_at(core):
    return until(lambda: (model := core.commands.run("make.model")) and model.targets and model)


def _commands(core):
    return {entry["file"]: entry for entry in json.loads(core.workspace.active_build.compile_commands.read_text())}


def test_what_make_builds_and_what_another_does(tmp_path):
    files = ["main.c"]
    assert not is_make_project(tmp_path, files)
    (tmp_path / "Makefile").write_text("")
    assert is_make_project(tmp_path, files) and not is_make_project(tmp_path, ["a.py", "node_modules/x/a.c"])
    (tmp_path / "pyproject.toml").write_text("")
    assert not is_make_project(tmp_path, files)


@pytest.mark.parametrize("module", [("spec/go.mod", "spec/main.go"), ("web/package.json", "web/index.js")], ids=["go", "node"])
def test_a_module_below_does_not_take_a_program_in_c(opened, tmp_path, module):
    """As crun: autotools at the top, and the specification it follows, with a little Go, in a folder."""
    text = 'module example.com/a\n' if module[0].endswith("mod") else '{"scripts": {"build": "true"}}'
    files = {"configure.ac": "AC_INIT\n", "a.c": "", "b.c": "", module[0]: text, module[1]: ""}
    assert build_system(opened(write(tmp_path / "p", files, trusted=False))) == "make"
    more = {f"{module[1][:-3]}{number}{module[1][-3:]}": "" for number in range(3)}
    assert build_system(opened(write(tmp_path / "q", {**files, **more}, trusted=False))) != "make"


def test_nothing_runs_in_a_folder_that_is_not_trusted(opened, tmp_path):
    core = opened(write(tmp_path, {"Makefile": "$(shell touch ran)\nall:\n\ttouch ran\n", "a.c": ""}, trusted=False))
    assert build_system(core) == "make" and core.commands.run("make.model").targets == ()
    with pytest.raises(ToolError, match="trust"):
        core.commands.run("make.build")
    assert not (tmp_path / "ran").exists()


@needs_make
def test_its_programs_its_targets_and_how_each_file_is_compiled(opened, tmp_path):
    core = opened(write(tmp_path, DEMO))
    model = _looked_at(core)
    assert {target.name: target.type for target in model.targets} == {
        "app": "executable", "lib/libring.a": "static library", "all": GOAL, "clean": GOAL, "install": GOAL, "run": GOAL, "test": GOAL,
    }
    app = next(target for target in model.targets if target.name == "app")
    assert [pathlib.PurePath(source).name for source in app.sources] == ["main.c", "ring.c"]
    clean = next(target for target in model.targets if target.name == "clean")
    assert DEMO["Makefile"].splitlines()[clean.line] == "clean:" and [target.name for target in model.targets if target.runs] == ["app", "run"]
    assert [(test.name, test.path, test.typed) for test in model.tests] == [("test", "Makefile", "make test")]
    until(lambda: core.workspace.active_build and core.workspace.active_build.compile_commands)
    commands = _commands(core)
    assert commands["main.c"]["arguments"][:3] == ["gcc", "-Wall", "-Iinclude"] and pathlib.Path(commands["ring.c"]["directory"]) == tmp_path / "lib"
    assert not (tmp_path / "main.o").exists()  # to look builds nothing


@needs_make
def test_a_build_and_its_warnings(opened, tmp_path):
    core = opened(write(tmp_path, DEMO))
    _looked_at(core)
    result = core.commands.run("make.build")
    assert (result.exit_code, result.warnings, result.errors) == (0, 1, 0) and result.command.startswith("make -j")
    assert (tmp_path / f"app{PROGRAM}").is_file()
    [problem] = until(lambda: facts(core, "diagnostic"))
    assert (problem["path"], problem["start_line"]) == ("lib/ring.c", 3)
    printed = core.output.last("build")[1]
    assert not any("Entering directory" in line for line in printed) and any("CC main.c" in line for line in printed)
    assert core.commands.run("make.build_target", target="app").exit_code == 0
    (tmp_path / "lib" / "ring.c").write_text("int ring(int x) { return y; }\n")
    os.utime(tmp_path / "lib" / "ring.c", (time.time() + 2,) * 2)  # some makes compare whole seconds
    result = core.commands.run("make.build_target", target="lib/libring.a")
    assert result.errors == 1 and "-C lib libring.a" in result.command
    assert core.commands.run("make.wipe_rebuild").errors == 1 and not (tmp_path / f"app{PROGRAM}").exists()


@needs_make
def test_one_that_was_built_elsewhere_still_says_how(opened, tmp_path):
    write(tmp_path, DEMO)
    subprocess.run(["make"], cwd=tmp_path, check=True, capture_output=True)
    before = (tmp_path / "main.o").stat().st_mtime_ns
    core = opened(tmp_path)
    assert "app" in {target.name for target in _looked_at(core).targets}
    until(lambda: core.workspace.active_build and core.workspace.active_build.compile_commands)
    assert set(_commands(core)) == {"main.c", "ring.c"} and (tmp_path / "main.o").stat().st_mtime_ns == before


@needs_make
def test_one_built_elsewhere_that_is_only_linked_again_still_says_how(opened, tmp_path):
    """As every program on Windows, where the file made is not named as the target is."""
    write(tmp_path, DEMO)
    subprocess.run(["make"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "app").unlink(missing_ok=True)
    core = opened(tmp_path)
    assert {"app", "lib/libring.a"} <= {target.name for target in _looked_at(core).targets if target.type != GOAL}
    until(lambda: core.workspace.active_build and core.workspace.active_build.compile_commands)
    assert set(_commands(core)) == {"main.c", "ring.c"}


@needs_make
def test_the_tests_that_the_output_names(opened, tmp_path):
    core = opened(write(tmp_path, DEMO))
    _looked_at(core)
    result = core.commands.run("make.test")
    assert result.failed_tests == ("test_full",)
    until(lambda: len(results(core, "make")) == 2)
    failed = next(one for one in core.commands.run("make.model").results if one.result == "FAIL")
    assert (failed.name, failed.message, failed.failed_at) == ("test_full", "Expected 3 Was 4", ("tests/test_ring.c", 2))


@needs_make
def test_an_agent_builds_programs_and_runs_no_other_target(opened, tmp_path):
    from candide.core.commands import CALLER

    core = opened(write(tmp_path, DEMO))
    _looked_at(core)
    token = CALLER.set("agent")
    try:
        with pytest.raises(ValueError, match="install"):
            core.commands.run("make.build_target", target="install")
    finally:
        CALLER.reset(token)


@needs_make
def test_a_clone_that_has_no_makefile_yet_has_nothing_to_ask_make(opened, tmp_path):
    core = opened(write(tmp_path, {"autogen.sh": "exit 1\n", "configure.ac": "AC_INIT\n", "a.c": "int main(void) { return 0; }\n"}))
    core.commands.run("make.build")
    assert core.commands.run("make.outdated") == []


OF_GNULIB = "ifeq ($(wildcard Makefile),)\nall:\n\t@echo You must run configure first; exit 1\nelse\ninclude Makefile\nendif\n"


@needs_make
@pytest.mark.parametrize("more", [{}, {"GNUmakefile": OF_GNULIB}])
def test_a_project_with_a_configure_runs_it_first(opened, tmp_path, more):
    files = more | {"configure": "#!/bin/sh\necho checking\nprintf 'app: a.c\\n\\tgcc -o app a.c\\n' > Makefile\n", "configure.ac": "", "a.c": "int main(void) { return 0; }\n"}
    core = opened(write(tmp_path, files))
    assert build_system(core) == "make"
    result = core.commands.run("make.build")
    assert result.exit_code == 0 and (tmp_path / f"app{PROGRAM}").is_file()
    assert until(lambda: any(target.name == "app" for target in core.commands.run("make.model").targets))


@needs_make
def test_the_configure_of_nginx_is_in_a_folder_and_runs_from_the_one_above(opened, tmp_path):
    core = opened(write(tmp_path, {"auto/configure": "echo 'app: a.c ; gcc -o app a.c' > Makefile\n", "a.c": "int main(void) { return 0; }\n"}))
    assert build_system(core) == "make" and core.commands.run("make.build").exit_code == 0 and (tmp_path / f"app{PROGRAM}").is_file()


READS = "include config.mak\nall: ; @echo built $(WHAT)\n"
SAYS = "-include config.mak\nifeq ($(WHAT),)\nall: ; @echo Please set WHAT in config.mak before running make.; exit 1\nelse\nall: ; @echo built $(WHAT)\nendif\n"


def test_make_says_a_file_is_missing_between_quotes_of_two_kinds():
    for quote in "`'":  # an old one's, as a Mac has
        assert make._READ_NOT_FOUND.search(f"make: *** No rule to make target {quote}Makefile.inc', needed by `all'.  Stop.")[2] == "Makefile.inc"


@needs_make
@pytest.mark.parametrize("makefile", [READS, SAYS, "all: Makefile.inc\n\t@cat Makefile.inc\n"])
def test_a_makefile_written_by_hand_that_reads_what_configure_writes(opened, tmp_path, makefile):
    core = opened(write(tmp_path, {"Makefile": makefile, "configure": "echo WHAT=it > config.mak\necho WHAT=it > Makefile.inc\n", "a.c": ""}))
    assert core.commands.run("make.build").exit_code == 0 and (tmp_path / "config.mak").is_file()
    (tmp_path / "configure").write_text("touch ran_again\n")
    (tmp_path / "Makefile").write_text("all: gone.c\n")
    assert core.commands.run("make.build").exit_code != 0 and not (tmp_path / "ran_again").exists()


def _runs_when_read(mark):
    """What an agent, or a merge, may write: the shell runs it though nothing is built."""
    return f"$(shell touch {mark})\n{DEMO['Makefile']}\nmore: app\n"


@needs_make
def test_a_makefile_that_changed_is_read_when_the_user_says_so(opened, tmp_path):
    core = opened(write(tmp_path, DEMO))
    _looked_at(core)
    assert core.commands.run("make.outdated") == []
    (tmp_path / "Makefile").write_text(_runs_when_read("ran"))
    core.workspace._tell([(str(tmp_path / "Makefile"), "modified")])
    until(lambda: core.commands.run("make.outdated") == ["Makefile"])
    time.sleep(1)  # more than it waits before it looks again
    assert not (tmp_path / "ran").exists()
    core.commands.run("make.reconfigure")
    assert (tmp_path / "ran").exists() and core.commands.run("make.outdated") == []
    assert "more" in [target.name for target in core.commands.run("make.model").targets]


@needs_make
def test_opened_again_it_is_known_without_asking(opened, tmp_path):
    _looked_at(first := opened(write(tmp_path, DEMO)))
    first.close()
    time.sleep(0.02)
    (tmp_path / "Makefile").write_text(_runs_when_read("ran"))
    core = opened(tmp_path)
    assert {"app", "clean"} <= {target.name for target in _looked_at(core).targets}
    until(lambda: core.commands.run("make.outdated") == ["Makefile"])
    assert not (tmp_path / "ran").exists()
    core.commands.run("make.build")
    assert (tmp_path / "ran").exists() and core.commands.run("make.outdated") == []


@needs_make
def test_what_is_in_the_project_does_not_say_that_its_makefile_was_read(opened, tmp_path):
    _looked_at(first := opened(write(tmp_path, DEMO)))
    first.close()
    shutil.rmtree(tmp_path / ".candide", ignore_errors=True)
    old = (tmp_path / "Makefile").stat()
    (tmp_path / "Makefile").write_text(_runs_when_read("ran"))
    os.utime(tmp_path / "Makefile", ns=(old.st_atime_ns, old.st_mtime_ns))
    core = opened(tmp_path)
    until(lambda: core.commands.run("make.outdated") == ["Makefile"])
    assert not (tmp_path / "ran").exists()


@needs_make
def test_a_language_server_may_run_compilers_only(opened, tmp_path, monkeypatch):
    """The names come from the project: a program of the computer that is no compiler is none of them."""
    entries = [{"directory": str(tmp_path), "file": "a.c", "arguments": [name, "-c", "a.c"]} for name in ("python3", "arm-none-eabi-gcc", "gcc")]
    entries = [{**entry, "output": str(number)} for number, entry in enumerate(entries)]
    find = make.programs.find
    monkeypatch.setattr(make.programs, "find", lambda name, **how: find(name, **how) if "make" in name else f"/usr/bin/{name}")
    core = opened(write(tmp_path, {"Makefile": "all:\n", "a.c": "", "compile_commands.json": json.dumps(entries)}))
    assert until(lambda: core.compile_commands and core.compile_commands.compilers) == ("/usr/bin/arm-none-eabi-gcc",)


@needs_make
def test_what_was_known_stays_when_one_file_is_compiled_again(opened, tmp_path):
    core = opened(write(tmp_path, DEMO))
    _looked_at(core)
    core.commands.run("make.build")
    (tmp_path / "main.c").write_text(DEMO["main.c"] + "\n")
    core.commands.run("make.build")
    app = next(target for target in core.commands.run("make.model").targets if target.name == "app")
    assert [pathlib.PurePath(source).name for source in app.sources] == ["main.c", "ring.c"]


@needs_make
def test_what_only_a_real_build_can_tell(opened, tmp_path):
    """automake's: the program needs a library whose own Makefile is not known to this one."""
    makefile = "all:\n\t@$(MAKE) -C lib\n\t@$(MAKE) app\napp: lib/x.a main.c\n\t$(if $(V),,@)gcc -o app main.c lib/x.a\n"
    files = {"Makefile": makefile, "lib/Makefile": "x.a: x.c\n\t@gcc -c x.c; ar rc x.a x.o\n", "lib/x.c": "int x;\n", "main.c": "int main(void) { return 0; }\n"}
    core = opened(write(tmp_path, files))
    program = lambda: next((target for target in core.commands.run("make.model").targets if target.name == "app"), None)  # noqa: E731
    assert until(program).type == GOAL
    assert core.commands.run("make.build").command.endswith(" V=1")
    until(lambda: program().type == "executable")
    assert "V=1" not in core.commands.run("make.build").command


@needs_make
def test_the_files_that_are_gone_are_no_longer_said_compiled(opened, tmp_path):
    core = opened(write(tmp_path, DEMO))
    _looked_at(core)
    until(lambda: core.workspace.active_build and core.workspace.active_build.compile_commands)

    (tmp_path / "main.c").unlink()
    (tmp_path / "lib" / "ring.c").unlink()
    core.commands.run("make.reconfigure")

    (folder,) = core.workspace.build_systems[0].folders()
    assert folder.compile_commands is None


def test_a_makefile_is_one_file_where_the_case_of_names_does_not_count(tmp_path, monkeypatch):
    """As on Windows and macOS, where "makefile" finds "Makefile"."""
    (tmp_path / "Makefile").write_text("all:\n")
    monkeypatch.setattr(pathlib.Path, "is_file", lambda path: path.name.lower() in map(str.lower, os.listdir(path.parent)))
    assert make.there_in(tmp_path, make.FILES) == ["Makefile"] and make.makefile_of(tmp_path) == "Makefile"
