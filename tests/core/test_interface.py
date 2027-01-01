"""What breaks between two versions of a library's interface, in C++ and in Python."""

import time

import pytest

from candide.core.cpp_declarations import cpp_declarations
from candide.core.interface import compare
from candide.core.python_declarations import python_declarations


def _cpp(old, new):
    return {change.name: (change.kind, change.breaks) for change in compare(cpp_declarations(old), cpp_declarations(new))}


def _names(text):
    return [each.name for each in cpp_declarations(text)]


def _python(old, new, path="pkg/a.py"):
    return {change.name: (change.kind, change.breaks) for change in compare(python_declarations(old, path), python_declarations(new, path))}


def test_what_a_header_declares():
    text = """
#ifndef A_H
#define A_H
#include <vector>
namespace lib { inline namespace v1 {
class Other;
template <typename T, int N = 3>
class LIB_DECL Shape final : public Base<T>, private Hidden {
    Q_OBJECT
    Q_PROPERTY(int size READ size WRITE setSize)
public:
    explicit Shape(int size = 0) : Base<T>{size}, m_size(size) { if (size < 0) { throw 1; } }
    virtual ~Shape() = default;
    bool operator()(int a) const { return a > m_size; }
    Shape& operator=(const Shape&) = delete;
    auto sides() const -> std::vector<std::pair<int, int>>;
    enum class Kind { Round, Square = 4 };
    std::function<void(int, int)> changed;
    void (*callback)(int);
    int first, *second = nullptr, third[4];
Q_SIGNALS:
    void moved();
protected:
    unsigned flags : 3;
private:
    virtual void draw() = 0;
    int m_size{};
};
namespace detail { void hidden(); }
inline void Shape<int>::later() {}
constexpr double ratio = 1e-10;
using Sizes = std::vector<int>;
}}
extern "C" { int plain(void); }
#endif
"""
    shape = "lib::v1::Shape"
    assert _names(text) == [
        shape, *(f"{shape}::{name}" for name in (
            "Shape", "~Shape", "operator()", "sides", "Kind", "Kind::Round", "Kind::Square", "changed", "callback", "first", "second", "third", "moved",
            "flags", "draw")), "lib::v1::ratio", "lib::v1::Sizes", "plain",
    ]  # fmt: skip
    found = {each.name: each for each in cpp_declarations(text)}
    assert found[shape].bases == ("public Base<T>",) and found[shape].final and found[shape].line == 7
    assert found[f"{shape}::sides"].result == "std::vector<std::pair<int, int>>"
    assert found[f"{shape}::second"].result == "int*" and found["plain"].parameters == ()


