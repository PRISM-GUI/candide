"""What GNU make 4.4 says it would run, for the Makefiles of kilo and Lua, of automake, and of folders that call each other."""

from candide.plugins.make_dry_run import planned

ROOT = "/p"


def _files(plan):
    return [(entry["directory"], entry["file"], entry["output"]) for entry in plan.entries]


def test_a_program_made_in_one_command():
    plan = planned(["make: Entering directory '/p'", "cc -o kilo kilo.c -Wall -W -pedantic -std=c99", "make: Leaving directory '/p'"], ROOT)
    assert _files(plan) == [("/p", "kilo.c", "kilo.o")]
    assert plan.entries[0]["arguments"][:2] == ["cc", "-o"]
    (made,) = plan.made
    assert (made.path, made.type, made.name, plan.sources_of(made)) == ("/p/kilo", "executable", "kilo", ("/p/kilo.c",))


def test_objects_an_archive_and_a_program():
    lines = ["gcc -Wall -c -o lapi.o lapi.c", "gcc -Wall   -c lua.c", "ar rc liblua.a lapi.o", "ranlib liblua.a", "gcc -o lua -Wl,-E lua.o liblua.a -lm -ldl", "touch all"]
    plan = planned(lines, ROOT)
    assert _files(plan) == [("/p", "lapi.c", "lapi.o"), ("/p", "lua.c", "lua.o")]
    assert [(one.name, one.type) for one in plan.made] == [("liblua.a", "static library"), ("lua", "executable")]
    assert plan.sources_of(plan.made[1]) == ("/p/lua.c", "/p/lapi.c")


def test_a_quiet_makefile_and_its_folders():
    lines = [
        "make: Entering directory '/p'", "make -C src all", "make[1]: Entering directory '/p/src'", "printf '    CC %s\\n' a.o;arm-none-eabi-gcc -Os -MMD -c a.c -o build/a.o",
        "make[1]: Leaving directory '/p/src'", "cd tools && ccache g++ -DNAME='\"x y\"' -o gen gen.cc 2>/dev/null || exit 1", "gcc -shared -fPIC -o libz.so z.o", "make: Leaving directory '/p'",
    ]
    plan = planned(lines, ROOT)
    assert _files(plan) == [("/p/src", "a.c", "build/a.o"), ("/p/tools", "gen.cc", "gen.o")]
    assert plan.entries[1]["arguments"] == ["g++", '-DNAME="x y"', "-o", "gen", "gen.cc"]
    assert [(one.path, one.type) for one in plan.made] == [("/p/tools/gen", "executable"), ("/p/libz.so", "shared library")]


def test_automake_with_libtool():
    lines = [
        "depbase=`echo src/x.lo | sed 's|[^/]*$|.deps/&|;s|\\.lo$||'`;\\", "/bin/sh ./libtool  --tag=CC   --mode=compile gcc -DHAVE_CONFIG_H -I. -g -O2 -MT src/x.lo -MD -MP -MF $depbase.Tpo -c -o src/x.lo src/x.c &&\\",
        "mv -f $depbase.Tpo $depbase.Plo", "gcc -I. -c -o m.o `test -f 'm.c' || echo '../'`m.c", "/bin/sh ./libtool  --tag=CC   --mode=link gcc -g -O2 -o jq m.o src/x.lo  -lm",
    ]
    plan = planned(lines, ROOT)
    assert _files(plan) == [("/p", "src/x.c", "src/x.lo"), ("/p", "m.c", "m.o")]
    assert [plan.sources_of(one) for one in plan.made] == [("/p/m.c", "/p/src/x.c")]


def test_what_compiles_nothing_of_the_project():
    lines = ["echo gcc -c a.c", "gcc -MM a.c > a.d", "gcc -E a.c", "rm -f gcc a.c", "it's a line with a quote left open; gcc -c a.c", "gcc --version", "echo 'int main;' | gcc -x c - -o /dev/null", "gcc -c \\"]
    plan = planned(lines, ROOT)
    assert plan.entries == [] and plan.made == []


def test_several_sources_have_a_command_each():
    plan = planned(["cc -Iinc a.c b.c -oapp"], ROOT)
    assert [entry["arguments"] for entry in plan.entries] == [["cc", "-Iinc", "a.c", "-oapp"], ["cc", "-Iinc", "b.c", "-oapp"]]
    assert plan.made[0].name == "app"
