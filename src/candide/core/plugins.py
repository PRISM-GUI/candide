"""The plugins: what this Candide's packages declare as entry points, then the user's own files, `plugins/*.py` beside settings.toml.
Each has `activate(core)`, which may give back what to call when the project closes; that of a plugin some projects have by their files is a
`by_files.ByFiles`."""

import importlib.metadata
import importlib.util
import logging
import pathlib
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

from candide.core.by_files import ByFiles
from candide.core.extensions import own_folder

if TYPE_CHECKING:
    from candide.core.core import Core

_LOGGER = logging.getLogger(__name__)
FOLDER = "plugins"


def load_plugins(
    core: "Core", names: list[str] | None = None
) -> tuple[list[str], list[tuple[str, str]]]:
    loaded = []
    core.add_teardown(core.plugins_by_files.stop)
    failures: list[tuple[str, str]] = []
    for name, load in _found():
        if names is not None and name not in names:
            continue
        try:
            activate = load()
            teardown = core.plugins_by_files.add(name, activate) if isinstance(activate, ByFiles) else activate(core)
        except Exception as error:
            _LOGGER.exception("plugin %s failed", name)
            failures.append((name, str(error)))
            continue
        if callable(teardown):
            core.add_teardown(teardown)
        loaded.append(name)
    return loaded, failures


_LAST = ("make", "declared_build")  # they leave to the other build systems the projects those know


def _found() -> Iterator[tuple[str, Callable]]:
    """The name of each, and what gives its `activate`."""
    found = importlib.metadata.entry_points(group="candide.plugins")  # in the order of pyproject.toml, or of the alphabet: the installer's choice
    for entry_point in sorted(found, key=lambda each: _LAST.index(each.name) if each.name in _LAST else -1):
        yield entry_point.name, entry_point.load
    for path in sorted(own_folder(FOLDER).glob("*.py")):
        yield f"{FOLDER}/{path.name}", lambda path=path: _activate_of(path)


def _activate_of(path: pathlib.Path) -> Callable:
    spec = importlib.util.spec_from_file_location(f"candide_own_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.activate
