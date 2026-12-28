import time
import tracemalloc

import pytest

from candide.core.edits import apply_edits
from candide.core.file_moves import moved, naming_edits
from candide.core.include_folders import IncludeFolders


def _after(files, old, new):
    """The texts of the files that change when `old` becomes `new`."""
    edits, _left = naming_edits(files, files.get, old, new)
    by_path = {}
    for edit in edits:
        by_path.setdefault(edit.path, []).append(edit)
    return {path: apply_edits(files[path], some) for path, some in by_path.items()}


@pytest.mark.parametrize(
    "path, expected",
    [("src/a.py", "lib/a.py"), ("src", "lib"), ("src2/a.py", None), ("a/src/b.py", None)],
)
def test_what_a_path_becomes(path, expected):
    assert moved(path, "src", "lib") == expected


def test_an_include_beside_its_header():
    files = {"src/a.hpp": "", "src/a.cpp": '#include <vector>\n#include "a.hpp"\n'}
    assert _after(files, "src/a.hpp", "src/b.hpp") == {"src/a.cpp": '#include <vector>\n#include "b.hpp"\n'}


def test_an_include_from_another_folder_and_one_by_include_folder():
    files = {
        "include/lib/a.hpp": "",
        "src/x.cpp": '#include "../include/lib/a.hpp"\n',
        "src/y.cpp": "  #  include <lib/a.hpp>  // é a.hpp\n",
    }
    assert _after(files, "include/lib/a.hpp", "include/lib/b.hpp") == {
        "src/x.cpp": '#include "../include/lib/b.hpp"\n',
        "src/y.cpp": "  #  include <lib/b.hpp>  // é a.hpp\n",
    }


def test_a_folder_of_headers():
    files = {
        "include/lib/a.hpp": '#include "c.hpp"\n#include "lib/c.hpp"\n',
        "include/lib/c.hpp": "",
        "src/y.cpp": '#include "lib/a.hpp"\n#include "../include/lib/c.hpp"\n',
    }
    assert _after(files, "include/lib", "include/core") == {
        "include/lib/a.hpp": '#include "c.hpp"\n#include "core/c.hpp"\n',
        "src/y.cpp": '#include "core/a.hpp"\n#include "../include/core/c.hpp"\n',
    }


def test_an_include_that_another_file_answers_is_left_alone():
    """Two headers end alike: which one is meant depends on the build."""
    files = {"one/a.hpp": "", "two/a.hpp": "", "two/x.cpp": '#include "a.hpp"\n', "src/y.cpp": '#include "a.hpp"\n'}
    assert _after(files, "one/a.hpp", "one/b.hpp") == {}
    assert _after(files, "two/a.hpp", "two/b.hpp") == {"two/x.cpp": '#include "b.hpp"\n'}


def test_a_comment_is_left_alone():
    files = {"a.hpp": "", "x.cpp": '// #include "a.hpp"\n/*\n#include "a.hpp"\n*/\n'}
    assert _after(files, "a.hpp", "b.hpp") == {}


def test_a_source_in_meson():
    files = {
        "src/a.cpp": "",
        "meson.build": "executable('a', 'src/a.cpp', 'src/aa.cpp')\n",
        "src/meson.build": "s = files('a.cpp', 'src/a.cpp')\n",
    }
    assert _after(files, "src/a.cpp", "src/b.cpp") == {
        "meson.build": "executable('a', 'src/b.cpp', 'src/aa.cpp')\n",
        "src/meson.build": "s = files('b.cpp', 'src/a.cpp')\n",
    }


def test_a_folder_in_meson():
    files = {"src/a.cpp": "", "meson.build": "src = 1\nsubdir('src')\nx = files('src/a.cpp')\n"}
    assert _after(files, "src", "lib") == {"meson.build": "src = 1\nsubdir('lib')\nx = files('lib/a.cpp')\n"}


