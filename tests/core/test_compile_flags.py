"""A project's compile command, made into one that writes its assembly and nothing else."""

import pytest

from candide.core.compile_flags import entry_words, expanded, is_msvc, is_plain, said, split_command, with_level, without_outputs


def test_the_compiler_is_found_behind_what_launches_it():
    command = entry_words({"command": 'ccache CCACHE_SLOPPINESS=x /usr/bin/g++ "-DNAME=a b" -c x.cpp'})
    assert split_command(command) == ("/usr/bin/g++", ["-DNAME=a b", "-c", "x.cpp"])
    assert split_command(entry_words({"arguments": ["clang", "-c"]})) == ("clang", ["-c"])
    assert split_command([]) == ("", [])
    with pytest.raises(ValueError):
        entry_words({"command": "g++ 'open"})


@pytest.mark.parametrize("flags", [
    "-o x.o", "-ox.o", "--output=x.o", "-c", "-S", "-MD -MF x.d -MT x.o -MQ x.o", "-MMD -MFx.d -MP", "-MJ part.json",
    "-save-temps", "-save-temps=obj", "--save-temps", "-dumpdir there/", "-dumpbase x", "-da", "-fdump-tree-all",
    "-fdump-rtl-all=/tmp/x", "-ftime-trace=x.json", "-fstack-usage", "-fcallgraph-info=su", "-aux-info protos", "-gsplit-dwarf", "-g3",
    "-ggdb", "-fsave-optimization-record", "-foptimization-record-file=x", "-fopt-info-vec=there", "-Wp,-MMD,x.d",
    "-Xpreprocessor -MF -Xpreprocessor x.d", "-Xclang -dependency-file -Xclang x.d", "-serialize-diagnostics x.dia",
    "-fdiagnostics-format=sarif-file", "-fdiagnostics-add-output=sarif:file=x", "--coverage", "-ftest-coverage", "-Wa,-alh=x.lst", "-flto=auto",
    "-ffat-lto-objects", "-emit-llvm", "-fmodule-output=x.pcm", "-fdeps-file=x.ddi", "-ffile-prefix-map=/a=/b",
    "-Xclang -include-pch -Xclang x.pch", "-index-store-path there", "-fcrash-diagnostics-dir=there",
])
def test_a_flag_that_writes_a_file_or_hides_the_source_goes(flags):
    assert without_outputs(["-O2", *flags.split(), "-DLAST"]) == ["-O2", "-DLAST"]


def test_the_flags_that_change_the_code_stay():
    flags = (
        "-I../inc -isystem /usr/x -DA=1 -std=c++20 -O2 -march=native -mavx2 -fPIC -fno-exceptions -fsanitize=address -Wall -pipe "
        "-Wp,-D_FORTIFY_SOURCE=2 -Xpreprocessor -fopenmp -Xclang -fno-pch-timestamp -include x.h --sysroot=/s -fplugin=p.so -gcc-toolchain"
    ).split()
    assert without_outputs(flags) == flags


def test_a_response_file_is_read_and_its_flags_too():
    files = {"a.rsp": '-DA -o "x y.o" @b.rsp', "b.rsp": "-DB @b.rsp"}
    found = list(expanded(["-O2", "@a.rsp", "@missing", "-DC"], files.get))
    assert without_outputs(found)[:3] == ["-O2", "-DA", "-DB"] and found[-1] == "-DC"


def test_another_level_takes_the_place_of_the_projects():
    assert with_level(["-O0", "-DA", "-Og"], "-O2") == ["-DA", "-O2"]
    assert with_level(["-O0"], "") == ["-O0"]


def test_what_is_said_of_a_command_is_short():
    assert said("/usr/bin/g++-14", ["-Iinc", "-O2", "-std=c++20", "-Wall", "-O3", "-march=native"]) == "g++-14 -O3 -std=c++20 -march=native"
    assert said("clang", ["-DA"]) == "clang not optimised"
    assert is_msvc(r"C:\VC\bin\cl.exe") and not is_msvc("/usr/bin/clang")


@pytest.mark.parametrize("flags", [
    "-fplugin=p.so", "-fplugin=p", "-fpass-plugin=p.so", "-Xclang -load -Xclang p.so", "-Xclang=-load", "-B.", "-specs=s", "--specs=s",
    "-wrapper sh", "--config=c", "-fmodule-mapper=|sh", "-fmodule-mapper=host:80", "-fmodule-mapper=map", "--prefix=.", "-Wp,-fplugin=p.so", "-mllvm -info-output-file=x", "-mllvm=-x",
    "-fprofile-use=a/b", "@deep.rsp", "-ccc-gcc-name sh", "-Xarch_x86_64 -DA", "-target ./x/evil", "-target a/../evil", "-arch /x", "-x f95", "-x ada", "-I inc -Wp,-MD,x", "script.sh",
    "-I", "-isystem",
])
def test_a_flag_not_known_to_be_harmless_is_not_plain(flags):
    assert not is_plain("g++", flags.split())


def test_an_everyday_command_is_plain_and_only_of_a_compiler():
    flags = (
        "-I../inc -I inc -isystem /usr/x -DA=|x -D B=1 -std=c++20 -O2 -march=x86-64-v3 -mavx2 -mcmodel=large -fPIC -fno-exceptions -w "
        "-fsanitize=address,undefined -Wall -Wno-error=x -Werror -pipe -pthread -include x.h --sysroot=/s -arch arm64 -x c++ -freflection"
    ).split()
    for compiler in ("/usr/bin/g++-14", "clang", "c++", "x86_64-conda-linux-gnu-g++", "arm-none-eabi-gcc"):
        assert is_plain(compiler, flags)
    assert not any(is_plain(program, flags) for program in ("bash", "/usr/bin/python3", "make", "gcc-ar", "clang-tidy"))


def test_the_versions_gcc_gives_to_a_processors_extensions_are_left_out():
    from candide.core.compile_flags import read_by_clang

    flags = ["-march=rv32i2p0_mac", "-march=rv32im_zicsr2p0_zve32x1p0", "-march=armv8.1-m", "-DV=a2p0"]
    assert read_by_clang(flags) == ["-march=rv32i_mac", "-march=rv32im_zicsr_zve32x", "-march=armv8.1-m", "-DV=a2p0"]
