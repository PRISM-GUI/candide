"""Why the packages are not installed, from what npm 11, yarn 1.22 and pnpm 12 printed."""

import pytest

from candide.plugins.node_install import reason, script_failed

NPM_PEER = """npm error code ERESOLVE
npm error ERESOLVE unable to resolve dependency tree
npm error
npm error Found: react@17.0.2
npm error
npm error Could not resolve dependency:
npm error peer react@"^18.3.1" from react-dom@18.3.1
npm error node_modules/react-dom"""
PNPM = """[WARN] The store at /a is not used
Error: ERR_PNPM_NO_MATCHING_VERSION

  \u00d7 installing dependencies
  \u2570\u2500\u25b6 Failed to resolve dependency tree: No matching version found for lodash@^99 while fetching it from https://registry.npmjs.org/

      Failed to resolve lodash@^99"""


@pytest.mark.parametrize(("said", "expected"), [
    ("npm error code ETARGET\nnpm error notarget No matching version found for lodash@^99.\nnpm error notarget In most cases", "npm says: No matching version found for lodash@^99."),
    ("npm ERR! code E404\nnpm ERR! 404 Not Found - GET https://registry.npmjs.org/no-such - Not found", "npm says: 404 Not Found - GET https://registry.npmjs.org/no-such - Not found"),
    (NPM_PEER, 'npm says: Could not resolve dependency: peer react@"^18.3.1" from react-dom@18.3.1'),
    ("npm error code ENOENT\nnpm error syscall open\nnpm error path /p/package.json\nnpm error errno -2\nnpm error enoent Could not read package.json", "npm says: Could not read package.json"),
    ("warning a\n\x1b[31merror\x1b[39m Couldn't find any versions for \"lodash\" that matches \"^99\"\ninfo Visit", "yarn says: Couldn't find any versions for \"lodash\" that matches \"^99\""),
    ("error Invariant Violation: could not find a copy of vite to link in /p\n    at invariant (/y/cli.js:2318:15)", "yarn says: Invariant Violation: could not find a copy of vite to link in /p"),
    (PNPM, "pnpm says: No matching version found for lodash@^99 while fetching it from https://registry.npmjs.org/"),
    ("\u2009ERR_PNPM_FETCH_404\u2009 GET https://registry.npmjs.org/no-such: Not Found - 404", "pnpm says: GET https://registry.npmjs.org/no-such: Not Found - 404"),
    ("npm error code 1\nnpm error path /p\nnpm error command failed\nnpm error command sh -c x", ""),
    ("error Command failed with exit code 1.", ""),
    ("added 3 packages", ""),
    ("npm error", ""),
])
def test_the_reason(said, expected):
    assert reason(said.split("\n")) == expected


@pytest.mark.parametrize(("said", "package"), [
    ("npm error code 1\nnpm error path /p/node_modules/@img/sharp\nnpm error command failed\nnpm error command sh -c node-gyp rebuild", "@img/sharp"),
    ("error /p/node_modules/canvas: Command failed.\nExit code: 1", "canvas"),
    ("Error: ERR_PNPM_EXECUTOR_LIFECYCLE_SCRIPT_FAILED\n  \u2570\u2500\u25b6 /p/node_modules/.pnpm/bcrypt@5/node_modules/bcrypt postinstall: `x` exited with exit status: 1", "bcrypt"),
    ("npm error code 3\nnpm error path /p\nnpm error command failed", ""),
])
def test_a_package_whose_script_failed(said, package):
    assert script_failed(said.split("\n")) == package and reason(said.split("\n")) == ""