def test_a_source_and_a_folder_in_cmake():
    files = {
        "src/a.cpp": "",
        "CMakeLists.txt": "set(src 1)\nadd_subdirectory(src)\nadd_library(l src/a.cpp ${CMAKE_CURRENT_SOURCE_DIR}/src/a.cpp my/src/a.cpp)\n",
    }
    assert _after(files, "src/a.cpp", "src/b.cpp") == {
        "CMakeLists.txt": "set(src 1)\nadd_subdirectory(src)\nadd_library(l src/b.cpp ${CMAKE_CURRENT_SOURCE_DIR}/src/b.cpp my/src/a.cpp)\n"
    }
    assert _after(files, "src", "lib") == {
        "CMakeLists.txt": "set(src 1)\nadd_subdirectory(lib)\nadd_library(l lib/a.cpp ${CMAKE_CURRENT_SOURCE_DIR}/lib/a.cpp my/src/a.cpp)\n"
    }


def test_a_file_that_is_not_text_is_passed_over():
    assert naming_edits(["a.hpp", "x.cpp"], lambda _path: None, "a.hpp", "b.hpp") == ([], [])


def test_a_source_moved_to_another_folder_takes_its_includes_along():
    files = {
        "src/a.cpp": '#include "a.hpp"\n#include "deep/d.hpp"\n#include <a.hpp>\n#include "../top.hpp"\n',
        "src/a.hpp": "",
        "src/deep/d.hpp": "",
        "top.hpp": "",
        "meson.build": "x = files('src/a.cpp')\n",
    }
    assert _after(files, "src/a.cpp", "lib/new/a.cpp") == {
        "src/a.cpp": '#include "../../src/a.hpp"\n#include "../../src/deep/d.hpp"\n#include <a.hpp>\n#include "../../top.hpp"\n',
        "meson.build": "x = files('lib/new/a.cpp')\n",
    }


def _left(files, old, new):
    return naming_edits(files, files.get, old, new)[1]


def test_an_include_that_two_headers_could_answer_is_said():
    files = {"one/a.hpp": "", "two/a.hpp": "", "two/x.cpp": '#include "a.hpp"\n', "src/y.cpp": '#include "a.hpp"\n'}
    assert _left(files, "one/a.hpp", "one/b.hpp") == ["src/y.cpp"]
    assert _left(files | {"src/y.cpp": '#include "one/a.hpp"\n'}, "one/a.hpp", "one/b.hpp") == []


def test_a_path_made_of_parts_in_meson():
    files = {"src/in/a.cpp": "", "meson.build": "x = files('src' / 'in' /'a.cpp', 'src/in' / 'a.cpp')\ny = ['src', 'a.cpp']\n"}
    assert _after(files, "src/in/a.cpp", "src/in/b.cpp") == {
        "meson.build": "x = files('src' / 'in' /'b.cpp', 'src/in' / 'b.cpp')\ny = ['src', 'a.cpp']\n"
    }
    assert _after(files, "src/in/a.cpp", "b.cpp")["meson.build"].startswith("x = files('b.cpp', 'b.cpp')\n")
    assert _after(files, "src/in", "src/out")["meson.build"].startswith("x = files('src' / 'out' /'a.cpp', 'src/out' / 'a.cpp')\n")


@pytest.mark.parametrize(
    "path, text, is_said",
    [
        ("meson.build", "x = files(folder / 'a.cpp')\n", True),
        ("meson.build", "foreach n : ['a', 'c']\n  executable(n, n + '.cpp')\nendforeach\n", True),
        ("meson.build", "foreach n : ['a', 'c']\n  executable(n, 'src/@0@.cpp'.format(n))\nendforeach\n", True),
        ("meson.build", "executable('a', 'c.cpp')  # not 'a.cpp'\n", False),
        ("CMakeLists.txt", "add_executable(a ${SOURCES}/a.cpp)\n", True),
        ("CMakeLists.txt", "set(D src)\nset(S ${D}/a.cpp)\nlist(TRANSFORM S REPLACE src lib)\nf(${S})\n", True),
        ("CMakeLists.txt", "foreach(n a c)\n  add_executable(${n} ${n}.cpp)\nendforeach()\n", True),
        ("CMakeLists.txt", "add_executable(a c.cpp)  # a.cpp\n", False),
    ],
)
def test_a_source_only_the_user_can_find_in_a_build_file_is_said(path, text, is_said):
    files = {"src/a.cpp": "", path: text}
    assert naming_edits(files, files.get, "src/a.cpp", "src/b.cpp") == ([], [path] if is_said else [])
    assert _left(files | {"a.cpp": ""}, "src/a.cpp", "src/b.cpp") == []  # another file it can mean