@pytest.mark.parametrize("old, new, why", [
    ("void f(int a);", "void f(int b, int c = 0);", None),
    ("void f(QString a);", "void f(const QString& a);", None),
    ("void f(int a);", "inline void f(int a) { g(); }", None),
    ("typedef std::vector<int> f;", "using f = std::vector<int>;", None),
    ("int f();", "int f() noexcept;", None),
    ("void f(int a);", "void f(int a, int b);", "b must be given too"),
    ("void f(int a = 1);", "void f(int a);", "a must be given now"),
    ("void f(int a);", "void f(long a);", "a is long, it was int"),
    ("void f(int a);", "void f();", "it takes fewer arguments: no a any more"),
    ("int f();", "long f();", "it gives long, it gave int"),
    ("void f(int a);", "", "it is gone"),
    ("void f(const char* a);", "void f(char* a);", "a is char*, it was const char*"),
    ("void f(char* a);", "void f(const char* a);", None),
    ("void f(T& a);", "void f(const T& a);", None),
    ("void f(const QList<int*>& a);", "void f(QList<int*> a);", None),
    ("HRESULT f();", "DWORD f();", "it gives DWORD, it gave HRESULT"),
    ("DWORD* f;", "HANDLE* f;", "its type or value is another"),
    ("QList<DWORD> f();", "QList<HANDLE> f();", "it gives QList<HANDLE>, it gave QList<DWORD>"),
    ("LIB_API int f();", "int f();", None),
    ("LIB_API DWORD WINAPI f();", "LIB_API DWORD WINAPI f();", None),
    ("enum f : int;", "enum f : int { A };", None),
    ("enum f : int; enum f : int { A };", "enum f : int { A };", None),
    ("const T f();", "[[nodiscard]] constexpr T f();", None),
    ("const T* f();", "T* f();", None),
    ("T* f(int a);", "template <class U> U* f(int a); T* f(int a, int b = 0);", None),
    ("DWORD WINAPI f();", "HANDLE WINAPI f();", "it gives HANDLE, it gave DWORD"),
    ("DWORD WINAPI f();", "DWORD f();", None),
    ("API f();", "API f();", None),
    ("void f(char*& p);", "void f(const char*& p);", "p is const char*&, it was char*&"),
    ("void f(const T&& p);", "void f(T&& p);", "p is T&&, it was const T&&"),
    ('#if A\nauto a = "{";\n#else\nvoid f();\n#endif', "void f();", None),
    ("// a/*\nvoid f();", "void f(); // }", None),
    ('#if A // {\n#else\nvoid f();\n#endif', "void f();", None),
    ("void f(int a); void f();", "void f();", "these arguments are no longer taken"),
    ("void f(const std::string& a);", "void f(std::string const& a);", None),
    ("void f(const T* a);", "void f(T const* a);", None),
    ("void f(T* const a);", "void f(T* a);", None),
    ("const QList<int>& f();", "QList<int> const& f();", None),
    ("const int f = 1;", "int const f = 1;", None),
    ("const T& f();", "T& f();", None),
    ("void f();", "bool f();", None),
    ("bool f();", "void f();", "it gives void, it gave bool"),
    ("T& f();", "const T& f();", "it gives const T&, it gave T&"),
    ('extern "C" { void f(); }', 'extern "C" void f();', None),
    ('extern "C" { extern int f; }', 'extern "C" int f;', None),
])  # fmt: skip
def test_a_function_that_changed(old, new, why):
    changes = _cpp(old, new)
    assert changes.get("f", ("", ""))[1] == (why or "")


@pytest.mark.parametrize("old, new, name, why", [
    ("A(QObject* p);", "A();", "A::A", "it takes fewer arguments: no p any more"),
    ("void m() const;", "void m();", "A::m", "a const object can no longer call it"),
    ("static void m();", "void m();", "A::m", "it needs an object now"),
    ("virtual void m(int a);", "virtual void m(int a, int b = 0);", "A::m", "those that override it no longer do"),
    ("virtual void m();", "virtual void m() const;", "A::m", "those that override it no longer do"),
    ("virtual void m();", "void m();", "A::m", "it can no longer be overridden"),
    ("virtual void m() {}", "virtual void m() = 0;", "A::m", "a class derived from it must now define it"),
    ("", "virtual void m() = 0;", "A::m", "a class derived from it must now define it"),
    ("void m();", "protected: void m();", "A::m", "only derived classes may use it now"),
    ("void m();", "private: void m();", "A::m", "it is gone"),
    ("enum E { One, Two };", "enum E { Two };", "A::E::One", "it is gone"),
    ("virtual const T& m();", "virtual T& m();", "A::m", "it gives T&, it gave const T&"),
])  # fmt: skip
def test_a_class_whose_member_changed(old, new, name, why):
    assert _cpp(f"class A {{ public: {old} }};", f"class A {{ public: {new} }};")[name][1] == why


def test_a_class_that_went_is_said_once_and_one_that_moved_is_not():
    assert _cpp("struct A { int a; struct B { int b; }; };", "") == {"A": ("removed", "it is gone")}
    one, other = cpp_declarations("struct A { int a; };", "a.h"), cpp_declarations("struct A { int a; };", "b/a.h")
    assert compare(one, other) == []


def test_what_moves_to_a_base_is_still_there():
    old = "struct Base {}; struct A : Base { void m(); }; struct B : Base {};"
    new = "struct Base {}; struct Mid : Base { void m(); }; struct A : Mid {}; struct B : Mid {};"
    assert not [name for name, (_kind, why) in _cpp(old, new).items() if why]
    assert _cpp("struct B { void m(); }; struct A { void m(); };", "struct B { void m(); }; struct A : protected B {};")["A::m"][1] == "it is gone"
    assert _cpp("struct A : B, C {};", "struct A : B {};")["A"] == ("changed", "it no longer derives from C")
    assert _cpp("struct A : B {};", "struct D {}; struct A : D {};")["A"][1] == "it no longer derives from B"
    assert _cpp("struct A : B {};", "struct A : D {};")["A"][1] == "it derives from D now, not from B: it breaks nothing only if the first is one"
    assert _cpp("struct A : B {};", "struct D : B {}; struct A : D {};")["A"][1] == ""


