"""Python runs this at its start: one that a profiled program starts is noted too, by candide/sampler.py."""

import os
import sys

_FOLDER = os.path.dirname(os.path.abspath(__file__))


def _follow():
    import types

    path = os.path.join(os.path.dirname(_FOLDER), "sampler.py")
    sampler = types.ModuleType("candide_sampler")
    with open(path, "rb") as file:
        exec(compile(file.read(), path, "exec"), sampler.__dict__)
    sampler.follow_this_one()


def _run_the_one_hidden():
    """The file of this name the Python would have run without us."""
    sys.path[:] = [folder for folder in sys.path if os.path.abspath(folder) != _FOLDER]
    ours = sys.modules.pop("sitecustomize", None)
    try:
        import sitecustomize  # noqa: F401
    except ImportError as error:
        if error.name != "sitecustomize":
            raise
    finally:
        sys.modules.setdefault("sitecustomize", ours)


if sys.version_info >= (3, 8):
    _follow()
    _run_the_one_hidden()