HEADERS = {"one/lib/a.hpp": "", "two/lib/a.hpp": "", "src/x.cpp": "#include <lib/a.hpp>\n", "src/y.cpp": '#include "lib/a.hpp"\n', "src/z.hpp": "#include <lib/a.hpp>\n"}


def _with_folders(old, new, by_file, every):
    edits, left = naming_edits(HEADERS, HEADERS.get, old, new, IncludeFolders(by_file, every))
    return {edit.path: apply_edits(HEADERS[edit.path], [edit]) for edit in edits}, left


def test_the_builds_include_folders_say_which_header_an_include_means():
    by_file = {"src/x.cpp": ["one", "two"], "src/y.cpp": ["two", "one"]}
    assert _with_folders("one/lib/a.hpp", "one/lib/b.hpp", by_file, ["one", "two"]) == (
        {"src/x.cpp": "#include <lib/b.hpp>\n"}, ["src/z.hpp"],
    )
    assert _with_folders("one/lib/a.hpp", "one/lib/b.hpp", by_file, ["one"])[0]["src/z.hpp"] == "#include <lib/b.hpp>\n"
    assert _with_folders("one", "three", by_file, ["one"]) == ({}, [])  # the folder goes with it
    assert _with_folders("one/lib", "one/bil", by_file, ["one"])[0]["src/x.cpp"] == "#include <bil/a.hpp>\n"


def test_a_header_moved_where_the_build_does_not_look_is_said():
    by_file = {"src/x.cpp": ["one"], "src/y.cpp": ["two"]}
    assert _with_folders("one/lib/a.hpp", "other/a.hpp", by_file, ["two"]) == ({}, ["src/x.cpp"])
    assert _with_folders("one/lib/a.hpp", "two/deep/a.hpp", {"src/x.cpp": ["one", "two", "two/deep"], "src/y.cpp": ["two"]}, ["two"]) == (
        {"src/x.cpp": "#include <a.hpp>\n"}, [],
    )


@pytest.mark.parametrize(
    "before, after",
    [
        ("d = 'src'\nx = files(d / 'a.cpp', d / 'c.cpp')\n", "d = 'src'\nx = files(d / 'b.cpp', d / 'c.cpp')\n"),
        ("d = 'src'\nx = join_paths(d, 'a.cpp')  # d / 'a.cpp'\n", "d = 'src'\nx = join_paths(d, 'b.cpp')  # d / 'a.cpp'\n"),
        ("n = ['c.cpp', 'a.cpp']\nforeach s : n\n  x += files('src' / s)\nendforeach\n", "n = ['c.cpp', 'b.cpp']\nforeach s : n\n  x += files('src' / s)\nendforeach\n"),
        ("foreach s : [\n  'a.cpp',\n]\n  x += files('src' / s)\nendforeach\n", "foreach s : [\n  'b.cpp',\n]\n  x += files('src' / s)\nendforeach\n"),
        ("m = 'src/a.cpp'\nx = files(m)\n", "m = 'src/b.cpp'\nx = files(m)\n"),
    ],
)
def test_a_path_a_meson_variable_starts(before, after):
    assert _after({"src/a.cpp": "", "meson.build": before}, "src/a.cpp", "src/b.cpp") == {"meson.build": after}
    assert _left({"src/a.cpp": "", "meson.build": before}, "src/a.cpp", "src/b.cpp") == []


