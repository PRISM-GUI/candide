import importlib.machinery
import json
import logging
import pathlib

from candide.core.workspace import BuildFolder

_LOGGER = logging.getLogger(__name__)
_EXTENSION_SUFFIXES = tuple(importlib.machinery.EXTENSION_SUFFIXES)
_PREFERRED_BUILD = "builddir"


class MesonBuild:
    name = "meson"

    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root)

    def folders(self) -> list[BuildFolder]:
        folders = [
            _build_folder(folder)
            for folder in self.root.iterdir()
            if (folder / "meson-info").is_dir()
        ]
        return sorted(folders, key=_first)


def activate(core) -> None:
    if not (core.workspace.root / "meson.build").is_file():
        return

    build = MesonBuild(core.workspace.root)
    core.workspace.build_systems.append(build)
    folders = build.folders()
    if folders:
        core.workspace.set_active_build(folders[0])

    @core.commands.command("meson.tests")
    def meson_tests() -> list[str]:
        """List the tests of the active Meson build folder."""
        folder = core.workspace.active_build
        return [] if folder is None else _test_names(folder.path)


def _first(folder: BuildFolder) -> tuple[bool, str]:
    return folder.name != _PREFERRED_BUILD, folder.name


def _build_folder(folder: pathlib.Path) -> BuildFolder:
    compile_commands = folder / "compile_commands.json"
    return BuildFolder(
        path=folder,
        name=folder.name,
        compile_commands=compile_commands if compile_commands.is_file() else None,
        python_paths=_python_paths(folder),
    )


def _python_paths(folder: pathlib.Path) -> list[pathlib.Path]:
    paths = []
    for target in _read_json(folder / "meson-info" / "intro-targets.json"):
        if target.get("type") != "shared module":
            continue
        for output in target.get("filename", []):
            path = pathlib.Path(output)
            if not path.is_absolute():
                path = folder / path
            if path.name.endswith(_EXTENSION_SUFFIXES) and path.parent not in paths:
                paths.append(path.parent)
    return paths


def _test_names(folder: pathlib.Path) -> list[str]:
    return [
        test["name"]
        for test in _read_json(folder / "meson-info" / "intro-tests.json")
        if "name" in test
    ]


def _read_json(path: pathlib.Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        # A build folder Meson has not finished configuring is normal: one line, no traceback.
        _LOGGER.warning("meson: cannot read %s: %s", path, error)
        return []
    return data if isinstance(data, list) else []
