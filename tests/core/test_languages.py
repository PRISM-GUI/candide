import shutil

import pytest

from candide.core.core import open_workspace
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
        "sub/CMakeLists.txt", "meson.build", "a.h", "icon.svg", "docker/Dockerfile", "Dockerfile-base", ".gitpod.Dockerfile", "Containerfile", "Main.qml",
        "site/index.html", "a.scss",
    )}
    assert list(named.values()) == [
        "rust", "fortran", "fortran", "javascript", "javascript", "go", "shell", "latex", "yaml", "json", "toml",
        "cmake", "meson", "cpp", "xml", "dockerfile", "dockerfile", "dockerfile", "dockerfile", "qml",
        "html", "css",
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


@pytest.mark.skipif(shutil.which("xmllint") is None, reason="xmllint is not installed")
def test_xml_is_formatted_with_its_letters_and_its_entities_as_they_were(tmp_path):
    (tmp_path / "a.xml").write_text('<!DOCTYPE a [<!ENTITY x "y">]>\n<a><b\nid="h\u00e9"/><c>&x;</c></a>', encoding="utf-8")
    core = open_workspace(tmp_path)
    core.documents.open("a.xml")
    (edit,) = core.code_model.formatting_async("a.xml", 2, True).result(20)
    assert edit.new_text == '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE a [\n<!ENTITY x "y">\n]>\n<a>\n  <b id="h\u00e9"/>\n  <c>&x;</c>\n</a>\n'
    core.close()