@pytest.mark.parametrize(
    "before, after",
    [
        ("set(D src)\nadd_library(l ${D}/a.cpp ${D}/c.cpp)\n", "set(D src)\nadd_library(l ${D}/b.cpp ${D}/c.cpp)\n"),
        ("set(D ${CMAKE_CURRENT_SOURCE_DIR}/src)\nadd_library(l \"${D}/a.cpp\") # ${D}/a.cpp\n", "set(D ${CMAKE_CURRENT_SOURCE_DIR}/src)\nadd_library(l \"${D}/b.cpp\") # ${D}/a.cpp\n"),
        ("set(S c.cpp\n  a.cpp)\nforeach(s ${S})\n  target_sources(l src/${s})\nendforeach()\n", "set(S c.cpp\n  b.cpp)\nforeach(s ${S})\n  target_sources(l src/${s})\nendforeach()\n"),
        ("set(S c.cpp a.cpp)\nforeach(s IN LISTS S)\n  f(${PROJECT_SOURCE_DIR}/src/${s})\nendforeach()\n", "set(S c.cpp b.cpp)\nforeach(s IN LISTS S)\n  f(${PROJECT_SOURCE_DIR}/src/${s})\nendforeach()\n"),
        ("set(S c.cpp a.cpp)\nlist(TRANSFORM S PREPEND src/)\n", "set(S c.cpp b.cpp)\nlist(TRANSFORM S PREPEND src/)\n"),
    ],
)
def test_a_path_a_cmake_variable_starts(before, after):
    assert _after({"src/a.cpp": "", "CMakeLists.txt": before}, "src/a.cpp", "src/b.cpp") == {"CMakeLists.txt": after}
    assert _left({"src/a.cpp": "", "CMakeLists.txt": before}, "src/a.cpp", "src/b.cpp") == []


def test_a_cmake_command_that_names_no_variable_is_no_variable():
    files = {"src/a.cpp": "", "CMakeLists.txt": "option()\nunset()\nf(src/a.cpp)\n"}
    assert _after(files, "src/a.cpp", "src/b.cpp") == {"CMakeLists.txt": "option()\nunset()\nf(src/b.cpp)\n"}


def test_a_source_that_goes_to_another_folder_no_longer_takes_the_variable_of_the_first():
    cmake, meson = "set(D src)\nf(${D}/a.cpp ${D}/c.cpp)\n", "d = 'src'\nx = files(d / 'a.cpp', d / 'c.cpp')\n"
    assert _after({"src/a.cpp": "", "CMakeLists.txt": cmake, "meson.build": meson}, "src/a.cpp", "src2/a.cpp") == {
        "CMakeLists.txt": "set(D src)\nf(src2/a.cpp ${D}/c.cpp)\n", "meson.build": "d = 'src'\nx = files('src2/a.cpp', d / 'c.cpp')\n",
    }


def test_a_folder_a_variable_holds():
    cmake = "set(D src)\nset(E ${CMAKE_CURRENT_SOURCE_DIR}/src/in)\nf(${D}/a.cpp ${E}/c.cpp)\nset(src 1)\n"
    meson = "d = 'src'\nx = files(d / 'a.cpp')\n"
    assert _after({"src/a.cpp": "", "src/in/c.cpp": "", "CMakeLists.txt": cmake, "meson.build": meson}, "src", "lib") == {
        "CMakeLists.txt": "set(D lib)\nset(E ${CMAKE_CURRENT_SOURCE_DIR}/lib/in)\nf(${D}/a.cpp ${E}/c.cpp)\nset(src 1)\n",
        "meson.build": "d = 'lib'\nx = files(d / 'a.cpp')\n",
    }


@pytest.mark.parametrize(
    "path, text",
    [
        ("meson.build", "d = 'src'\nif x\n  d = 'other'\nendif\ny = files(d / 'a.cpp')\n"),
        ("meson.build", "foreach d : ['src', 'lib']\n  y += files(d / 'a.cpp')\nendforeach\n"),
        ("CMakeLists.txt", "set(D src)\nset(D lib)\nf(${D}/a.cpp)\n"),
        ("CMakeLists.txt", "foreach(d src lib)\n  f(${d}/a.cpp)\nendforeach()\n"),
        ("CMakeLists.txt", "set(D src CACHE PATH \"\")\nf(${D}/a.cpp)\n"),
    ],
)
def test_a_variable_with_two_values_is_not_followed_but_said(path, text):
    files = {"src/a.cpp": "", path: text}
    assert naming_edits(files, files.get, "src/a.cpp", "src/b.cpp") == ([], [path])


