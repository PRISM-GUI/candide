import io
import json

import pytest

from candide.core.ready_made import last_python, made_only_for, newer_uv, not_built, python_to_fetch

FILES = [
    "matplotlib-3.2.2-cp37-cp37m-manylinux1_x86_64.whl", "matplotlib-3.2.2-cp38-cp38-manylinux1_x86_64.whl", "matplotlib-3.2.2-cp38-cp38-macosx_10_9_x86_64.whl",
    "matplotlib-3.2.2-cp39-cp39-win_amd64.whl", "matplotlib-3.2.2-pp36-pypy36_pp73-win32.whl", "matplotlib-3.2.2.tar.gz",
]


def answering(files, asked=None):
    def open_url(address, timeout):
        if asked is not None:
            asked.append(address)
        return io.BytesIO(json.dumps({"urls": [{"filename": name, "yanked": False} for name in files]}).encode())

    return open_url


def test_the_package_that_uv_could_not_build():
    said = ["   Building matplotlib==3.2.2", "error: Failed to build `matplotlib==3.2.2`", "  cause: The build backend returned an error"]
    assert not_built(said) == ("matplotlib", "3.2.2") and not_built(["error: no"]) is None


@pytest.mark.parametrize(("system", "machine", "last"), [("linux", "x86_64", "3.8"), ("darwin", "x86_64", "3.8"), ("darwin", "arm64", ""), ("win32", "AMD64", "3.9"), ("linux", "aarch64", "")])
def test_the_newest_python_it_is_ready_for_on_this_computer(system, machine, last):
    asked = []
    assert last_python("matplotlib", "3.2.2", answering(FILES, asked), system, machine) == last
    assert asked == ["https://pypi.org/pypi/matplotlib/3.2.2/json"]


def test_one_file_for_every_python_says_nothing():
    assert last_python("a", "1", answering(["a-1-cp38-abi3-manylinux1_x86_64.whl", "a-1-py3-none-any.whl"]), "linux", "x86_64") == ""


def test_no_answer_is_no_reason_to_fail():
    def refused(address, timeout):
        raise OSError("no network")

    assert last_python("a", "1", refused) == "" and last_python("a", "1", lambda address, timeout: io.BytesIO(b"[1]")) == ""


def test_uv_says_which_python_it_would_get_if_asked():
    said = "hint: A managed Python download is available for Python 3.14.2, but Python downloads are set to 'manual', use `uv python install 3.14.2` to install the required version"
    assert python_to_fetch(["error: No interpreter found for Python 3.14.2 in search path or managed installations", "", said]) == "3.14.2"
    assert python_to_fetch(["error: No interpreter found for Python 3.7 in search path"]) == ""


@pytest.mark.parametrize(("asked", "found"), [(">=0.13.14", "0.13.14"), (">=0.13.14, <0.14", "0.13.14"), ("==0.9.2", ""), ("<0.9", ""), (">=0.13; rm", "")])
def test_uv_says_that_the_project_asks_for_a_newer_one(asked, found):
    assert newer_uv([f"error: Required uv version `{asked}` does not match the running version `0.13.5`"]) == found


HINT = "hint: You require CPython 3.14 (`cp314`), but we only found wheels for `tensorflow` (v2.14.1) with the following Python ABI tags: `cp39`, `cp310`, `cp311`"


@pytest.mark.parametrize(("line", "found"), [
    (HINT, ("tensorflow", "2.14.1", "3.11")),
    (HINT.replace("CPython 3.14", "CPython 3.8"), None),  # an older one does not help
    (HINT.replace("ABI tags", "platform tags"), None),
    ("error: No solution found when resolving dependencies", None),
])
def test_uv_says_itself_which_python_a_package_is_only_made_for(line, found):
    assert made_only_for(["Resolving", line]) == found
