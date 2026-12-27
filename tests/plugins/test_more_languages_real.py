"""The languages that only have a toml, with their real servers and formatters where those are installed."""

import http.server
import subprocess
import threading
import time

import pytest

from candide.core import server_choice
from candide.core.core import open_workspace
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust

FORTRAN = """\
module m
contains
  integer function add(a, b)
    integer, intent(in) :: a, b
    add = a + b
  end function add
end module m
program p
use m
print *, add(1, 2)
end program p
"""
RUST = """\
fn add(a: i32, b: i32) -> i32 { a + b }
fn main() { let text: String = add(1, 2); }
"""


def _needs(language, core):
    server = server_choice.chosen(core.languages.get(language))
    if not server_choice.installed(server):
        pytest.skip(f"{server.name} is not installed")
    if server.name == "rust-analyzer" and subprocess.run([server_choice.command(server)[0], "--version"], capture_output=True).returncode:
        pytest.skip("rust-analyzer does not run")


@pytest.fixture
def opened(tmp_path):
    """Opens a file of a trusted project: its core, once its server is there."""
    cores = []
    Trust().trust(tmp_path)

    def open_(path, text):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
        core = open_workspace(tmp_path)
        cores.append(core)
        name = core.languages.for_path(path).name
        _needs(name, core)
        core.workspace.watch()
        core.documents.open(path)
        assert core.code_model.provider_of(name).wait_ready(30)
        return core

    yield open_
    for core in cores:
        core.close()


def _at(path, line, column):
    return Location(path, Range(Position(line, column), Position(line, column)))


def _until(asked, seconds=60):
    """A server that just started reads the project first."""
    end = time.monotonic() + seconds
    while not (answer := asked()) and time.monotonic() < end:
        time.sleep(0.2)
    return answer


def _problems(core, path):
    return _until(lambda: [
        fact["message"] for fact in core.facts.query("select path, message from facts where kind = 'diagnostic'") if fact["path"] == path
    ])


def test_fortran(opened):
    core, use = opened("a.f90", FORTRAN), _at("a.f90", 9, 10)
    assert "INTEGER" in _until(lambda: core.code_model.hover_async(use).result(20))
    assert core.code_model.definition_async(use).result(20)[0].range.start.line == 2
    assert {"m", "add", "p"} <= {symbol.name for symbol in core.code_model.document_symbols_async("a.f90").result(20)}
    if server_choice.formatter(core.languages.get("fortran")).name == "fprettify":
        [edit] = core.code_model.formatting_async("a.f90", 4, True).result(30)
        assert "\n   use m\n" in edit.new_text


@pytest.fixture
def crate(opened, tmp_path):
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n')
    return opened("src/main.rs", RUST)


def test_rust(crate):
    use = _at("src/main.rs", 1, 32)
    assert "fn add" in _until(lambda: crate.code_model.hover_async(use).result(20))
    assert crate.code_model.definition_async(use).result(20)[0].range.start == Position(0, 3)
    changes = crate.code_model.rename_async(use, "sum").result(20)
    assert [(change.range.start.line, change.new_text) for change in changes] == [(0, "sum"), (1, "sum")]
    assert {"add", "main"} <= {symbol.name for symbol in crate.code_model.document_symbols_async("src/main.rs").result(20)}
    assert any("\n    let text" in edit.new_text or "let text" in edit.new_text or edit.new_text.startswith("\n") for edit in crate.code_model.formatting_async("src/main.rs", 4, True).result(30))


def test_rusts_errors_come_with_the_check_of_a_save(crate, tmp_path):
    assert any("mismatched types" in message or "expected" in message for message in _problems(crate, "src/main.rs"))
    source = tmp_path / "src" / "main.rs"
    unused = "fn main() { let unused = 1; }\n"
    crate.documents.change("src/main.rs", unused)
    source.write_text(unused)
    assert _until(lambda: [message for message in _problems(crate, "src/main.rs") if "unused variable" in message])


PAPER = r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
\section{Method}\label{sec:method}
\begin{equation}\label{eq:speed}
  v = d / t
