import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from candide.core.poetry import Pinned, by_poetry, from_elsewhere, is_package, pinned, refusal, requirement, sources, specifier, standard

POETRY = {
    "tool": {"poetry": {
        "name": "demo-one",
        "version": "1.0",
        "dependencies": {"python": "^3.9", "requests": "^2.31", "pytest": {"version": "^8", "optional": True}},
        "extras": {"test": ["pytest"]},
        "group": {"docs": {"dependencies": {"sphinx": "~7.2"}}},
        "dev-dependencies": {"black": "^24"},
    }},
}


def test_a_file_without_poetry_is_left_as_it_is():
    said = {"project": {"name": "a"}, "tool": {"ruff": {"line-length": 100}}}
    assert standard(said) == said and standard(said) is not said
    assert standard({}) == {} and standard("nonsense") == {} and standard(None) == {}
    assert standard({"tool": {"poetry": "nonsense"}}) == {"tool": {"poetry": "nonsense"}}


def test_what_poetry_says_is_put_in_the_standard_places():
    assert standard(POETRY) == {
        **POETRY,
        "project": {
            "name": "demo-one",
            "requires-python": ">=3.9,<4.0",
            "dependencies": ["requests>=2.31,<3.0"],
            "optional-dependencies": {"test": ["pytest>=8,<9"]},
        },
        "dependency-groups": {"docs": ["sphinx>=7.2,<7.3"], "dev": ["black>=24,<25"]},
    }


def test_a_group_that_the_file_itself_declares_is_kept_as_it_is():
    said = {
        "dependency-groups": {"docs": ["mkdocs"]},
        "tool": {"poetry": {"dependencies": {"python": "*"}, "group": {"docs": {"dependencies": {"sphinx": "^7"}}}}},
    }
    assert standard(said)["dependency-groups"] == {"docs": ["mkdocs"]}
    assert standard(said)["project"] == {"dependencies": []}  # no name, and any Python


def test_a_project_that_takes_any_python_says_nothing_of_it():
    said = {"tool": {"poetry": {"name": "a", "dependencies": {"python": "*", "numpy": "^2"}}}}
    assert standard(said)["project"] == {"name": "a", "dependencies": ["numpy>=2,<3"]}


def test_nothing_of_an_untrusted_file_raises():
    odd = {"tool": {"poetry": {"dependencies": {"python": "^3.9", "x": 3, "y": {"version": ["^1"]}, 4: "^1"}}}}
    assert standard(odd)["project"]["dependencies"] == []
    long_name = {"tool": {"poetry": {"dependencies": {"x" * 300: "^1", "y": "^1" * 100}}}}
    assert standard(long_name)["project"]["dependencies"] == []
    many = {"tool": {"poetry": {"dependencies": {f"x{number}": "^1" for number in range(1500)}}}}
    assert len(standard(many)["project"]["dependencies"]) == 1000


def test_a_need_as_pip_takes_it():
    assert requirement("requests", "^2.31") == ["requests>=2.31,<3.0"]
    assert requirement("x", "*") == ["x"] and requirement("x", {}) == ["x"]
    assert requirement("x", ["^1", "~2"]) == ["x>=1,<2", "x>=2,<3"]
    assert requirement("pytest", {"version": "^8", "extras": ["cov", "mock"], "python": ">=3.9"}) == [
        'pytest[cov,mock]>=8,<9; python_version >= "3.9"'
    ]
    assert requirement("x", {"version": "^1", "markers": "sys_platform == 'linux'", "python": "^3.9"}) == [
        'x>=1,<2; (python_version >= "3.9" and python_version < "4.0") and (sys_platform == \'linux\')'
    ]
    assert requirement("x", {"python": ">=3.9.1,<3.12"}) == ['x; python_full_version >= "3.9.1" and python_version < "3.12"']
    assert requirement("x", {"version": "^1", "markers": "sys_platform == 'linux'"}) == ["x>=1,<2; sys_platform == 'linux'"]


def test_a_need_that_is_a_repository():
    assert requirement("x", {"git": "https://github.com/a/b", "rev": "abc"}) == ["x @ git+https://github.com/a/b@abc"]
    assert requirement("x", {"git": "https://github.com/a/b", "tag": "v1", "subdirectory": "pkg"}) == [
        "x @ git+https://github.com/a/b@v1#subdirectory=pkg"
    ]
    assert Requirement(requirement("x", {"git": "https://github.com/a/b", "branch": "main", "extras": ["e"]})[0]).name == "x"


