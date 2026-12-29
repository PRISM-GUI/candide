"""How large the functions of the built programs are."""

import os
import shutil
import subprocess

import pytest

from candide.core.core import open_workspace
from candide.plugins.binary_sizes import function_bytes, size_facts, with_sizes
from candide.plugins.build_model import BuildModel, Target


def test_what_nm_lists():
    lines = [
        "0000000000004096 0000000000000100 T main",
        "0000000000004200 0000000000000030 t std::vector<int, std::allocator<int> >::push_back(int const&)",
        "0000000000004300 0000000000000020 W A::A()",
        "0000000000004300 0000000000000020 W A::A()",  # the same constructor, twice
        "0000000000004400 0000000000000005 t helper",
        "0000000000004500 0000000000000006 t helper",  # another file's
        "0000000000008000 0000000000000400 D table",
        "0000000000009000 T no_size",
        "nm: x: no symbols",
    ]
    assert function_bytes(lines) == {
        "main": 100, "std::vector<int, std::allocator<int> >::push_back(int const&)": 30, "A::A()": 20, "helper": 11,
    }


def test_the_functions_of_a_mac_program_go_on_to_the_next():
    lines = ["4294967296 0 T __mh_execute_header", "4294967396 0 T _main", "4294967360 0 t _grows", "4294967420 0 S _table", "nm: x: no symbols"]
    assert function_bytes(with_sizes(lines)) == {"_grows": 36, "_main": 0}
    told = ["0010 0005 T a", "0020 0000 T b"]
    assert with_sizes(told) == told


def test_only_the_largest_are_listed_and_all_are_counted():
    facts = size_facts("build/app", [1, 2], {f"f{at}": at for at in range(1, 1001)})
    assert facts[0].value == 500_500 and facts[0].data["functions"] == 1000
    assert len(facts) == 501 and facts[1].message == "f1000"


@pytest.fixture
def built(tmp_path):
    """A project whose build folder has `model.targets`; `compile(name, text)` builds one."""
    if shutil.which("cc") is None or shutil.which("nm") is None or os.name == "nt":
        pytest.skip("needs a compiler and nm")
    folder = tmp_path / "project" / "builddir"
    folder.mkdir(parents=True)
    core = open_workspace(tmp_path / "project")
    model = BuildModel(folder, (
        Target("app", "executable", "a", (str(folder / "app"),)), Target("gone", "executable", "g", ("gone",)),
        Target("x", "static library", "x", ("app",)), Target("out", "executable", "o", (str(tmp_path / "outside"),)),
    ))
    core.commands.command("meson.model")(lambda: model)
    yield core, lambda name, text: _compile(tmp_path / name, text)
    core.close()


def _compile(file, text):
    source = file.parent / "source.c"
    source.write_text(text)
    subprocess.run(["cc", "-O0", "-o", str(file), str(source)], check=True)


_SMALL = "int grows(int x) { return x; }\nint main(void) { return grows(0); }\n"
_LARGE = "int grows(int x) { x += 1; x *= 3; x ^= 7; x += 1; x *= 3; x ^= 7; return x; }\nint main(void) { return grows(0); }\n"


def test_a_real_program_built_twice(built):
    core, compile_ = built
    compile_("project/builddir/app", _SMALL)
    compile_("outside", _SMALL)
    first = core.commands.run("facts.binary_sizes")
    [program] = first["programs"]
    assert program["program"] == "builddir/app" and program["change"] is None and program["functions"] >= 2
    before = next(each for each in first["functions"] if each["name"].lstrip("_") == "grows")
    core.commands.run("facts.binary_sizes")  # nothing new: no run is kept
    assert core.facts.query("select count(*) as n from runs where source = 'binary.sizes'") == [{"n": 1}]
    compile_("project/builddir/app", _LARGE)
    after = next(each for each in core.commands.run("facts.binary_sizes")["functions"] if each["name"] == before["name"])
    assert after["bytes"] > before["bytes"] and after["change"] == after["bytes"] - before["bytes"]
    assert core.commands.run("facts.binary_sizes", program="other") == {"programs": [], "functions": []}
    (core.workspace.root / "builddir" / "app").unlink()
    assert core.commands.run("facts.binary_sizes")["programs"] == []


def test_no_build_folder_is_said(tmp_path):
    core = open_workspace(tmp_path)
    with pytest.raises(RuntimeError, match="none of its build systems has a file here"):
        core.fact_readers["binaries"]()
    core.close()