@pytest.mark.parametrize("old, new, why", [
    ("struct A : B<int> {};", "struct A : B<float> {};", "it no longer derives from B<int>"),
    ("class A : public B<int, 3> {};", "struct A : virtual B<int, 3> {};", ""),
    ("template <class T> struct A : B<T> {};", "template <class U> struct A : B<U> {};", ""),
    ("struct A : one::C {};", "struct A : two::C {};", "it no longer derives from one::C"),
    ("struct A : one::C {};", "using namespace one; struct A : ::one::C {};", ""),
    ("struct A : other::C {};", "struct A : another::C {};", "it derives from another::C now, not from other::C: it breaks nothing only if the first is one"),
    ("struct A : other::E {};", "using other::E; struct A : E {};", ""),
])  # fmt: skip
def test_a_base_is_another_by_its_namespace_or_its_arguments(old, new, why):
    library = "template <class T, int N = 1> struct B {}; namespace one { struct C {}; } namespace two { struct C {}; }"
    assert _cpp(library + old, library + new).get("A", ("", ""))[1] == why


def test_a_base_of_another_library_is_not_the_one_of_the_same_short_name():
    library = "namespace util { struct B { void m(); }; }"
    old = f"{library} struct A {{ void m(); }};"
    assert _cpp(old, f"{library} struct A : other::B {{}};")["A::m"][1] == "it is gone"
    assert _cpp(old, f"{library} using util::B; struct A : B {{}};")["A::m"][1] == ""


def test_a_python_base():
    assert _python("class A(Generic[K, V]): pass", "class A(typing.Generic[K, V]): pass").get("pkg.a.A", ("", ""))[1] == ""
    assert _python("class A(m.B): pass", "class A(B): pass").get("pkg.a.A", ("", ""))[1] == ""
    assert _python("class B: pass\nclass A(B): pass", "class B: pass\nclass A: pass")["pkg.a.A"][1] == "it no longer derives from B"


def test_a_base_is_the_one_its_name_means_there():
    bases = "namespace a { struct B { MEMBER }; } namespace b { struct B { void m(); }; } namespace a { struct A : B { OWN }; }"
    old = bases.replace("MEMBER", "").replace("OWN", "void m();")
    assert _cpp(old, old.replace("struct A : B { void m(); }", "struct A : B {}"))["a::A::m"][1] == "it is gone"
    assert _cpp(old, bases.replace("MEMBER", "void m();").replace("OWN", ""))["a::A::m"][1] == ""


def test_branches_that_each_open_a_brace_are_read_once():
    text = "#ifdef GL\nclass A : public B {\n#else\nclass A : public C {\n#endif\npublic:\n  void m();\n#if X\n  void n();\n#else\n  void o();\n#endif\n};\nvoid after();"
    assert _names(text) == ["A", "A::m", "A::n", "A::o", "after"]


@pytest.mark.parametrize("text", ["", "{", "}", "class", "class A {", "f(", "template<", "#if\n#else", "#endif", "operator", "enum {", "using", "= 0;", "a<b;", "[[", '"', "~", "int (*", ";;;"])  # fmt: skip
def test_what_is_no_header_is_read_without_failing(text):
    cpp_declarations(text)