@pytest.mark.parametrize(("name", "need"), [
    ("--index-url", "^1"), ("x y", "^1"), ("x", {"path": "../x"}), ("x", {"url": "https://x.org/y.zip"}),
    ("x", {"git": "git://x.org/y"}), ("x", {"git": "https://x.org/y", "rev": "--upload"}), ("x", {"git": "https://x.org/y", "subdirectory": "../y"}),
    ("x", {"version": "^1", "extras": ["a b"]}), ("x", {"version": 5}), ("x", {"version": "^1; rm -rf /"}), ("x", [3]),
    ("x", {"version": "^1", "python": "nonsense"}), ("x", {"version": "^1", "markers": "a; b"}), ("x", None), (None, "^1"),
])
def test_a_need_that_is_no_package_is_left_out(name, need):
    assert requirement(name, need) == []


@pytest.mark.parametrize(("said", "there"), [
    ("", ""), ("*", ""), ("^1.2.3", ">=1.2.3,<2.0.0"), ("^1.2", ">=1.2,<2.0"), ("^0.2.3", ">=0.2.3,<0.3.0"), ("^0.0.3", ">=0.0.3,<0.0.4"),
    ("^0.0", ">=0.0,<0.1"), ("^0", ">=0,<1"), ("~1.2.3", ">=1.2.3,<1.3.0"), ("~1.2", ">=1.2,<1.3"), ("~1", ">=1,<2"),
    ("1.2.3", "==1.2.3"), ("=1.2.3", "==1.2.3"), ("1.2.*", "==1.2.*"), (">=1,<2", ">=1,<2"), ("~=1.2", "~=1.2"), ("!=1.3", "!=1.3"),
    (">= 3.10", ">=3.10"), (">=3.9, <4.0", ">=3.9,<4.0"), ("^7.4 || ^8 || ^9", ">=7.4,<10"), ("^1 || ^3", ">=3,<4"), ("^2.7 || ^3.6 || ^4", ">=3.6,<5"), ("^9 || ^8", ">=8,<9"),
    (">=1,<2 || >=2", ">=1"), ("1.0 || 2.0", "==2.0"), ("^1.0b2", ">=1.0b2,<2.0"),
    ("1.2.dev0", "==1.2.dev0"), ("^1.2.dev0", ">=1.2.dev0,<2.0"),
])
def test_the_versions_poetry_writes_as_pep_440(said, there):
    assert specifier(said) == there
    assert SpecifierSet(there) is not None  # what pip and uv accept
    assert Requirement(f"x{there}").name == "x"


@pytest.mark.parametrize("said", ["^", "~", ">=", "=", "nonsense", "^1 ||", "|| ^1", ">=1,<2 || x", ">=1.2.*", "x" * 300, None])
def test_a_version_that_is_not_understood(said):
    assert specifier(said) is None


def test_the_indexes_poetry_names():
    said = {"tool": {"poetry": {"source": [
        {"name": "PyPI", "url": "https://pypi.org/simple"},
        {"name": "mine", "url": "https://pypi.mine.example/simple"},
        {"name": "corp", "url": "https://pypi.corp.example/simple", "priority": "supplemental"},
        {"name": "old", "url": "https://old.example/simple", "secondary": True},
        {"name": "first", "url": "https://first.example/simple", "priority": "default"},
        {"name": "one", "url": "https://one.example/simple", "priority": "explicit"},
    ]}}}
    assert sources(said) == (
        "--index-url https://pypi.mine.example/simple",
        "--extra-index-url https://pypi.corp.example/simple",
        "--extra-index-url https://old.example/simple",
        "--extra-index-url https://first.example/simple",
    )


def test_pypi_named_as_the_index_puts_the_others_beside_it():
    said = {"tool": {"poetry": {"source": [
        {"name": "PyPI", "url": "https://pypi.org/simple", "priority": "primary"},
        {"name": "mine", "url": "https://pypi.mine.example/simple"},
    ]}}}
    assert sources(said) == ("--extra-index-url https://pypi.mine.example/simple",)


SOURCES = [
    {"name": "one", "url": "https://one.example/simple", "priority": "explicit"},
    {"name": "Two", "url": "https://two.example/simple", "priority": "explicit"},
    {"name": "locked", "url": "https://user:pw@locked.example/simple", "priority": "explicit"},
]


def _saying(**poetry):
    return {"tool": {"poetry": {"name": "demo", "source": SOURCES, **poetry}}}


def test_a_need_that_names_its_index_is_tied_to_it():
    said = _saying(
        dependencies={"X_y": {"version": "^1", "source": "one"}, "z": "^1"},
        group={"dev": {"dependencies": {"d": {"version": "*", "source": "two"}, "e": {"version": "^2", "source": "PyPI"}}}},
    )
    assert sources(said) == ()
    assert pinned(said) == (
        Pinned("", "x-y", "X_y>=1,<2", "https://one.example/simple"),
        Pinned("dev", "d", "d", "https://two.example/simple"),
        Pinned("dev", "e", "e>=2,<3", "https://pypi.org/simple"),
    )