@pytest.mark.parametrize("path", ["meson.build", "CMakeLists.txt"])
@pytest.mark.parametrize("text", ["a(" * 50_000, "a / " * 50_000, "'" * 50_001, "${" * 50_000, 'x("' * 50_000, "d = [" * 30_000, "set(a ${a}${a})\n" * 5000, "a" * 200_000,
                                  "".join(f"set(a{at + 1} ${{a{at}}}${{a{at}}})\n" for at in range(60)).replace("${a0}", "x"),
                                  "set(a x y)\n" + "set(a${a} ${a} ${a})\n" * 50, "a = 'x'\n" + "".join(f"{'b' * at}a = {'b' * (at - 1)}a / {'b' * (at - 1)}a\n" for at in range(1, 60))])
def test_a_build_file_made_to_be_slow_is_not(path, text):
    started = time.process_time()
    naming_edits(files := {"src/a.cpp": "", path: text}, files.get, "src/a.cpp", "src/b.cpp")
    assert time.process_time() - started < 3


@pytest.mark.parametrize(
    "before, after",
    [
        ("import { f } from './lib/a';\n", "import { f } from './lib/b';\n"),
        ("import {\n  f,\n} from \"./lib/a.js\"\n", "import {\n  f,\n} from \"./lib/b.js\"\n"),
        ("import './lib/a.ts'; export * from './lib/a'\n", "import './lib/b.ts'; export * from './lib/b'\n"),
        ("const a = require('./lib/a'), x = await import('./lib/a')\n", "const a = require('./lib/b'), x = await import('./lib/b')\n"),
        ("import a from 'a'; import c from './lib/ab'; import d from './a'\n", None),
    ],
)
def test_the_imports_of_javascript_and_typescript(before, after):
    files = {"lib/a.ts": "", "lib/ab.ts": "", "main.ts": before}
    assert _after(files, "lib/a.ts", "lib/b.ts") == ({"main.ts": after} if after else {})


def test_a_javascript_file_that_goes_to_another_folder():
    files = {
        "lib/index.js": "import x from './deep/x.js'\nimport y from '../y'\n", "lib/deep/x.js": "import lib from '..'\n", "y.jsx": "",
        "main.js": "import lib from './lib'\nimport l from './lib/'\nimport m from './lib/index'\n",
    }
    assert _after(files, "lib/index.js", "src/index.js") == {
        "lib/index.js": "import x from '../lib/deep/x.js'\n" + "import y from '../y'\n", "lib/deep/x.js": "import lib from '../../src'\n",
        "main.js": "import lib from './src'\nimport l from './src'\nimport m from './src/index'\n",
    }
    assert _after(files, "lib", "src")["main.js"].startswith("import lib from './src'\n")
    assert _after(files, "lib/index.js", "lib/all.js")["main.js"] == "import lib from './lib/all'\nimport l from './lib/all'\nimport m from './lib/all'\n"


def test_an_import_by_an_alias_is_said():
    files = {"src/lib/a.ts": "", "src/App.vue": "<script>\nimport a from '@/lib/a'\n</script>\n", "src/z.ts": "import a from '@/lib/z'\nimport b from '@org/lib/a'\n"}
    assert _left(files, "src/lib/a.ts", "src/lib/b.ts") == ["src/App.vue"]


_TSCONFIG = """{
  // "paths": {"no": ["src/no"]},
  "extends": "./tsconfig.base",
  "compilerOptions": {
    "paths": {"@/*": ["./src/*"], "@lib/*": ["./src/lib/*", "./made/*"], "conf": ["./src/conf.ts"]}, /* "a" */
  },
  "include": ["src/**/*.ts", "./src/lib"],
}
"""


def _project(**files):
    return {"tsconfig.json": _TSCONFIG, "tsconfig.base.json": '{"compilerOptions": {"strict": true}}', "src/lib/a.ts": "", "src/lib/index.ts": "", "src/conf.ts": "", **files}


