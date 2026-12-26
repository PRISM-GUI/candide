"""What GNU ld, lld and mold printed, as they printed it; Apple's and Microsoft's as their manuals show them."""

import pytest

from candide.plugins.compiler_output import diagnostics
from candide.plugins.linker_output import Place, last_name, link_errors

BFD = """[3/3] Linking CXX executable app
FAILED: [code=1] app
/usr/bin/ld.bfd: CMakeFiles/app.dir/src/b.cpp.o:/w/src/b.cpp:1: multiple definition of `counter'; CMakeFiles/app.dir/src/a.cpp.o:/w/src/a.cpp:2: first defined here
/usr/bin/ld.bfd: CMakeFiles/app.dir/src/a.cpp.o: in function `main':
/w/src/a.cpp:4:(.text+0xa): undefined reference to `vtable for app::Shape'
/usr/bin/ld.bfd: /w/src/a.cpp:5:(.text+0x18): undefined reference to `app::twice(int)'
/usr/bin/ld.bfd: /w/src/a.cpp:6:(.text+0x27): undefined reference to `app::twice(int)'
collect2: error: ld returned 1 exit status
ninja: build stopped: subcommand failed."""
BFD_SHORT = """/usr/bin/ld: CMakeFiles/app.dir/src/b.cpp.o:(.data+0x0): multiple definition of `counter'; CMakeFiles/app.dir/src/a.cpp.o:(.data+0x0): first defined here
/usr/bin/ld: CMakeFiles/app.dir/src/a.cpp.o: in function `main':
a.cpp:(.text.startup+0x13): undefined reference to `app::twice(int)'
/usr/bin/ld: a.cpp:(.text.startup+0x1a): undefined reference to `app::twice(int)'"""
LLD = """ld.lld: error: undefined symbol: app::twice(int)
>>> referenced by a.cpp:4 (/w/src/a.cpp:4)
>>>               /tmp/ccY9mJWP.o:(main)
>>> referenced by a.cpp:5 (/w/src/a.cpp:5)
>>>               /tmp/ccY9mJWP.o:(main)
>>> referenced 2 more times

ld.lld: error: duplicate symbol: counter
>>> defined at a.cpp:2 (/w/src/a.cpp:2)
>>>            /tmp/cc7HdAF9.o:(counter)
>>> defined at b.cpp:1 (/w/src/b.cpp:1)
>>>            /tmp/ccj1hF3X.o:(.data+0x0)
collect2: error: ld returned 1 exit status"""
MOLD = """mold: error: undefined symbol: app::twice(int)
>>> referenced by a.cpp
>>>               /tmp/ccvKXRcl.o:(main)
mold: error: duplicate symbol: /tmp/ccRnSTIC.o: /tmp/cc4xXQCj.o: counter"""
APPLE = """Undefined symbols for architecture arm64:
  "app::twice(int)", referenced from:
      _main in a.cpp.o
  "_f", referenced from:
      _main in a.cpp.o
ld: symbol(s) not found for architecture arm64
duplicate symbol '_counter' in:
    /w/build/CMakeFiles/app.dir/src/a.cpp.o
    /w/build/CMakeFiles/app.dir/src/b.cpp.o
ld: 1 duplicate symbols
clang++: error: linker command failed with exit code 1 (use -v to see invocation)"""
MICROSOFT = """a.obj : error LNK2019: unresolved external symbol "int __cdecl app::twice(int)" (?twice@app@@YAHH@Z) referenced in function main
b.obj : error LNK2005: "int counter" (?counter@@3HA) already defined in a.obj
LINK : fatal error LNK1104: cannot open file 'nothere.lib'
app.exe : fatal error LNK1120: 1 unresolved externals"""


def _said(text):
    return [error.message.partition(":")[0] + (": " + error.symbol if "::" in error.symbol else "") for error in link_errors(text.splitlines())]


def test_gnus_with_lines():
    counter, vtable, twice = link_errors(BFD.splitlines())
    assert counter.message == "'counter' is defined twice in this program" and counter.program == "app"
    assert [(place.file, place.line) for place in counter.places] == [("/w/src/b.cpp", 1), ("/w/src/a.cpp", 2)]
    assert vtable.message.startswith("undefined reference to 'vtable for app::Shape': a virtual function of app::Shape has no body")
    assert [(place.file, place.line, place.function) for place in twice.places] == [("/w/src/a.cpp", 5, "main"), ("/w/src/a.cpp", 6, "main")]


def test_gnus_without_lines():
    counter, twice = link_errors(BFD_SHORT.splitlines())
    assert counter.places == (Place(object="CMakeFiles/app.dir/src/b.cpp.o"), Place(object="CMakeFiles/app.dir/src/a.cpp.o"))
    assert twice.places == (Place("a.cpp", 0, "CMakeFiles/app.dir/src/a.cpp.o", "main"),)


def test_llds_and_molds():
    twice, counter = link_errors(LLD.splitlines())
    assert [(place.file, place.line, place.function) for place in twice.places] == [("/w/src/a.cpp", 4, "main"), ("/w/src/a.cpp", 5, "main")]
    assert [(place.file, place.line) for place in counter.places] == [("/w/src/a.cpp", 2), ("/w/src/b.cpp", 1)]
    twice, counter = link_errors(MOLD.splitlines())
    assert twice.places == (Place("a.cpp", 0, "/tmp/ccvKXRcl.o", "main"),) and counter.message.startswith("'counter' is")


