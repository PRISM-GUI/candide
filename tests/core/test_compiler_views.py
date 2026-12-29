"""The macros replaced and the optimizers' remarks, from what GCC 16 and clang 22 wrote."""

import posixpath

import pytest

from candide.core.compiler_views import _short, expanded, remarks, told

FILE = "/p/a.cpp"
GCC = """a.cpp:15:20: optimized:  Inlining float half(float)/1641 into void scale(float*, const float*, std::size_t)/1649.
a.cpp:9:20: optimized:   Inlining constexpr bool __gnu_cxx::operator==(const __normal_iterator<const float*>&) requires requires [with _T = int]/12 into float sum(int)/1.
/usr/include/c++/16/bits/stl_vector.h:999:16: optimized:   Inlining constexpr int f(int)/3 into int g()/4.
a.cpp:14:31: optimized: loop vectorized using 16 byte vectors and unroll factor 4
a.cpp:14:31: optimized: loop turned into non-loop; it never loops
a.cpp:14:31: optimized: loop with 2 iterations completely unrolled (header execution count 36207767)
a.cpp:13:5: missed: statement clobbers memory: _16 = __cxa_allocate_exception (8);
a.cpp:24:23: missed: couldn't vectorize loop
a.cpp:24:46: missed: not vectorized: no vectype for stmt: _4 = *_3;
 scalar_type: const float
""".splitlines()
CLANG = """a.cpp:15:16: remark: 'half(float)' inlined into 'scale(float*, float const*, unsigned long)' with (cost=-15030, threshold=375) at callsite scale:3:16; [-Rpass=inline]
a.cpp:9:18: remark: 'std::vector<float>::end() const' inlined into 'sum(std::vector<float> const&)' with (cost=always): always inline attribute at callsite sum:2:18; [-Rpass=inline]
a.cpp:14:5: remark: vectorized loop (vectorization width: 4, interleaved count: 2) [-Rpass=loop-vectorize]
a.cpp:24:5: remark: loop not vectorized: instruction cannot be vectorized [-Rpass-analysis=loop-vectorize]
a.cpp:24:5: remark: loop not vectorized [-Rpass-missed=loop-vectorize]
""".splitlines()


def _said(lines):
    # The compiler's texts name files as Linux writes them: their parts end as it ends them, on every system.
    return [(one.place[1], one.is_done, one.said) for one in remarks(lines, "/p", posixpath.normpath) if one.place[0] == FILE]


def test_what_gcc_did_and_could_not_do():
    assert _said(GCC) == [
        (15, True, "half() is inlined"),
        (14, True, "loop vectorized using 16 byte vectors and unroll factor 4"), (14, True, "loop with 2 iterations completely unrolled"),
        (24, False, "couldn't vectorize loop"), (24, False, "not vectorized: no vectype for stmt"),
    ]


def test_what_clang_did_and_could_not_do():
    assert _said(CLANG) == [
        (15, True, "half() is inlined"), (14, True, "vectorized loop (vectorization width: 4, interleaved count: 2)"),
        (24, False, "loop not vectorized: instruction cannot be vectorized"), (24, False, "loop not vectorized"),
    ]


def test_the_remarks_are_below_their_line_what_was_refused_first():
    source = ["", "    for (;;)", "        x();", "}"]
    lines = ["a.cpp:2:1: optimized: loop unrolled", "a.cpp:2:1: missed: couldn't vectorize loop", "a.cpp:3:1: missed: not vectorized: why", "a.cpp:3:1: missed: not vectorized: resx 5", "a.cpp:3:1: optimized:  Inlining int x()/1 into int y()/2.", "a.cpp:4:1: optimized: past them"]
    listing = told(remarks(lines, "/p", posixpath.normpath), source, FILE, (1, 3))
    assert listing.text.split("\n") == ["2: for (;;)", "    \u2717 not vectorized: why", "    \u2713 loop unrolled", "", "3: x();", "    \u2713 x() is inlined"]
    assert [place[1] for place in listing.places] == [2, 2, 2, 3, 3, 3]
    refused = ["a.cpp:2:1: missed: couldn't vectorize loop", "a.cpp:3:9: missed: not vectorized: why.", "a.cpp:3:1: missed: couldn't vectorize loop"]
    assert told(remarks(refused, "/p", posixpath.normpath), source, FILE, (1, 3)).text.split("\n") == ["2: for (;;)", "    \u2717 not vectorized: why", "", "3: x();", "    \u2717 couldn't vectorize loop"]
    assert told([], source, FILE, (1, 3)).text == ""


def test_a_name_that_the_compiler_escaped_is_the_file_it_names():
    text = '# 1 "/p/caf\\303\\251.c"\nint x;\n# 9 "/p/caf\\303\\251.c"\nint y;\n'
    assert expanded(text, "/p/caf\u00e9.c", (1, 1), "/p", posixpath.normpath).text == "int x;"


def test_only_the_lines_asked_for_with_their_macros_replaced():
    text = '# 0 "a.cpp"\n# 1 "/usr/x.h" 1\nint x;\n# 2 "a.cpp" 2\n\nfloat f(float x) {\n    return ((x) * (x));\n}\n# 9 "a.cpp"\nint after;\n# 5 "a.cpp"\n    int again;\n'
    listing = expanded(text, FILE, (3, 5), "/p", posixpath.normpath)
    assert listing.text == "float f(float x) {\n    return ((x) * (x));\n}\n    int again;"
    assert listing.places == ((FILE, 3), (FILE, 4), (FILE, 5), (FILE, 5))


@pytest.mark.parametrize(("function", "name"), [
    ("constexpr bool std::vector<_Tp, _Alloc>::empty() const [with _Tp = char; _Alloc = std::allocator<char>]", "std::vector::empty()"),
    ("constexpr decltype (__cont.size()) std::size(const _Container&) [with _Container = std::vector<char>]/12", "std::size()"),
    ("constexpr __gnu_cxx::__normal_iterator<_Iterator, _Container>& __gnu_cxx::__normal_iterator<_Iterator, _Container>::operator++() [with _Iterator = int*]", "__gnu_cxx::__normal_iterator::operator++()"),
    ("constexpr bool std::operator==(const pair<_T1, _T2>&, const pair<_U1, _U2>&) requires requires{x;} [with _T1 = int]", "std::operator==()"),
    ("void cdf::{anonymous}::fill(char*, const missing_t&)::<lambda(std::size_t, std::size_t)>", "a lambda"),
    ("operator().isra", "a call operator"), ("int Shape::operator()(int) const", "Shape::operator()()"),
    ("float half(float)/1641", "half()"), ("half(float)", "half()"), ("int area.constprop(int)", "area.constprop()"),
    ("std::vector<float, std::allocator<float> >::end() const", "std::vector::end()"), ("main", "main()"),
], ids=[str(at) for at in range(12)])
def test_a_function_is_said_by_its_name(function, name):
    assert _short(function) == name
