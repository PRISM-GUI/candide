import importlib.metadata
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from candide.core.core import Core

_LOGGER = logging.getLogger(__name__)


def load_plugins(core: "Core", names: list[str] | None = None) -> list[str]:
    loaded = []
    for entry_point in importlib.metadata.entry_points(group="candide.plugins"):
        if names is not None and entry_point.name not in names:
            continue
        try:
            entry_point.load()(core)
        except Exception:
            _LOGGER.exception("plugin %s failed", entry_point.name)
            continue
        loaded.append(entry_point.name)
    return loaded
