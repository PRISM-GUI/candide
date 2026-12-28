"""What the tools of JavaScript projects print, as they printed it (webpack 5, esbuild 0.2x, Vite 8, Rollup 4, ESLint 9)."""

import pathlib

import pytest

from candide.plugins.node_messages import facts

TS_LOADER = '''\
WARNING[WARN_WEBPACK_MODULE_DEPENDENCY] in ./src/a.ts 4:12-13
export 'b' (imported as 'b') was not found in './b' (possible exports: c)

ERROR[ERR_WEBPACK_MODULE_NOT_FOUND] in ./src/a.ts 2:0-29
Module not found: Error: Can't resolve 'nothing-here' in '{root}/src'

ERROR in {root}/src/a.ts
1:8-9
[tsl] ERROR in {root}/src/a.ts(1,9)
      TS2305: Module '"./b"' has no exported member 'b'.

ERROR in {root}/src/a.ts
2:14-28
[tsl] ERROR in {root}/src/a.ts(2,15)
      TS2307: Cannot find module 'nothing-here' or its corresponding type declarations.

ERROR in {root}/src/a.ts
3:6-7
[tsl] ERROR in {root}/src/a.ts(3,7)
      TS2322: Type 'string' is not assignable to type 'number'.

4 errors have detailed information that is not shown.
Use 'stats.errorDetails: true' resp. '--stats-error-details' to show it.

webpack 5.114.4 compiled with 4 errors and 1 warning in 1444 ms
'''
FORK_TS_CHECKER = '''\
WARNING[WARN_WEBPACK_MODULE_DEPENDENCY] in ./src/a.ts 4:12-13
export 'b' (imported as 'b') was not found in './b' (possible exports: c)

ERROR[ERR_WEBPACK_MODULE_NOT_FOUND] in ./src/a.ts 2:0-29
Module not found: Error: Can't resolve 'nothing-here' in '{root}/src'

ERROR in ./src/a.ts:1:9
TS2305: Module '"./b"' has no exported member 'b'.
  > 1 | import {b} from "./b";
      |         ^
    2 | import x from "nothing-here";
    3 | const n: number = "a";
    4 | console.log(b, n, x);

ERROR in ./src/a.ts:2:15
TS2307: Cannot find module 'nothing-here' or its corresponding type declarations.
    1 | import {b} from "./b";
  > 2 | import x from "nothing-here";
      |               ^^^^^^^^^^^^^^
    3 | const n: number = "a";
    4 | console.log(b, n, x);
    5 |

ERROR in ./src/a.ts:3:7
TS2322: Type 'string' is not assignable to type 'number'.
    1 | import {b} from "./b";
    2 | import x from "nothing-here";
  > 3 | const n: number = "a";
      |       ^
    4 | console.log(b, n, x);
    5 |

1 error has detailed information that is not shown.
Use 'stats.errorDetails: true' resp. '--stats-error-details' to show it.

webpack 5.114.4 compiled with 4 errors and 1 warning in 1095 ms
'''
BABEL = '''\
assets by status 3.19 KiB [cached] 1 asset
./src/c.js 39 bytes [built] [code generated] [1 error]

ERROR[ERR_WEBPACK_MODULE_BUILD] in ./src/c.js
Module build failed (from ./node_modules/babel-loader/lib/index.js):
SyntaxError: {root}/src/c.js: Unexpected token (3:10)

  1 | import {q} from "./d";
  2 | import "./s.css";
> 3 | const a = ;
    |           ^
  4 |

webpack 5.114.4 compiled with 1 error in 682 ms
'''
CSS = '''\
WARNING[WARN_WEBPACK_MODULE_DEPENDENCY] in ./src/e.js 3:12-13
export 'q' (imported as 'q') was not found in './d' (possible exports: z)

ERROR[ERR_WEBPACK_MODULE_NOT_FOUND] in ./src/s.css (./node_modules/css-loader/dist/cjs.js!./src/s.css) 5:36-74
Module not found: Error: Can't resolve './nope.png' in '{root}/src'
resolve './nope.png' in '{root}/src'
  using description file: {root}/package.json (relative path: ./src)
    using description file: {root}/package.json (relative path: ./src/nope.png)
      no extension
      .ts
      .js
      as directory
 @ ./src/s.css 8:6-95 22:17-24 27:22-29 27:33-47 27:50-64 26:0-65 26:0-65
 @ ./src/e.js 2:0-17

webpack 5.114.4 compiled with 1 error and 1 warning in 934 ms
'''
ESBUILD = '''\
✘ [ERROR] Could not resolve "./nope.png"

    src/s.css:2:14:
      2 │   background: url(./nope.png) }
        ╵               ~~~~~~~~~~~~~~~

✘ [ERROR] Unexpected ";"

    src/c.js:3:10:
      3 │ const a = ;
        ╵           ^

✘ [ERROR] Could not resolve "nothing-here"

    src/a.ts:2:14:
      2 │ import x from "nothing-here";
        ╵               ~~~~~~~~~~~~~~

  You can mark the path "nothing-here" as external to exclude it from the bundle, which will remove this error and leave the unresolved path in the bundle.

3 errors
'''
VITE = '''\
vite v8.4.6 building client environment for production...
transforming...
✓ 5 modules transformed.
rendering chunks...
✗ Build failed in 53ms
error during build:
  Build failed with 1 error:
  
  [MISSING_EXPORT] "b" is not exported by "src/b.ts".
     ╭─[ src/a.ts:1:10 ]
     │
   1 │ import { b } from "./b";
     │          ┬  
     │          ╰── Missing export
  ───╯
  
    errors: [Getter/Setter]
  }
'''
ROLLUP = '''\

src/c.js → out...
[!] RollupError: src/c.js (3:10): Expression expected
src/c.js (3:10)
1: import {q} from "./d";
2: import "./s.css";
3: const a = ;
             ^
  [cause] RollupError: Expression expected
'''
ESLINT = '''\

{root}/src/c.js
  3:11  error  Parsing error: Unexpected token ;

{root}/src/l.js
  1:7  warning  'a' is assigned a value but never used  no-unused-vars
  2:1  error    'foo' is not defined                    no-undef
  3:1  error    Unexpected 'debugger' statement         no-debugger

✖ 4 problems (3 errors, 1 warning)
'''
NEXT = """\
Failed to compile.

./app/page.tsx:3:7
Type error: Type 'string' is not assignable to type 'number'.

  1 | export default function Page() {
"""
TSC = "src/a.ts:3:7 - error TS2322: Type 'string' is not assignable to type 'number'.\n"