@pytest.mark.parametrize(
    ("old", "new", "before", "after"),
    [
        ("src/lib/a.ts", "src/lib/b.ts", "import a from '@/lib/a'", "import a from '@/lib/b'"),
        ("src/lib/a.ts", "src/lib/b.ts", "import a from '@lib/a.js'", "import a from '@lib/b.js'"),
        ("src/lib/a.ts", "src/deep/a.ts", "import a from '@lib/a'", "import a from '@/deep/a'"),
        ("src/lib/a.ts", "other/a.ts", "import a from '@lib/a'", "import a from '../other/a'"),  # no alias goes there
        ("src/lib/index.ts", "src/lib/all.ts", "import a from '@/lib'", "import a from '@/lib/all'"),
        ("src/lib/a.ts", "src/lib/a.tsx", "import a from '@/lib/a'", None),
        ("src/lib/a.ts", "src/lib/b.ts", "import a from '@lib/z'; import b from 'a'; import c from '@org/lib/a'", None),
    ],
)
def test_an_alias_of_the_configuration_follows(old, new, before, after):
    files = _project(**{"src/main.ts": before})
    assert _after(files, old, new) == ({"src/main.ts": after} if after else {})
    assert _left(files, old, new) == []


def test_a_folder_an_alias_names_changes_in_the_configuration_only():
    files = _project(**{"src/main.ts": "import a from '@/lib/a'\nimport b from '@lib/a'\nimport c from './lib/a'\n"})
    assert _after(files, "src", "code") == {
        "tsconfig.json": _TSCONFIG.replace("./src/", "./code/").replace('"src/**', '"code/**'),
    }
    moved_lib = _after(files, "src/lib", "src/core")
    assert moved_lib["src/main.ts"] == "import a from '@/core/a'\nimport b from '@lib/a'\nimport c from './core/a'\n"
    assert moved_lib["tsconfig.json"] == _TSCONFIG.replace("src/lib", "src/core")
    assert _after(files, "src/conf.ts", "src/settings.ts") == {"tsconfig.json": _TSCONFIG.replace("src/conf.ts", "src/settings.ts")}


def test_a_configuration_goes_with_its_folder_and_another_extends_it():
    files = {
        "web/tsconfig.json": '{"extends": ["../base.json", "@org/none"], "compilerOptions": {"baseUrl": "./src"}}', "base.json": '{"compilerOptions": {"paths": {"~/*": ["*"]}}}',
        "web/src/a.ts": "", "web/src/main.ts": "import a from '~/a'\nimport b from 'a'\n", "main.ts": "import a from './web/src/a'\n",
    }
    assert _after(files, "web", "site") == {"main.ts": "import a from './site/src/a'\n"}
    assert _after(files, "web/src/a.ts", "web/src/b.ts")["web/src/main.ts"] == "import a from '~/b'\nimport b from 'b'\n"
    assert _after(files, "web", "in/site")["web/tsconfig.json"].startswith('{"extends": ["../../base.json", "@org/none"]')
    assert _after(files, "base.json", "shared.json") == {"web/tsconfig.json": files["web/tsconfig.json"].replace("base.json", "shared.json")}


def test_a_file_that_leaves_its_configuration():
    files = _project(**{"src/main.ts": "import a from '@/lib/a'\n", "tools/tsconfig.json": "{}"})
    assert _after(files, "src/main.ts", "tools/main.ts") == {"src/main.ts": "import a from '../src/lib/a'\n"}


def test_the_parts_a_configuration_refers_to():
    files = {
        "tsconfig.json": '{"files": [], "references": [{"path": "./tsconfig.node.json"}, {"path": "./tsconfig.app.json"}]}',
        "tsconfig.node.json": "{}", "tsconfig.app.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}}',
        "src/a.ts": "", "src/App.vue": "import a from '@/a'",
    }
    assert _after(files, "src/a.ts", "src/b.ts") == {"src/App.vue": "import a from '@/b'"}


@pytest.mark.parametrize("config", [
    "", "[]", '{"compilerOptions": 3}', '{"extends": "./tsconfig.json"}', '{"compilerOptions": {"paths": {"@/*": "x", "*": [3], "@/lib/*": ["../../*"]}}}', "[" * 100_000,
    "/*" * 200_000, '"' * 200_000, ", " * 200_000, '{"references": [{"path": "."}, 3]}',
])  # fmt: skip
def test_a_configuration_that_says_nothing_or_is_made_to_be_slow(config):
    files = {"src/lib/a.ts": "", "src/App.vue": "import a from '@/lib/a'\n", "tsconfig.json": config}
    started = time.process_time()
    assert naming_edits(files, files.get, "src/lib/a.ts", "src/lib/b.ts") == ([], ["src/App.vue"])
    assert time.process_time() - started < 3


