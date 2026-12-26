"""What the real language servers answer for Go to Implementation and Go to Type Definition."""

import pathlib
import shutil
import sys
import time

import pytest

from candide.core.location import Location, Position, Range
from tests.plugins.test_symbol_graph_real import project  # noqa: F401

_CPP = {
    "a.cpp": """struct Shape { virtual int area() const = 0; };
struct Square : Shape { int area() const override { return 1; } };
struct Disc : Shape { int area() const override { return 3; } };
int twice(const Shape& shape) { return 2 * shape.area(); }
"""
}
_PYTHON = {
    "a.py": """from shapes import Shape


def twice(shape: Shape):
    return 2 * shape.area()
""",
    "shapes.py": "class Shape:\n    def area(self) -> int: ...\n",
    "square.py": "from shapes import Shape\n\n\nclass Square(Shape):\n    def area(self) -> int:\n        return 1\n",
}


@pytest.mark.parametrize(
    ("server", "files", "kin", "at", "wanted"),
    [
        ("clangd", _CPP, "implementation", (3, 50), {("a.cpp", 1), ("a.cpp", 2)}),
        ("clangd", _CPP, "type_definition", (3, 44), {("a.cpp", 0)}),
        ("basedpyright-langserver", _PYTHON, "implementation", (4, 22), {("shapes.py", 1), ("square.py", 4)}),
        ("basedpyright-langserver", _PYTHON, "type_definition", (4, 17), {("shapes.py", 0)}),
    ],
)
def test_a_server_finds_them(project, server, files, kin, at, wanted):  # noqa: F811
    if shutil.which(server) is None and not pathlib.Path(sys.executable).with_name(server).exists():
        pytest.skip(f"{server} is not installed")
    core, root = project
    for name, text in files.items():
        (root / name).write_text(text)
    path = next(iter(files))
    core.documents.open(path)
    here = Location(path, Range(Position(*at), Position(*at)))
    until, places = time.monotonic() + 30, set()
    while places != wanted and time.monotonic() < until:
        places = {(place.path, place.range.start.line) for place in core.code_model.kin_async(here, kin).result(30) or ()}
        time.sleep(0.3)
    assert places == wanted
