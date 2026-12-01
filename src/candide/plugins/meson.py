import pathlib

from candide.core.workspace import BuildFolder
from candide.plugins.meson_model import ReadText, python_paths, read_model

_PREFERRED_BUILD = "builddir"


class MesonBuild:
    name = "meson"

    def __init__(self, root: pathlib.Path, read_text: ReadText):
        self.root = pathlib.Path(root)
        self._read_text = read_text

    def folders(self) -> list[BuildFolder]:
        folders = [
            _build_folder(folder, self._read_text)
            for folder in self.root.iterdir()
            if (folder / "meson-info").is_dir()
        ]
        return sorted(folders, key=_first)


def activate(core) -> None:
    if not (core.workspace.root / "meson.build").is_file():
        return

    build = MesonBuild(core.workspace.root, core.runner.read_text)
    core.workspace.build_systems.append(build)
    folders = build.folders()
    if folders:
        core.workspace.set_active_build(folders[0])

    @core.commands.command("meson.tests")
    def meson_tests() -> list[str]:
        """List the tests of the active Meson build folder."""
        folder = core.workspace.active_build
        if folder is None:
            return []
        return [test.name for test in read_model(folder.path, core.runner.read_text).tests]


def _first(folder: BuildFolder) -> tuple[bool, str]:
    return folder.name != _PREFERRED_BUILD, folder.name


def _build_folder(folder: pathlib.Path, read_text: ReadText) -> BuildFolder:
    compile_commands = folder / "compile_commands.json"
    return BuildFolder(
        path=folder,
        name=folder.name,
        compile_commands=compile_commands if compile_commands.is_file() else None,
        python_paths=python_paths(read_model(folder, read_text)),
    )
