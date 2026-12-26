"""The real language servers say what a name taken from the completions needs, and what it is."""

import pytest

from candide.core.code_model import TextEdit
from candide.core.edits import apply_edits
from tests.plugins.test_more_languages_real import _at, _until, opened  # noqa: F401


@pytest.mark.parametrize(
    ("files", "name", "added"),
    [
        ({"a.py": '"""Doc."""\n\nx = OrderedD'}, "OrderedDict", "from collections import OrderedDict"),
        ({"a.cpp": "#include <string>\n\nstd::vecto"}, "vector", "#include <vector>"),
        ({"a.ts": "const x = myHel", "b.ts": "export function myHelper() { return 1 }\n", "tsconfig.json": "{}"},
         "myHelper", 'import { myHelper } from "./b";'),
        ({"a.go": "package main\n\nfunc main() {\n\tstrings.ToUp", "go.mod": "module x\n\ngo 1.21\n"}, "ToUpper", 'import "strings"'),
        ({"src/main.rs": "mod b;\n\nfn main() {\n    let x = my_hel", "src/b.rs": "pub fn my_helper() -> i32 { 1 }\n",
          "Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n'}, "my_helper", "use crate::b::my_helper;"),
    ],
)
def test_a_name_brings_its_import(opened, tmp_path, files, name, added):  # noqa: F811
    path, text = next(iter(files.items()))
    for file, content in files.items():
        (tmp_path / file).parent.mkdir(exist_ok=True)
        (tmp_path / file).write_text(content)
    core = opened(path, text)
    end = _at(path, text.count("\n"), len(text.rpartition("\n")[2]))

    def lines_added():
        found = [each for each in core.code_model.completions_async(end).result(30) if each.label.startswith(name)][:8]
        asked = [core.code_model.completion_edits_async(path, each) for each in found if each.asked_later]
        core.documents.change(path, text + "p")  # the name is written at once
        edits = [each.edits for each in found if each.edits] + [each.result(30) for each in asked]
        core.documents.change(path, text)
        return {line for each in edits for line in apply_edits(text, list(each)).split("\n")}

    assert _until(lambda: added in lines_added(), 40), lines_added()


@pytest.mark.parametrize(
    ("path", "text", "at", "label", "wanted"),
    [
        ("a.py", 'd = {"a-key": 1}\nd["a-k"]', (1, 6), '"a-key"', 'd["a-key"]'),
        ("a.ts", 'import { x } from "./big-f"', (0, 26), "big-file", 'import { x } from "./big-file"'),
        ("a.ts", 'const o = { "a-b": 1 };\no.a', (1, 3), "a-b", 'o["a-b"]'),
    ],
)
def test_a_name_with_a_dash_replaces_all_of_what_is_there(opened, tmp_path, path, text, at, label, wanted):  # noqa: F811
    (tmp_path / "big-file.ts").write_text("export const x = 1\n")
    (tmp_path / "tsconfig.json").write_text("{}")
    core = opened(path, text)

    def lines():
        found = [each for each in core.code_model.completions_async(_at(path, *at)).result(30) if each.label == label]
        return [apply_edits(text, [TextEdit(path, each.replaces, each.insert or each.label)]).split("\n")[at[0]] for each in found]

    assert _until(lambda: wanted in lines(), 40), lines()


@pytest.mark.parametrize(
    ("path", "text", "label", "wanted"),
    [
        ("a.py", 'def area(side: int) -> int:\n    """Of a square."""\n    return side\n\nare', "area", ("side: int", "Of a square.")),
        ("a.cpp", "/// Of a square.\nint area(int side);\nint x = are", "area", ("Of a square.",)),
        ("a.ts", "/** Of a square. */\nfunction area(side: number) { return side }\nare", "area", ("side: number", "Of a square.")),
        ("a.go", "package main\n\n// Of a square.\nfunc area(side int) int { return side }\n\nfunc main() {\n\tare", "area", ("side int", "Of a square.")),
        ("src/main.rs", "/// Of a square.\nfn area(side: i32) -> i32 { side }\n\nfn main() {\n    let x = are", "area", ("fn(i32) -> i32", "Of a square.")),
    ],
)
def test_what_a_name_is(opened, tmp_path, path, text, label, wanted):  # noqa: F811
    for file, content in {path: text, "tsconfig.json": "{}", "go.mod": "module x\n\ngo 1.21\n",
                          "Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n'}.items():
        (tmp_path / file).parent.mkdir(exist_ok=True)
        (tmp_path / file).write_text(content)
    core = opened(path, text)
    end = _at(path, text.count("\n"), len(text.rpartition("\n")[2]))

    def said():
        found = [each for each in core.code_model.completions_async(end).result(30) if each.label.startswith(label)][:3]
        return [each.about or core.code_model.completion_about_async(path, each).result(30) for each in found]

    assert _until(lambda: any(all(word in each for word in wanted) for each in said()), 40), said()
