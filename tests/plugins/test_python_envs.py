import pytest

from candide.plugins.meson_jobs import Finished
from candide.plugins.python_envs import _reason


@pytest.mark.parametrize(
    "lines, reason",
    [
        (["  × Failed to build `speasy @ file:///x`", "      raise type(e)(message) from None",
          "      \x1b[1;35mRuntimeError\x1b[0m: Error getting the version", "", "hint: Build failures usually indicate"],
         "RuntimeError: Error getting the version"),
        (["ERROR: Could not find a version", "ERROR: No matching distribution found for nope", "[notice] A new release of pip"],
         "ERROR: No matching distribution found for nope"),
        (["cannot run uv: No such file or directory"], "cannot run uv: No such file or directory"),
        ([], "it failed"),
    ],
)
def test_the_reason_is_the_error_and_not_the_last_line(lines, reason):
    assert _reason(Finished(1, False, 0.0, tuple(lines))) == reason