_LONG = "a" * 100_000


@pytest.mark.parametrize(
    "path, text",
    [
        ("CMakeLists.txt", f"set(D {_LONG})\nf(" + "${D}" * 1500 + ")\n"),
        ("CMakeLists.txt", f"set(D {_LONG})\n" + "f(${D}/a.cpp)\n" * 1500 + "set(E " + "${D}" * 1500 + ")\n"),
        ("CMakeLists.txt", "f(" + _LONG + "${CMAKE_CURRENT_SOURCE_DIR}" * 1500 + ")\n"),
        ("CMakeLists.txt", f"set(S x y)\nset(D {'a' * 900})\nf(" + "${D}" * 1500 + "${S}" * 1500 + ")\n"),
        ("meson.build", f"d = '{_LONG}'\nx = files({' / '.join(['d'] * 1500)})\n"),
        ("meson.build", f"d = ['{_LONG}', 'b']\nx = join_paths({', '.join(['d'] * 1500)})\n"),
    ],
)
def test_a_long_text_named_many_times_is_not_put_together(path, text):
    files = {"src/a.cpp": "", path: text}
    tracemalloc.start()
    started = time.process_time()
    try:
        assert naming_edits(files, files.get, "src/a.cpp", "src/b.cpp")[0] == []
        assert tracemalloc.get_traced_memory()[1] < 20_000_000
    finally:
        tracemalloc.stop()
    assert time.process_time() - started < 3


_PACKAGE = """{
  "main": "src/start.js", "files": ["src", "dist"],
  "imports": {"#lib/*": "./src/lib/*.js", "#db": {"node": ["./src/db.js"], "default": "./src/web.js"}, "#made/*": "./dist/*.js", "#dep": "dep"},
  "exports": {".": "./src/start.js", "./db.js": "./src/db.js", "./no": null}
}
"""


@pytest.mark.parametrize(
    ("old", "new", "before", "after", "package"),
    [
        ("src/lib/a.js", "src/lib/b.js", "import a from '#lib/a'", "import a from '#lib/b'", None),
        ("src/lib/a.js", "src/a.js", "import a from '#lib/a'", "import a from './a.js'", None),
        ("src/lib", "src/core", "import a from '#lib/a'", None, ("src/lib/", "src/core/")),
        ("src/db.js", "src/data.js", "import a from '#db'", None, ("src/db.js", "src/data.js")),
        ("src/web.js", "src/net.js", "import a from '#db'", None, ("src/web.js", "src/net.js")),
        ("src/start.js", "src/main.js", "import a from '#dep'", None, ("src/start.js", "src/main.js")),
        ("src", "code", "import a from '#lib/a'", None, ("src", "code")),
    ],
)
def test_the_names_of_a_package_follow(old, new, before, after, package):
    files = {"package.json": _PACKAGE, "src/lib/a.js": "", "src/db.js": "", "src/web.js": "", "src/start.js": "", "src/user.js": before}
    changed = ({"src/user.js": after} if after else {}) | ({"package.json": _PACKAGE.replace(*package)} if package else {})
    assert _after(files, old, new) == changed
    assert _left(files, old, new) == []


def test_a_name_of_a_package_that_goes_to_what_is_built_is_said():
    files = {"package.json": _PACKAGE, "src/made/a.ts": "", "src/user.ts": "import a from '#made/a'\n"}
    assert _left(files, "src/made/a.ts", "src/made/b.ts") == ["src/user.ts"]


def test_the_nearest_package_says_its_names():
    files = {"package.json": _PACKAGE, "web/package.json": '{"imports": {"#*": "./*.ts"}}', "web/a.ts": "", "web/user.ts": "import a from '#a'\n", "web/tsconfig.json": "{}"}
    assert _after(files, "web/a.ts", "web/b.ts") == {"web/user.ts": "import a from '#b'\n"}


def test_many_imports_by_an_alias_and_many_files_that_move():
    files = {f"src/d{at}/index.ts": "" for at in range(5000)} | {"main.ts": "import a from '@/none/index'\n" * 20_000}
    started = time.process_time()
    naming_edits(files, files.get, "src", "lib")
    assert time.process_time() - started < 3
