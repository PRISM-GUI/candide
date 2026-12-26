"""How deep the stack goes, from what GCC and clang say of each function."""

import pathlib

from candide.core import stack_use
from candide.core.stack_use import Depth, Frame

GCC = r"""graph: { title: "a.cpp"
node: { title: "_Z1qv" label: "int q()\na.cpp:5:47\n80 bytes (static)" }
node: { title: "_Unwind_Resume" label: "void __builtin_unwind_resume(void*)\n<built-in>" shape : ellipse }
edge: { sourcename: "_Z1qv" targetname: "_Unwind_Resume" }
node: { title: "a.cpp:_ZN1nL1hEi" label: "int n::h(int)\na.cpp:3:192\n32 bytes (static)\n0 dynamic objects" }
edge: { sourcename: "a.cpp:_ZN1nL1hEi" targetname: "a.cpp:_ZN1nL1hEi" label: "a.cpp:3:212" }
node: { title: "g" label: "g\n../lib/g.h:70\n16 bytes (dynamic)" }
node: { title: "b" label: "b\n/x/b.h:7:1\n24 bytes (dynamic,bounded)" }
edge: { sourcename: "b" targetname: "a.cpp:_ZN1nL1hEi" label: "a.cpp:3:225" }
edge: { sourcename: "b" targetname: "__indirect_call" label: "a.cpp:4:78" }
}
"""


def _frames(**calls):
    """name=(bytes, "called other")"""
    return {name: Frame(name, name, f"/p/{name}.c", 1, own, calls=frozenset(called.split())) for name, (own, called) in calls.items()}


def test_what_gcc_says():
    found = stack_use.read_calls(GCC, 4, "/p/build")
    assert set(found) == {"_Z1qv", "4:_ZN1nL1hEi", "g", "b"}
    assert found["4:_ZN1nL1hEi"] == Frame("int n::h(int)", "_ZN1nL1hEi", str(pathlib.Path("/p/build/a.cpp")), 3, 32, calls=frozenset({"4:_ZN1nL1hEi"}))
    assert found["b"].calls == {"4:_ZN1nL1hEi", "__indirect_call"} and found["b"].is_bounded and not found["g"].is_bounded


def test_what_clang_says():
    found = stack_use.read_frames("a.cpp:4:_Z1fi\t328\tstatic\n../b.c:3:7:h\t24\tdynamic\nnothing\n", 2, "/p/build")
    assert [(frame.symbol, frame.line, frame.own, frame.is_bounded) for frame in found.values()] == [("_Z1fi", 4, 328, True), ("h", 3, 24, False)]


def test_the_deepest_calls_are_followed():
    found = stack_use.depths(_frames(main=(10, "a b"), a=(100, ""), b=(20, "c"), c=(200, "")))
    assert found == {"main": Depth(230, False, "b"), "a": Depth(100, False), "b": Depth(220, False, "c"), "c": Depth(200, False)}


def test_what_is_not_known_makes_it_at_least():
    found = stack_use.depths(_frames(main=(10, "loop puts"), loop=(100, "loop"), quiet=(5, "")))
    assert found["main"] == Depth(110, True, "loop") and found["loop"].is_least and not found["quiet"].is_least


def test_a_circle_ends():
    found = stack_use.depths(_frames(a=(1, "b"), b=(2, "c"), c=(4, "a")))
    assert found["a"].bytes == 7 and all(depth.is_least for depth in found.values())


def test_a_long_chain_does_not_break_it():
    frames = _frames(**{f"f{at}": (1, f"f{at + 1}") for at in range(5000)}, f5000=(1, ""))
    assert stack_use.depths(frames)["f0"].bytes == 5001


def test_only_what_the_linker_kept():
    frames = _frames(main=(10, ""), unused=(900, ""))
    assert set(stack_use.of_program(frames, {"main", "_start"})) == {"main"} == set(stack_use.of_program(frames, {"_main"}))
    assert set(stack_use.of_program(frames, set())) == {"main", "unused"}


def test_the_profile_has_the_deepest_chains_and_every_function():
    profile = stack_use.stack_profile("The stack of app", _frames(main=(10, "b"), b=(20, "c a"), c=(200, ""), a=(1, ""), task=(50, "puts")))
    assert dict(profile.stacks) == {("main",): 10, ("main", "b"): 20, ("main", "b", "c"): 200, ("task",): 50}
    assert [(row.label, row.own, row.total, row.is_least) for row in profile.rows] == [
        ("main", 10, 230, False), ("b", 20, 220, False), ("c", 200, 200, False), ("task", 50, 50, True), ("a", 1, 1, False),
    ]
    assert profile.total == 230 and profile.functions["task"].path == "/p/task.c"


def test_two_functions_with_one_name_stay_apart():
    frames = {"1:h": Frame("h", "h", "/p/a.c", 3, 10), "2:h": Frame("h", "h", "/p/b.c", 9, 20)}
    profile = stack_use.stack_profile("x", frames)
    assert [row.label for row in profile.rows] == ["h (b.c)", "h (a.c)"] and {stack[0] for stack, _ in profile.stacks} == set(profile.functions)


def test_names_are_said_without_what_they_give():
    names = ["int n::h(int)", "T n::twice(T) [with T = double]", "main", "bool operator==(const A&, const A&)", "std::vector<int> {anonymous}::all(char)", "A::~A()", "constexpr Out n::w(Out, int)::<lambda(iterator)> const [with Out = It; T = std::function<void(int)>]",
             "static R std::_Handler<R(A ...), F>::_M_invoke(const std::_Any&, A&& ...) [with R = void; F = n::X::f()::<lambda(int)>; A = {n::Node&, n::Other&, n::More&}]"]
    assert [stack_use.short_name(name) for name in names] == [
        "n::h", "n::twice [with T = double]", "main", "bool operator==(const A&, const A&)", "{anonymous}::all", "A::~A", "n::w::<…> [with Out = It; T = std::function<void(int)>]",
        "std::_Handler<…>::_M_invoke",
    ]
