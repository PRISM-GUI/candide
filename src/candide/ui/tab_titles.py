"""What the tab of a file, a page or a tool is called."""

from __future__ import annotations

import pathlib

from candide.ui.assembly_tab import ASSEMBLY_KEY
from candide.ui.blocks_tab import BLOCKS_KEY
from candide.ui.chip_tab import CHIP_KEY
from candide.ui.ci_window import is_run_key, run_title
from candide.ui.diagram_tab import diagram_title, is_diagram_key
from candide.ui.file_pages import is_page_key, page_path
from candide.ui.git_window import tab_title
from candide.ui.github_window import is_github_key, thread_title
from candide.ui.module_map_tab import MODULES_KEY
from candide.ui.profile_tab import PROFILE_KEY
from candide.ui.pull_review_window import is_pull_key, pull_title
from candide.ui.release_window import is_release_key, release_title
from candide.ui.review_window import is_review_key, review_title
from candide.ui.start_tab import START_KEY
from candide.ui.timeline_tab import TIMELINE_KEY
from candide.ui.timing_tab import TIMING_KEY
from candide.ui.trends_panel import TRENDS_KEY
from candide.ui.value_page import is_value_key, value_of
from candide.ui.waves_tab import WAVES_KEY
from candide.ui.window_tab import WINDOW_KEY

# The tools that open as a tab among the files.
TOOL_TITLES = {
    START_KEY: "Start", TRENDS_KEY: "Trends", MODULES_KEY: "Module map", ASSEMBLY_KEY: "Assembly", WAVES_KEY: "Waves",
    BLOCKS_KEY: "Block Diagram", CHIP_KEY: "Chip", PROFILE_KEY: "Profile", TIMING_KEY: "Time", WINDOW_KEY: "Window",
    TIMELINE_KEY: "Timeline",
}


# The tabs whose title is said by what they show, not by the name of a file.
_DYNAMIC_TITLES = (
    (is_page_key, lambda key: pathlib.PurePath(page_path(key)).name),
    (is_value_key, value_of),
    (is_diagram_key, diagram_title),
    (is_review_key, review_title),
    (is_github_key, thread_title),
    (is_pull_key, pull_title),
    (is_run_key, run_title),
    (is_release_key, release_title),
)


def is_dynamic_key(key: str) -> bool:
    """Whether the tab is one of those."""
    return any(is_one(key) for is_one, _title in _DYNAMIC_TITLES)


def title_of_tab(key: str, library: set[str]) -> str:
    if key in TOOL_TITLES:
        return TOOL_TITLES[key]
    for is_one, title in _DYNAMIC_TITLES:
        if is_one(key):
            return title(key)
    if key not in library:
        return tab_title(key)
    path = pathlib.PurePath(key)
    name = f"{path.parent.name}/{path.name}" if path.name == "__init__.py" else path.name
    return f"{name} (read-only)"