def test_a_need_of_several_indexes_names_each_for_its_system():
    cpu, gpu = "sys_platform == 'darwin'", "sys_platform == 'linux'"
    said = _saying(dependencies={"torch": [{"version": "2.5.1", "source": "one", "markers": cpu}, {"version": "2.5.1", "source": "two", "markers": gpu}]})
    assert [(each.need, each.index) for each in pinned(said)] == [
        (f"torch==2.5.1; {cpu}", "https://one.example/simple"), (f"torch==2.5.1; {gpu}", "https://two.example/simple"),
    ]


def test_an_index_that_poetry_adds_to_the_project_table():
    said = {"project": {"dependencies": ["x>=1.4"], "optional-dependencies": {"more": ["y"]}}, **_saying(dependencies={"x": {"source": "one"}, "y": {"source": "two"}, "gone": {"source": "one"}})}
    assert [(each.place, each.need) for each in pinned(said)] == [("", "x>=1.4"), ("more", "y")]


@pytest.mark.parametrize(("poetry", "why"), [
    ({"dependencies": {"x": {"version": "*", "source": "locked"}}}, "its index 'locked' has an address"),
    ({"dependencies": {"x": [{"version": "*", "source": "locked"}, "*"]}}, "its index 'locked' has an address"),
    ({"group": {"a": {"dependencies": {"x": {"version": "*", "source": "locked"}}}}}, "its index 'locked' has an address"),
    ({"dependencies": {"x": {"version": "*", "source": "nowhere"}}}, "x comes from the index 'nowhere'"),
    ({"source": [{"name": "corp", "url": "http://corp.example/simple"}]}, "its index 'corp' has an address"),
    ({"source": [{"name": "corp", "url": "http://corp.example/simple", "priority": "supplemental"}]}, "its index 'corp' has an address"),
    ({"dependencies": {"x": {"version": "*", "source": "one"}}}, ""), ({}, ""),
])
def test_an_index_that_cannot_be_asked_is_said(poetry, why):
    assert refusal(_saying(**poetry)).startswith(why) and bool(refusal(_saying(**poetry))) == bool(why)


@pytest.mark.parametrize("url", [
    "http://x.example/simple", "https://user:pw@x.example/simple", "https://x.example/ simple", "x.example", "https://x.example/\n--upload-file",
    "https://x.example/simple\n", 3, None,
])
def test_an_address_that_is_no_index_of_pips_is_left_out(url):
    assert sources({"tool": {"poetry": {"source": [{"name": "mine", "url": url}]}}}) == ()


def test_the_sources_of_a_file_that_is_not_understood():
    assert sources({"tool": {"poetry": {"source": "nonsense"}}}) == ()
    assert sources({"tool": {"poetry": {"source": ["nonsense", {"name": "a"}]}}}) == ()
    assert sources({"tool": {"poetry": {"source": [{"name": "a", "url": "https://a.example/simple"}]}}}) == ("--index-url https://a.example/simple",)


def test_what_pypi_may_have_under_another_owner():
    said = {"tool": {"poetry": {"dependencies": {"a": {"path": "../a"}, "b": "^1", "c": [{"git": "https://x.org/c"}, {"version": "*"}]}, "group": {"dev": {"dependencies": {"d": {"version": "*", "source": "mine"}}}}}}}
    assert from_elsewhere(said) == {"a", "c", "d"} and from_elsewhere({}) == set()


def test_what_makes_a_project_one_of_poetry_s():
    assert by_poetry({"tool": {"poetry": {"dependencies": {"python": "^3.9"}}}})
    assert not by_poetry({"project": {"name": "a"}, "tool": {"poetry": {"dependencies": {"python": "^3.9"}}}})
    assert not by_poetry({"tool": {"poetry": {"name": "a"}}})
    assert not by_poetry({}) and not by_poetry({"tool": "nonsense"})


def test_whether_poetry_can_build_the_project(tmp_path):
    said = {"tool": {"poetry": {"name": "Demo.One", "dependencies": {"python": "^3.9"}}}}
    assert is_package(tmp_path, said) is False
    (tmp_path / "Demo_One").mkdir()
    assert is_package(tmp_path, said) is True
    (tmp_path / "src" / "demo_one").mkdir(parents=True)
    assert is_package(tmp_path, {"tool": {"poetry": {"name": "demo-one"}}}) is True
    assert is_package(tmp_path, {"tool": {"poetry": {"name": "demo-one", "package-mode": False}}}) is False
    assert is_package(tmp_path, {"tool": {"poetry": {"name": "other", "packages": [{"include": "demo_one"}]}}}) is True
    assert is_package(tmp_path, {"tool": {"poetry": {"name": "other"}}}) is False
    assert is_package(tmp_path, {"tool": {"poetry": {"name": "--no-deps"}}}) is False
    assert is_package(tmp_path, {}) is False