@pytest.mark.parametrize("old, new, why", [
    ("def f(a): pass", "def f(a, b=1, *, c=2): pass", ""),
    ("def f(a): pass", "def f(a, b): pass", "b must be given too"),
    ("def f(a): pass", "def f(b): pass", "a is named b"),
    ("def f(a, /): pass", "def f(b, /): pass", None),
    ("def f(a, *, c=1): pass", "def f(a): pass", "c is no longer taken"),
    ("def f(*, c=1): pass", "def f(*, c): pass", "c must be given too"),
    ("def f(x): pass", "def f(x, /): pass", "x can no longer be given by its name"),
    ("def f(x, /): pass", "def f(y): pass", ""),
    ("def f(*, x=1): pass", "def f(**more): pass", ""),
    ("def f(*, x=1): pass", "def f(x=1, /): pass", "x is no longer taken"),
    ("def f(*, x): pass", "def f(x): pass", ""),
    ("def f(a, b=1): pass", "def f(*args, **more): pass", ""),
    ("def f(a, b=1): pass", "def f(*args): pass", "a can no longer be given by its name"),
    ("def f(*args): pass", "def f(a=1): pass", "it takes fewer arguments: no *args any more"),
    ("def f(a, *args): pass", "def f(a, *more): pass", None),
    ("def f(): pass", "async def f(): pass", "it gives a coroutine, it gave a value"),
    ("def f(): pass", "", "it is gone"),
    ("def _f(): pass", "", None),
    ("def f(): pass\n__all__ = ['g']", "", None),
])  # fmt: skip
def test_a_python_function_that_changed(old, new, why):
    changes = _python(old, new)
    assert (changes.get("pkg.a.f", ("", None))[1]) == why


def test_a_python_class():
    old = "class A:\n    size = 1\n    def m(self, a): pass\n    @property\n    def p(self): pass\n    @staticmethod\n    def s(a): pass"
    new = "class A:\n    def m(self, a, b): pass\n    p = 1\n    @staticmethod\n    def s(a): pass"
    assert _python(old, new) == {"pkg.a.A.m": ("changed", "b must be given too"), "pkg.a.A.size": ("removed", "it is gone"), "pkg.a.A.p": ("changed", "")}


def test_an_attribute_that_can_no_longer_be_set():
    attribute, property_ = "class A:\n    p = 1", "class A:\n    @property\n    def p(self): pass"
    settable = f"{property_}\n    @p.setter\n    def p(self, value): pass"
    assert _python(attribute, property_)["pkg.a.A.p"] == ("changed", "it can no longer be set")
    assert not _python(attribute, settable) and not _python(property_, settable)["pkg.a.A.p"][1]


def test_a_private_module_offers_only_what_its_package_takes_from_it():
    assert python_declarations("def f(): pass", "pkg/_a.py") == []
    assert [each.name for each in python_declarations("from ._a import f, _g\nimport os", "src/pkg/__init__.py")] == ["pkg.f"]
    assert python_declarations("def f(:", "pkg/a.py") == []


def test_members_after_a_macro_and_a_constructor_named_as_one():
    assert _names("class UUID { Q_OBJECT\npublic:\n UUID(int a);\n Q_INVOKABLE void f(); };") == ["UUID", "UUID::UUID", "UUID::f"]


def test_brackets_that_close_together_hide_nothing():
    assert _names("int a[b[0]]; void f(); struct [[nodiscard]] S { }; int g();") == ["a", "f", "S", "g"]


@pytest.mark.parametrize("text", ["a<" * 20000, "template<" * 8000, "{" * 20000, "namespace a {" * 3000, "#if\n" * 5000, "Q_X(a)\n" * 20000, "int a" + ", a" * 20000 + ";",
    "/*a" * 40000, 'R"(x' * 40000, '\\"' * 40000, "int x" + "[0]" * 20000 + ";"])  # fmt: skip
def test_a_hostile_header_takes_no_time(text):
    start = time.monotonic()
    cpp_declarations(text)
    assert time.monotonic() - start < 5


def test_a_library_of_many_classes_and_overloads_is_compared_in_time():
    bases = ", ".join(f"public B{at}" for at in range(300))
    many = "".join(f"struct B{at} {{}};" for at in range(300)) + "".join(f"void g(int a{at}, T{at} b);" for at in range(3000))
    old = cpp_declarations(f"{many} struct A : {bases} {{ {''.join(f'void m{at}();' for at in range(300))} }};")
    new = cpp_declarations(f"{many.replace('T', 'U')} struct A : {bases} {{}};")
    start = time.monotonic()
    assert sum(change.name.startswith("A::") for change in compare(old, new)) == 300
    assert time.monotonic() - start < 10
