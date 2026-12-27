import importlib
import sys

import pytest

from candide.core.gone_modules import _GONE, _GONE_NAMES, gone_module, gone_name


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


def test_a_name_that_went_is_told_from_what_an_old_package_says_while_it_is_built():
    said = "AttributeError: module 'configparser' has no attribute 'SafeConfigParser'. Did you mean: 'RawConfigParser'?"
    assert gone_name(said) == ("configparser.SafeConfigParser", "3.12", "3.11")
    assert gone_name("AttributeError: module 'numpy' has no attribute 'float'") is None and gone_name("") is None


@pytest.mark.parametrize("version", _GONE_NAMES, ids=str)
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_this_python_agrees_on_the_names(version):
    has = lambda name: hasattr(importlib.import_module(name.partition(".")[0]), name.partition(".")[2])
    there = {name for name in _GONE_NAMES[version] if has(name)}
    assert there == (set() if sys.version_info >= version else _GONE_NAMES[version])
