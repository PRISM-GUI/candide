import pytest

from candide.core.test_partners import importers, partners

PYTHON = ["src/app/core/names.py", "src/app/ui/names.py", "src/app/ui/tabs.py", "src/app/app.py", "tests/core/test_names.py", "tests/ui/test_names.py", "tests/test_app.py", "tests/test_app_drop.py", "tests/ui/test_tabs_order.py", "tests/conftest.py", "README.md"]


@pytest.mark.parametrize(
    ("path", "found"),
    [
        ("src/app/core/names.py", ["tests/core/test_names.py", "tests/ui/test_names.py"]),
        ("tests/ui/test_names.py", ["src/app/ui/names.py", "src/app/core/names.py"]),
        ("src/app/app.py", ["tests/test_app.py"]),
        ("tests/test_app_drop.py", ["src/app/app.py"]),
        ("src/app/ui/tabs.py", ["tests/ui/test_tabs_order.py"]),
        ("README.md", []),
        ("tests/conftest.py", []),
    ],
)
def test_the_closest_folder_comes_first(path, found):
    assert partners(path, PYTHON) == found


@pytest.mark.parametrize(
    ("code", "test"),
    [("pkg/http.go", "pkg/http_test.go"), ("src/Client.java", "test/ClientTest.java"), ("src/a-b.ts", "src/a-b.spec.ts"), ("src/list.cpp", "tests/test_list.cpp"),
     ("include/list.hpp", "tests/tst_list.cpp"), ("src/Button.tsx", "src/__tests__/Button.tsx"), ("src/lib.rs", "tests/lib.rs"), ("rtl/uart.v", "sim/uart_test.sv")],
)
def test_each_language_has_its_way_to_name_a_test(code, test):
    files = [code, test, "src/other.cpp", "src/other.ts"]
    assert partners(code, files) == [test] and partners(test, files) == [code]


def test_the_source_is_opened_rather_than_its_header():
    assert partners("tests/test_list.cpp", ["src/list.cpp", "include/list.hpp", "tests/test_list.cpp"]) == ["src/list.cpp"]


def test_without_a_name_the_tests_that_import_it(tmp_path):
    (tmp_path / "tests").mkdir()
    texts = {"tests/test_a.py": "from app.ui import gantt_svg\n", "tests/test_b.py": "x = 'gantt_svg'\n", "tests/test_c.py": "import app.ui.gantt_svg_more\n", "tests/util.txt": "import gantt_svg"}
    for name, text in texts.items():
        (tmp_path / name).write_text(text)
    assert importers(tmp_path, "app/ui/gantt_svg.py", ["app/ui/gantt_svg.py", *texts]) == ["tests/test_a.py"]
