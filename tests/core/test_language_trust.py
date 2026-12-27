"""Opening a file of a folder the user does not trust starts its language's server, and a save its formatter: none of them may
run what that folder brings, nor ask the network what its files say."""

import pytest

from candide.core.languages import Languages

SERVED = "language server"  # the formatter that is the server itself: the server's own line counts

# What each program that starts anywhere reads of the project, and why that is harmless. A new one is either `trusted_only`
# in its toml, or here with its reason, looked up in what it does.
HARMLESS = {
    ("arduino", "clang-format"): "as cpp",
    ("cpp", "clangd"): ".clangd and .clang-tidy give flags and checks; a remote index is refused from a project, and it asks a compiler only with --query-driver, given in a trusted folder",
    ("cpp", "clang-format"): ".clang-format gives a layout",
    ("fortran", "fprettify"): ".fprettify.rc gives a layout: its options name no program and no other file",
    ("css", "vscode-css-language-server"): "it reads the text it is given, and the names beside it to complete them",
    ("html", "vscode-html-language-server"): "as css; it asks for the types a page's scripts import, which are data, and runs none",
    ("json", "vscode-json-language-server"): "`untrusted` in its toml: it reads no schema a file names",
    ("meson", "meson format"): "meson.format and .editorconfig give a layout",
    ("python", "basedpyright"): "it runs the Python it is told, which is the project's own only when that is trusted (python_lang)",
    ("python", "pyright"): "as basedpyright",
    ("python", "ty"): "ty.toml and pyproject.toml give rules and folders; it runs no Python",
    ("python", "pylsp"): "setup.cfg and tox.ini give rules; rope, pylint and flake8, which run code, are off and no project turns them on",
    ("python", "ruff"): "ruff.toml and pyproject.toml give rules; it has no plugins",
    ("python", "black"): "pyproject.toml gives a layout; it has no plugins",
    ("shell", "bash-language-server"): "its settings come from Candide only; shellcheck, which it runs, reads .shellcheckrc: rules, and files to follow",
    ("shell", "shfmt"): ".editorconfig gives a layout",
    ("verilog", "verible"): "it reads the text it is given and no configuration",
    ("vhdl", "ghdl"): "it reads the copy of the text it is given",
    ("xml", "xmllint"): "it reads no other file, unfolds no entity and asks no network (`--nonet`)",
}


def _programs():
    return {
        (language.name, program.name): program
        for language in Languages.load_builtin().all()
        for program in (*language.servers, *language.formatters)
        if program.name != SERVED
    }


def test_every_server_and_formatter_needs_trust_or_says_why_not():
    assert {key for key, program in _programs().items() if not program.trusted_only} == set(HARMLESS)


@pytest.mark.parametrize("key", [
    ("rust", "rust-analyzer"), ("fortran", "fortls"), ("go", "gopls"), ("latex", "texlab"), ("cmake", "neocmakelsp"), ("cmake", "gersemi"),
    ("javascript", "typescript-language-server"), ("javascript", "prettier"), ("yaml", "yaml-language-server"), ("yaml", "prettier"),
    ("json", "prettier"), ("html", "prettier"), ("css", "prettier"), ("toml", "tombi"), ("arduino", "arduino-language-server"), ("verilog", "slang-server"), ("vhdl", "vhdl_ls"),
    ("dockerfile", "docker-langserver"), ("qml", "pyside6-qmlls"), ("qml", "qmlls"),
])
def test_what_obeys_the_project_needs_trust(key):
    assert _programs()[key].trusted_only


def test_none_installs_anything_by_itself():
    programs = _programs()
    assert "--disable_autoupdate" in programs["fortran", "fortls"].command
    assert programs["javascript", "typescript-language-server"].settings["disableAutomaticTypingAcquisition"] is True