def test_apples_and_microsofts():
    twice, f, counter = link_errors(APPLE.splitlines())
    assert (twice.symbol, f.symbol) == ("app::twice(int)", "f") and twice.places == (Place(object="a.cpp.o", function="main"),)
    assert [place.object for place in counter.places] == [f"/w/build/CMakeFiles/app.dir/src/{name}.cpp.o" for name in "ab"]
    twice, counter, library = link_errors(MICROSOFT.splitlines())
    assert twice.symbol == "app::twice(int)" and twice.places == (Place(object="a.obj", function="main"),)
    assert "defined twice" in counter.message and library.message == "cannot find nothere.lib, which the program is linked with"


@pytest.mark.parametrize("line, said", [
    ("/usr/bin/ld.bfd: cannot find -lnothere: No such file or directory", "cannot find the library nothere (-lnothere)"),
    ("ld.lld: error: unable to find library -lnothere", "cannot find the library nothere (-lnothere)"),
    ("mold: fatal: library not found: nothere", "cannot find the library nothere (-lnothere)"),
    ("ld: library 'nothere' not found", "cannot find the library nothere (-lnothere)"),
    ("/opt/arm/bin/../arm-none-eabi/bin/ld: region `FLASH' overflowed by 3934496 bytes", "the program does not fit in FLASH: 3,934,496 bytes too many"),
    ("/opt/arm/bin/ld:l.ld:2: syntax error", "linker script: syntax error"),
    ("/opt/arm/bin/ld: cannot open linker script file not.ld: No such file or directory", "cannot find not.ld, which the program is linked with"),
    ("C:/mingw/bin/ld.exe: cannot find nofile.o: No such file or directory", "cannot find nofile.o, which the program is linked with"),
])
def test_what_has_no_place(line, said):
    assert [error.message for error in link_errors([line])] == [said]


@pytest.mark.parametrize("line", [
    "/opt/arm/bin/ld: big.elf section `.data' will not fit in region `RAM'", "/usr/bin/ld.bfd: warning: cannot find entry symbol _start; defaulting to 0",
    "collect2: error: ld returned 1 exit status", "a.c:3:1: error: no", "/w/build: 3: syntax error", "Building: undefined",
])
def test_what_is_no_error_of_its_own(line):
    assert link_errors([line]) == []


@pytest.mark.parametrize("symbol, name", [
    ("app::twice<std::vector<int> >(int)", "twice"), ("vtable for app::Shape", "Shape"), ("app::Shape::~Shape()", "~Shape"), ("f", "f"), ("make[abi:cxx11]()", "make"),
])
def test_the_name_in_the_source(symbol, name):
    assert last_name(symbol) == name


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.cpp").write_text("int twice(int);\nint counter = 1;\n\nint main() {\n    return app::twice(2);\n}\n")
    (tmp_path / "src/b.cpp").write_text("int counter = 2;\n")
    (tmp_path / "src/twice.cpp").write_text("// twice(\nint\nother;\nint twice(int);\nint app::twice(int x)\n{\n    return 2 * x;\n}\n")
    (tmp_path / "CMakeLists.txt").write_text("project(x)\n\nadd_executable(app src/a.cpp src/b.cpp)\n")
    (tmp_path / "build").mkdir()
    (tmp_path / "build/a.cpp").write_text("")  # what a build makes is not looked at
    return tmp_path.resolve()


def _facts(project, text):
    return {
        fact.message.partition(":")[0]: (fact.location.path, fact.location.range.start.line + 1, fact.data["notes"])
        for fact in diagnostics(text.replace("/w/", f"{project}/").splitlines(), project / "build", project)
    }


@pytest.mark.parametrize("text", [BFD_SHORT, MOLD, APPLE, MICROSOFT], ids=["gnu", "mold", "apple", "microsoft"])
def test_the_line_is_looked_for_when_it_is_not_said(project, text):
    found = _facts(project, text)
    assert found["undefined reference to 'app"] == ("src/a.cpp", 5, ["src/twice.cpp:5:1: defined here: is this file among the sources of the program?"])
    if text != MOLD:
        assert next(at for said, at in found.items() if "counter' is defined twice" in said)[0] in ("src/a.cpp", "src/b.cpp")


def test_the_lines_the_linker_says(project):
    found = _facts(project, BFD)
    assert found["undefined reference to 'app"] == ("src/a.cpp", 5, ["src/twice.cpp:5:1: defined here: is this file among the sources of the program?", "src/a.cpp:6:1: here too"])
    assert found["'counter' is defined twice in this program"] == ("src/b.cpp", 1, ["src/a.cpp:2:1: here too"])


def test_what_has_no_place_is_where_the_program_is_made(project):
    text = "FAILED: [code=1] app\n: && c++ ...\n/usr/bin/ld: cannot find -lnothere: No such file"
    assert _facts(project, text) == {"cannot find the library nothere (-lnothere)": ("CMakeLists.txt", 3, [])}


def test_a_function_of_c_used_by_cpp(project):
    (project / "src/f.c").write_text("int f(int x) {\n  return x;\n}\n")
    found = _facts(project, "/usr/bin/ld: a.o: in function `main':\na.cpp:(.text+0x5): undefined reference to `f(int)'")
    assert next(iter(found.values()))[2] == ['src/f.c:1:1: defined here, in C: C++ finds it when it is declared extern "C"']


def test_the_assemblers_errors(tmp_path):
    text = """arm-none-eabi-gcc -c -mcpu=cortex-m4 ../src/i.c -o i.o
{standard input}: Assembler messages:
{standard input}:29: Error: bad instruction `foo r1'
../src/s.s: Assembler messages:
../src/s.s:2: Error: bad instruction `foo r1'"""
    found = diagnostics(text.splitlines(), tmp_path / "build", tmp_path)
    assert [(fact.location.path, fact.location.range.start.line, fact.data["severity"]) for fact in found] == [("src/i.c", 0, "error"), ("src/s.s", 1, "error")]
    assert found[0].message == "bad instruction `foo r1', in the assembly made of this file"
