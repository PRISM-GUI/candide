import json
import logging
import pathlib
import shutil

from candide.core.workspace import BuildFolder
from candide.plugins.meson_jobs import Jobs, RunResult
from candide.plugins.meson_model import MesonModel, ReadText, python_paths, read_model

_LOGGER = logging.getLogger(__name__)
_SAVED = "meson.json"
# The machine file template's [binaries]: Meson's name for each tool, the program looked up.
_TOOLS = (("c", "cc"), ("cpp", "c++"), ("ar", "ar"), ("strip", "strip"), ("pkg-config", "pkg-config"))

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


def activate(core):
    if not (core.workspace.root / "meson.build").is_file():
        return None
    return MesonPlugin(core).stop


class MesonPlugin:
    """Meson's build folders, set up, built and tested through the core's runner."""

    def __init__(self, core):
        self._core = core
        self._build = MesonBuild(core.workspace.root, core.runner.read_text)
        self._jobs = Jobs(core.runner, core.output)
        core.workspace.build_systems.append(self._build)
        self._activate(self._saved_choice())
        for name, function, mutating in (
            ("meson.tests", self.tests, False),
            ("meson.folders", self.folders, False),
            ("meson.model", self.model, False),
            ("meson.select", self.select, True),
            ("meson.setup", self.setup, True),
            ("meson.machine_template", self.machine_template, True),
        ):
            core.commands.command(name, mutating=mutating)(function)

    def stop(self) -> None:
        self._jobs.cancel_all()

    def tests(self) -> list[str]:
        """List the tests of the active Meson build folder."""
        model = self.model()
        return [] if model is None else [test.name for test in model.tests]

    def folders(self) -> list[str]:
        """The project's Meson build folders, the active one first."""
        return [folder.name for folder in self._build.folders()]

    def model(self) -> MesonModel | None:
        """What Meson knows of the active build folder: targets, tests, machine files, results."""
        folder = self._core.workspace.active_build
        return None if folder is None else read_model(folder.path, self._core.runner.read_text)

    def select(self, name: str) -> str:
        """Make build folder `name` the active one; it stays active after a restart."""
        if not self._activate(name) or self._core.workspace.active_build.name != name:
            raise ValueError(f"no Meson build folder named {name!r}")
        self._save_choice(name)
        return name

    def setup(
        self,
        name: str,
        buildtype: str = "debug",
        native_files: list[str] | None = None,
        cross_files: list[str] | None = None,
        options: list[str] | None = None,
    ) -> RunResult:
        """Set up a new build folder `name` with these machine files and -D options; it becomes
        the active one."""
        argv = ["meson", "setup", name, f"--buildtype={buildtype}"]
        argv += [f"--native-file={path}" for path in native_files or []]
        argv += [f"--cross-file={path}" for path in cross_files or []]
        argv += [f"-D{option}" for option in options or []]
        finished = self._jobs.run(name, argv, self._core.workspace.root, cancellable=False)
        if finished.exit_code == 0:
            self.select(name)
        return RunResult(" ".join(argv), finished.exit_code, finished.cancelled, finished.seconds)

    def machine_template(self, name: str) -> str:
        """Write a machine file naming the compilers found on PATH (kept if it exists); returns
        its path in the workspace."""
        relative = f".candide/machines/{name}.ini"
        path = self._core.workspace.root / relative
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            found = [(key, shutil.which(program)) for key, program in _TOOLS]
            lines = ["[binaries]"] + [f"{key} = '{where}'" for key, where in found if where]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return relative

    def _activate(self, preferred: str | None) -> bool:
        folders = self._build.folders()
        chosen = next((folder for folder in folders if folder.name == preferred), None)
        chosen = chosen or (folders[0] if folders else None)
        if chosen is not None:
            self._core.post(lambda: self._core.workspace.set_active_build(chosen))
        return chosen is not None

    def _saved_choice(self) -> str | None:
        if self._core.persist_dir is None:
            return None
        try:
            return json.loads((self._core.persist_dir / _SAVED).read_text(encoding="utf-8"))["active"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_choice(self, name: str) -> None:
        if self._core.persist_dir is None:
            return
        try:
            (self._core.persist_dir / _SAVED).write_text(json.dumps({"active": name}), encoding="utf-8")
        except OSError:
            _LOGGER.exception("cannot save the active build folder")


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
