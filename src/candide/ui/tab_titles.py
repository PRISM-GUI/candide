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
from candide.ui.timing_tab import TIMING_KEY
from candide.ui.trends_panel import TRENDS_KEY
from candide.ui.value_page import is_value_key, value_of
from candide.ui.waves_tab import WAVES_KEY
from candide.ui.window_tab import WINDOW_KEY

# The tools that open as a tab among the files.
TOOL_TITLES = {
    START_KEY: "Start", TRENDS_KEY: "Trends", MODULES_KEY: "Module map", ASSEMBLY_KEY: "Assembly", WAVES_KEY: "Waves",
    BLOCKS_KEY: "Block Diagram", CHIP_KEY: "Chip", PROFILE_KEY: "Profile", TIMING_KEY: "Time", WINDOW_KEY: "Window",
}


def title_of_tab(key: str, library: set[str]) -> str:
    if key in TOOL_TITLES:
        return TOOL_TITLES[key]
    if is_page_key(key):
        return pathlib.PurePath(page_path(key)).name
    if is_value_key(key):
        return value_of(key)
    if is_diagram_key(key):
        return diagram_title(key)
    if is_review_key(key):
        return review_title(key)
    if is_github_key(key):
        return thread_title(key)
    if is_pull_key(key):
        return pull_title(key)
    if is_run_key(key):
        return run_title(key)
    if is_release_key(key):
        return release_title(key)
    if key not in library:
        return tab_title(key)
    path = pathlib.PurePath(key)
    name = f"{path.parent.name}/{path.name}" if path.name == "__init__.py" else path.name
    return f"{name} (read-only)"