def _read(text: str, root: pathlib.Path, folder: str = "") -> list[tuple]:
    found = facts(text.replace("{root}", str(root)).splitlines(), root / folder, root)
    return [(fact.location.path, fact.location.range.start.line + 1, fact.location.range.start.character, fact.data["severity"], fact.message) for fact in found]


@pytest.mark.parametrize(("text", "expected"), [
    (TS_LOADER, [
        ("src/a.ts", 4, 12, "warning", "export 'b' (imported as 'b') was not found in './b' (possible exports: c)"),
        ("src/a.ts", 2, 0, "error", "Can't resolve 'nothing-here'"),
        ("src/a.ts", 1, 8, "error", "TS2305: Module '\"./b\"' has no exported member 'b'."),
        ("src/a.ts", 2, 14, "error", "TS2307: Cannot find module 'nothing-here' or its corresponding type declarations."),
        ("src/a.ts", 3, 6, "error", "TS2322: Type 'string' is not assignable to type 'number'."),
    ]),
    (BABEL, [("src/c.js", 3, 10, "error", "Unexpected token")]),
    (CSS, [
        ("src/e.js", 3, 12, "warning", "export 'q' (imported as 'q') was not found in './d' (possible exports: z)"),
        ("src/s.css", 1, 0, "error", "Can't resolve './nope.png'"),
    ]),
    (ESBUILD, [
        ("src/s.css", 2, 14, "error", 'Could not resolve "./nope.png"'),
        ("src/c.js", 3, 10, "error", 'Unexpected ";"'),
        ("src/a.ts", 2, 14, "error", 'Could not resolve "nothing-here"'),
    ]),
    (VITE, [("src/a.ts", 1, 9, "error", '"b" is not exported by "src/b.ts".')]),
    (ROLLUP, [("src/c.js", 3, 10, "error", "Expression expected")]),
    (ESLINT, [
        ("src/c.js", 3, 10, "error", "Parsing error: Unexpected token ;"),
        ("src/l.js", 1, 6, "warning", "'a' is assigned a value but never used [no-unused-vars]"),
        ("src/l.js", 2, 0, "error", "'foo' is not defined [no-undef]"),
        ("src/l.js", 3, 0, "error", "Unexpected 'debugger' statement [no-debugger]"),
    ]),
    (NEXT, [("app/page.tsx", 3, 6, "error", "Type error: Type 'string' is not assignable to type 'number'.")]),
    (TSC, [("src/a.ts", 3, 6, "error", "TS2322: Type 'string' is not assignable to type 'number'.")]),
], ids=["ts-loader", "babel", "css", "esbuild", "vite", "rollup", "eslint", "next", "tsc"])
def test_what_they_say_is_placed_in_the_files(tmp_path, text, expected):
    assert _read(text, tmp_path) == expected


def test_the_checker_beside_webpack_counts_from_one(tmp_path):
    assert _read(FORK_TS_CHECKER, tmp_path)[2] == ("src/a.ts", 1, 8, "error", "TS2305: Module '\"./b\"' has no exported member 'b'.")


def test_a_package_below_and_colours(tmp_path):
    said = "\x1b[31m\x1b[1mERROR\x1b[22m in \x1b[1m./src/a.ts\x1b[22m \x1b[32m2:0-29\x1b[39m\nModule not found: Error: Can't resolve 'x' in '{root}/web/src'\n"
    assert _read(said, tmp_path, "web") == [("web/src/a.ts", 2, 0, "error", "Can't resolve 'x'")]


@pytest.mark.parametrize("text", [
    "ERROR in main\nModule not found: Error: Can't resolve './src' in '/a'\n", "/usr/lib/a.js\nis there\n", "ERROR in ./src/a.ts\n", "x" * 200_000,
    "a.b (" * 20_000, "./src/a.js:1:2\n",
])
def test_what_names_no_place_or_says_nothing_is_none(tmp_path, text):
    assert _read(text, tmp_path) == []
