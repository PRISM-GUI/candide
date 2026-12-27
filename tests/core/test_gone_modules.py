import sys

import pytest

from candide.core.gone_modules import _GONE, gone_module


@pytest.mark.parametrize(
    ("modules", "last"),
    [
        (["imp"], ("imp", "3.12", "3.11")),
        (["numpy", "telnetlib"], ("telnetlib", "3.13", "3.12")),
        (["cgi", "distutils.core"], ("distutils", "3.12", "3.11")),
        (["numpy"], None),
        ([], None),
    ],
)
def test_the_first_module_to_go(modules, last):
    assert gone_module(modules) == last


@pytest.mark.parametrize("version", _GONE, ids=str)
def test_this_python_agrees(version):
    there = {name for name in _GONE[version] if name in sys.stdlib_module_names}
    assert there == (set() if sys.version_info >= version else _GONE[version])
