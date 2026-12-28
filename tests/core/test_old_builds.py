import pytest

from candide.core.old_builds import lacked_while_built

FAILED = ["error: The build backend returned an error", "  cause: Call to `setuptools.build_meta:__legacy__.get_requires_for_build_wheel` failed (exit status: 1)"]


@pytest.mark.parametrize(("lines", "package"), [
    ([*FAILED, "         \x1b[31mModuleNotFoundError: No module named 'numpy'\x1b[0m"], "numpy"),
    ([*FAILED, "         ModuleNotFoundError: No module named 'numpy.distutils'"], "numpy"),
    ([*FAILED, "         ModuleNotFoundError: No module named 'Cython'"], "cython"),
    ([*FAILED, "         ModuleNotFoundError: No module named 'pkg_resources'"], "pkg_resources"),
    ([*FAILED, "         ModuleNotFoundError: No module named 'my_company'"], None),  # never one that a stranger could have named so
    (["ModuleNotFoundError: No module named 'numpy'"], None),
    (FAILED, None),
])
def test_what_an_old_setup_py_does_not_ask_for(lines, package):
    assert lacked_while_built(lines) == package