\end{equation}
As \eqref{eq:speed} says, see \cite{sun
"""


def test_a_paper(opened, tmp_path):
    (tmp_path / "refs.bib").write_text("@article{sun2020, title={The Sun}, author={A. B.}, year={2020}}\n")
    core = opened("paper.tex", PAPER.replace("see", "see \\bibliography{refs}"))
    use = _at("paper.tex", 7, 12)
    assert _until(lambda: core.code_model.definition_async(use).result(20))[0].range.start.line == 4
    changes = core.code_model.rename_async(use, "eq:v").result(20)
    assert sorted((change.range.start.line, change.new_text) for change in changes) == [(4, "eq:v"), (7, "eq:v")]
    names = [symbol.name for symbol in core.code_model.document_symbols_async("paper.tex").result(20)]
    assert any("Method" in name for name in names), names
    end = len(PAPER.replace("see", "see \\bibliography{refs}").split("\n")[7])
    offered = _until(lambda: core.code_model.completions_async(_at("paper.tex", 7, end)).result(20))
    assert "sun2020" in [each.label for each in offered], offered[:5]


def test_cmakes_files(opened):
    core = opened("CMakeLists.txt", "cmake_minimum_required(VERSION 3.20)\nproject(demo)\nadd_library(waves a.cpp)\ntarget_link_libraries(waves m)\nadd_exe\n")
    offered = _until(lambda: core.code_model.completions_async(_at("CMakeLists.txt", 4, 7)).result(20))
    assert "add_executable" in [each.label for each in offered], offered[:5]
    assert "library" in (_until(lambda: core.code_model.hover_async(_at("CMakeLists.txt", 2, 5)).result(20), 10) or "")
    names = [symbol.name for symbol in core.code_model.document_symbols_async("CMakeLists.txt").result(20)]
    assert any("waves" in name for name in names), names


@pytest.mark.parametrize("path, text, said", [
    ("a.ts", "const x: string = 1\n", "not assignable"),
    ("a.yaml", "a: [1, 2\nb: 3\n", ""),
    ("a.json", '{"a": 1,, }\n', ""),
    ("a.toml", "a = [1, 2\n", ""),
])
def test_a_mistake_is_told(opened, path, text, said):
    messages = _problems(opened(path, text), path)
    assert messages and said in " ".join(messages)


@pytest.mark.parametrize("path, text, formatted", [
    ("a.ts", "const  x = {a:1}\n", "const x = { a: 1 };\n"),
    ("a.sh", "f(){ echo a; }\n", "f() { echo a; }\n"),
    ("CMakeLists.txt", "add_library(a   STATIC a.cpp)\n", "add_library(a STATIC a.cpp)\n"),
    ("meson.build", "x=files('a',\n'b')\n", "x = files('a', 'b')\n"),
])
def test_a_formatter_formats(tmp_path, path, text, formatted):
    (tmp_path / path).write_text(text)
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    try:
        chosen = server_choice.formatter(core.languages.for_path(path))
        if not chosen.command:
            pytest.skip("its formatter is not installed")
        core.documents.open(path)
        [edit] = core.code_model.formatting_async(path, 4, True).result(30)
        assert edit.new_text == formatted
    finally:
        core.close()


def test_nothing_of_a_project_runs_before_it_is_trusted(tmp_path):
    (tmp_path / "a.rs").write_text(RUST)
    core = open_workspace(tmp_path)
    told = []
    core.set_status = told.append
    try:
        _needs("rust", core)
        core.documents.open("a.rs")
        assert core.code_model.provider_of("rust")._running is None
        assert told == ["rust-analyzer runs what the project brings: it starts once you trust the folder"]
    finally:
        core.close()


def test_a_web_page_is_completed_and_the_mistakes_of_its_style_are_said(opened):
    page = "<!DOCTYPE html>\n<html>\n<head><style>body { color: ; }</style></head>\n<body>\n<script>const x = Math.max(1, 2);</script>\n<\n</body>\n</html>\n"
    core = opened("site/index.html", page)
    offered = _until(lambda: core.code_model.completions_async(_at("site/index.html", 5, 1)).result(20))
    assert "section" in [each.label for each in offered]
    assert _until(lambda: _problems(core, "site/index.html"), 20) == ["property value expected"]


def test_a_style_sheet_is_completed_and_checked(opened):
    core = opened("a.css", "body { colr: red; }\np { width 3px }\n")
    offered = _until(lambda: core.code_model.completions_async(_at("a.css", 0, 7)).result(20))
    assert "align-items" in [each.label for each in offered]
    said = _until(lambda: _problems(core, "a.css"), 20)
    assert "colon expected" in said and any("colr" in each for each in said)


@pytest.mark.parametrize("trusted", [True, False])
def test_a_json_file_chooses_an_address_to_ask_only_in_a_trusted_folder(tmp_path, trusted):
    asked = []

    class Schemas(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"type": "object", "required": ["name"]}')

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Schemas)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if trusted:
        Trust().trust(tmp_path)
    (tmp_path / "a.json").write_text(f'{{"$schema": "http://127.0.0.1:{server.server_port}/s.json", "a": 1, "a": 2}}')
    core = open_workspace(tmp_path)
    try:
        _needs("json", core)
        core.workspace.watch()
        core.documents.open("a.json")
        said = _until(lambda: [message for message in _problems(core, "a.json") if trusted == ("name" in message)], 20)
        assert said, "it still says what is wrong with the file"
        assert asked == (["/s.json"] if trusted else [])
    finally:
        core.close()
        server.shutdown()
        server.server_close()
