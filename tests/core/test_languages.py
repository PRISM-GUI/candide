from candide.core.languages import Languages


def test_python_files_map_to_python():
    languages = Languages.load_builtin()

    assert languages.for_path("a.py").name == "python"
    assert languages.for_path("src/b.pyi").name == "python"


def test_unknown_files_map_to_none():
    assert Languages.load_builtin().for_path("a.unknown") is None


def test_each_language_has_its_files():
    languages = Languages.load_builtin()
    named = {path: languages.for_path(path).name for path in (
        "src/main.rs", "a.f90", "a.F", "a.ts", "a.jsx", "a.go", "a.sh", "a.tex", "a.yml", "a.json", "Cargo.toml",
        "sub/CMakeLists.txt", "meson.build", "a.h",
    )}
    assert list(named.values()) == [
        "rust", "fortran", "fortran", "javascript", "javascript", "go", "shell", "latex", "yaml", "json", "toml",
        "cmake", "meson", "cpp",
    ]


def test_the_protocol_has_its_own_names():
    languages = Languages.load_builtin()
    named = {path: languages.for_path(path).id_of(path) for path in ("a.ts", "a.mts", "a.tsx", "a.js", "a.sh", "refs.bib", "a.rs", "tsconfig.json")}
    assert list(named.values()) == ["typescript", "typescript", "typescriptreact", "javascript", "shellscript", "bibtex", "rust", "jsonc"]


def test_settings_and_build_files_are_not_the_projects_code():
    languages = Languages.load_builtin()
    assert languages.code_for_path("a.rs").name == "rust"
    assert languages.code_for_path("a.yaml") is None and languages.code_for_path("a.unknown") is None


def test_what_a_missing_program_needs_is_said_once():
    """pip, npm or the user: one of them."""
    for language in Languages.load_builtin().all():
        for program in [*language.servers, *language.formatters]:
            assert sum(map(bool, (program.install, program.npm, program.get))) <= 1, program.name
        assert all(server.installable or server.get for server in language.servers), language.name


def test_python_lists_its_servers_and_the_first_is_the_default():
    python = Languages.load_builtin().get("python")

    assert [server.name for server in python.servers] == [
        "basedpyright",
        "ty",
        "pyright",
        "pylsp",
    ]


def test_the_display_name_is_the_files_or_the_capitalised_name():
    languages = Languages.load_builtin()

    assert languages.get("python").display_name == "Python"
    assert languages.get("cpp").display_name == "C++"


def test_cpp_is_served_by_clangd_only():
    cpp = Languages.load_builtin().get("cpp")

    assert [server.name for server in cpp.servers] == ["clangd"]


def test_python_has_a_run_command_and_cpp_has_none():
    languages = Languages.load_builtin()

    assert languages.get("python").run == ["{python}", "-u", "{path}"]
    assert languages.get("cpp").run == []
