"""The project's Python environment in the window: which one, in the status bar; the offer to make one; and
the form that makes it, with the commands it runs. Held by the window, `w`: its py_* fields."""

from __future__ import annotations

import itertools
import os
import pathlib
import re
import shlex
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial

import prism

from candide.core import system_python, tools
from candide.core.gone_modules import Gone, gone_module, gone_name
from candide.core.python_choice import candidates, chosen, folder_of, python_in
from candide.core.imports_read import imported, text_of
from candide.core.packages_named import PLUGINS, builders_with, modules_not_found, packages_for, with_its_extra
from candide.core.python_env import FOLDER, PythonProject, installations, is_of, python_named, sees_the_system, takes, uv_program, version_of
from candide.core.python_needs import read_note
from candide.core.python_packages import absent, has, lacking_builders, name_in
from candide.core.setup import Typed, package_manager
from candide.core.trust import Trust
from candide.core.workspace import is_vendored
from candide.plugins.maturin import building, rust_modules
from candide.ui.offers import Offer
from candide.ui.packages_window import PANEL, PackagesSide

_OFFER = "python.environment"
_OLDER = "python.older"
_FETCH = "python.fetch"  # the offer to get the Python the project is for
_COMPILED = "python.compiled"  # the offer of a Python for which nothing is compiled
_LIBRARY = "python.library"
_NAMED = 4  # packages in one line
_MOST_READ = 100  # files of the project, for what they import
_CREATE = "python.create_environment"
_OUTDATED = "python.dependencies"
_ITSELF = "python.itself"
_RUST = "python.rust_module"
_LACKING = "python.lacks"
_MAY_BE_THERE = frozenset(("rpm", *PLUGINS.values()))
_SYSTEM = "python.system_python"  # the environment made with the Python of the system, which sees its packages
_SYSTEM_PACKAGES = "python.system_packages"  # the package of the system that brings a module
_TO_THE_ENVIRONMENT = {"cmake": "cmake.use_environment", "meson": "meson.reconfigure"}  # the command that takes the project's Python
_OF_BUILD = "python.of_build"
_ANOTHER = "Another folder\u2026"
_AUTOMATIC = "The one in the project's folder"


def _lacking(environment) -> str:
    if environment.incomplete:
        return " (incomplete)"
    return " (packages missing)" if environment.lacking else " (out of date)" if environment.outdated else ""


def _outdated_text(environment) -> str:
    lacks = environment.lacking
    if not lacks:
        return "The project's dependencies changed since its Python environment was made."
    more = f" and {len(lacks) - _NAMED} more" if len(lacks) > _NAMED else ""
    return f"The project asks for packages its Python environment ({environment.folder}) does not have: {', '.join(lacks[:_NAMED])}{more}."


def _holds(root: pathlib.Path, module: str) -> bool:
    return any((folder / name).exists() for folder in (root, root / "src", root / "python") for name in (module, f"{module}.py"))


def _named(folder: pathlib.Path, root: pathlib.Path) -> str:
    """Each its own: two may have one name."""
    where = folder.relative_to(root).as_posix() if folder.is_relative_to(root) else str(folder)
    return f"Python {version_of(python_in(folder))}   {where}"


class PythonSide:
    def __init__(self, window, envs):
        self.w = window
        self._envs = envs
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-python")
        self._after: Callable[[], object] | None = None  # what waits for the environment being made
        self._unsubscribe = envs.observe(lambda: window._post(self.refresh))
        self._project = None
        self._instead = ""  # the Python to begin again with, once what is being made has stopped
        self._asked_last: dict = {}
        self._build_switched = False
        self._packages = PackagesSide(window, envs, self)
        if not self.there:
            window.core.panels.hold_back(PANEL)
        window.py_state.observe(lambda _clicks: envs.cancel() if envs.making else self.show())
        for field in (window.py_version, window.py_with, window.py_itself):
            field.observe(lambda _value: self._preview())
        for field in (window.py_version, window.py_with):
            field.on_submit(lambda _text: self._create() if window.py_ready.value else None)
        window.py_get_uv.observe(lambda _clicks: self._get_uv())
        window.py_go.observe(lambda _clicks: self._create())
        window.py_cancel.observe(lambda _clicks: setattr(window.py_popup, "open", False))

    def close(self) -> None:
        self._unsubscribe()
        self._packages.close()
        self._worker.shutdown(wait=False, cancel_futures=True)

    @property
    def there(self) -> bool:
        return self._envs.current.python is not None or self._envs.current.is_project

    @property
    def summary(self) -> str:
        now = self._envs.current
        return f"{now.version} in {now.folder}{_lacking(now)}" if now.python else "no environment: make one"

    def refresh(self) -> None:
        now, w = self._envs.current, self.w
        w.py_there.value = self.there
        if self.there:
            w.let_in_panel(PANEL)
        state = f"Python {now.version}{_lacking(now)}" if now.python else "No Python environment"
        w.py_state.text = "Stop installing" if self._envs.making else state
        w._start.project.refresh()
        if self.there:
            self._packages.refresh()
        if now.python:
            w._offers.withdraw(_OFFER)
        elif self.there and not self._envs.making and Trust().trusts(self._envs.root):
            where = "This Python project" if self._envs.folder == self._envs.root else f"The Python project in {self._envs.folder.relative_to(self._envs.root).as_posix()}"
            text = f"{where} has no environment: Candide can make one and install what it needs."
            w._offers.make(Offer(_OFFER, text, "Create it\u2026", self.show))
        if now.outdated and not self._envs.making and Trust().trusts(self._envs.root):
            w._offers.make(Offer(_OUTDATED, _outdated_text(now), "Install them", self._update))
        else:
            w._offers.withdraw(_OUTDATED)
        self.check_build()
        self._offer_a_ready_python()

    def _offer_a_ready_python(self) -> None:
        """While packages are compiled, which takes minutes, when an older Python needs none of that."""
        compiled = self._envs.compiled
        if compiled is None or not self._asked_last or self._asked_last.get("system_packages"):  # another Python would not see them
            self.w._offers.withdraw(_COMPILED)
            return
        first, *more = compiled.packages
        named = f"{', '.join([first, *more[:-1]])} and {more[-1]} are" if more else f"{first} is"
        text = f"{named} being compiled, which takes minutes: the newest Python with {'them' if more else 'it'} ready is {compiled.python}."
        self.w._offers.make(Offer(_COMPILED, text, f"Use {compiled.python}", partial(self._begin_again_with, compiled.python), "Go on", kept=False, first=True))

    def _begin_again_with(self, python: str) -> None:
        if self._envs.making:
            self._instead = python
            self._envs.cancel()

    def check_build(self) -> None:
        """A build keeps the Python it found when it was set up, before there was an environment say. Meson's may only run scripts with it:
        said when it makes a module for it."""
        now = self.w.core.workspace.active_build
        used = self._python_of_build() if self.w._meson.system == "cmake" or (now is not None and now.python_paths) else ""
        if not used:
            self.w._offers.withdraw(_OF_BUILD)
        elif not self._build_switched:
            self.w._offers.make(Offer(_OF_BUILD, self._other_python(used), "Use the environment", self._switch_build))

    def _python_of_build(self) -> str:
        """The Python of the build, when it is not the project's; else ""."""
        now, root = self._envs.current.python, self._envs.root
        if now is None or self._envs.making or self.w._meson.system not in _TO_THE_ENVIRONMENT or not Trust().trusts(root):
            return ""
        used = self.w.core.commands.run(self.w._meson.command("python"))
        return used if used and pathlib.PurePath(used).parent != now.parent else ""  # by name: an environment's Python is a link

    def _other_python(self, used: str) -> str:
        return f"The build uses {used}, not the project's Python environment ({self._envs.current.folder})."

    def build_again(self, build: Callable[[], None]) -> None:
        """With the environment that was just made: a build folder keeps the Python it found before."""
        if not self._python_of_build():
            build()
            return
        self.w._offers.withdraw(_OF_BUILD)
        self._switch_build(build)

    def _switch_build(self, then: Callable[[], None] = lambda: None) -> None:
        self._build_switched = True  # a project may name its Python itself: not offered again and again

        def switched(done: Future) -> None:
            if not done.exception() and done.result().exit_code == 0:
                self.w._post(then)

        self.w._run_command(_TO_THE_ENVIRONMENT[self.w._meson.system], worker=self.w.core.builder).add_done_callback(switched)

    def submit(self, work: Callable[..., object], *args: object) -> Future:
        """One change of the environment at a time."""
        return self._worker.submit(work, *args)

    def _update(self) -> None:
        self.w.status.value = "Installing the project's dependencies\u2026"
        self._worker.submit(self._envs.update).add_done_callback(lambda done: self.w._post(lambda: self._updated(done)))

    def _updated(self, done: Future) -> None:
        self.w.status.value = str(done.exception() or done.result())
        if done.exception() is not None:
            self._offer_way_out(None)

    def offer_package(self, package: str, then: Callable[[], None]) -> None:
        """What the user asked for needs a package. `then` does it again, once the package is there."""
        key = f"{_OFFER}.{package}"
        if self._envs.current.python is None:
            text = f"This needs {package}, and the project has no Python environment to install it in."
            self.w._offers.make(Offer(key, text, "Create one\u2026", lambda: self.show(lambda: self._install(package, then=then)), first=True))
            return
        text = f"This needs {package}, which is not in the project's Python environment: {self._command(package)}"
        self.w._offers.make(Offer(key, text, "Install it", lambda: self._install(package, then=then), first=True))

    def lacks(
        self, who_needs: str, modules: tuple[str, ...], again: Callable[[], object], afresh: Callable[[], object] | None = None,
        imports: Callable[[], tuple[str, ...]] = tuple,
    ) -> None:
        """`who_needs`: "The tests need" or "The build needs"; it failed without `modules`. `afresh`: again in a new Python, since one that runs does not see
        a project installed where its sources are. What the project declares and lacks has its own offer; the name of a
        module does not tell which package to install, unless the project says it. `imports`: all it will ask for, the next ones too."""
        now, project = self._envs.current, self._envs.project() or PythonProject()
        named = ", ".join(modules[:_NAMED])
        gone = gone_module(module for module in modules if not _holds(self._envs.folder, module))
        if gone and not (now.python and gone.is_in(now.version)):
            self._offer_older(who_needs, gone, afresh or again)
        elif now.python is None:
            text = f"{who_needs} {named}, and the project has no Python environment: Candide can make one and install what it needs."
            self.w._offers.make(Offer(_OFFER, text, "Create it\u2026", lambda: self.show(afresh or again), first=True))
        elif (used := self._python_of_build()) and not self._build_switched:
            text = f"{who_needs} {named}. {self._other_python(used)}"
            self.w._offers.make(Offer(_OF_BUILD, text, "Use the environment", lambda: self._switch_build(again), first=True))
        elif rust := rust_modules(self._envs.folder).intersection(modules):
            how = "maturin develop" if building(now.python)[-1] == "develop" else "pip install -e ."
            text = f"{who_needs} {', '.join(rust)}, which this project writes in Rust and has not built: {how}"
            self.w._offers.make(Offer(_RUST, text, "Build it", lambda: self._build_module(afresh or again), first=True))
        elif project.installs and self._has_itself(modules):
            text = f"{who_needs} {named}: the project itself is not installed in its Python environment ({now.folder})."
            self.w._offers.make(Offer(_ITSELF, text, "Install it", lambda: self._install_itself(afresh or again), first=True))
        elif packages := self._to_install(project, modules):
            extra, wanted = with_its_extra(self._envs.root, self._envs.folder, project, packages.values())
            next_ones = packages_for(self._envs.root, self._envs.folder, project, [each for each in imports() if each not in modules])
            there_not = absent(folder_of(now.python), next_ones.values())
            packages |= {module: package for module, package in next_ones.items() if package in there_not}
            wanted = tuple(dict.fromkeys([*wanted, *packages.values()]))
            whose = f"of the project's {'extra' if extra in project.extras else 'group'} \u201c{extra}\u201d" if extra else "not in the project's Python environment"
            text = f"{who_needs} {', '.join(packages)}, {whose}: {self._command(*wanted)}"
            self.w._offers.make(Offer(_LACKING, text, "Install", lambda: self._install(*wanted, then=again), first=True))
        elif not self._offer_the_system_python(who_needs, modules, afresh or again):
            self._offer_system_packages(who_needs, modules)

    def _to_install(self, project: PythonProject, modules: tuple[str, ...]) -> dict[str, str]:
        """But for what is there and does not help: the `rpm` of PyPI, which only leads to that of the system, or a plugin of pytest that is turned off."""
        found = packages_for(self._envs.root, self._envs.folder, project, modules)
        return {module: package for module, package in found.items() if module not in _MAY_BE_THERE or not has(folder_of(self._envs.current.python), package)}

    def _offer_older(self, who_needs: str, gone: Gone, then: Callable[[], object] | None) -> None:
        text = f"{who_needs} {gone.name}, which Python no longer has since {gone.since}: Candide can make the environment with {gone.last}."
        self._offer_python(text, gone.last, then)

    def _offer_python(self, text: str, version: str, then: Callable[[], object] | None) -> None:
        self.w._offers.make(Offer(_OLDER, text, f"Use {version}\u2026", lambda: self.show(then, version), first=True))

    def will_bring(self, program: str) -> bool:
        """Whether `program`, which Meson or CMake did not find, comes with the environment that the project has not yet: one line offers to make it."""
        project = self._envs.project()
        if self._envs.current.python is not None or project is None or name_in(program) not in map(name_in, project.builders):
            return False
        text = f"The build needs {program}, which comes with the project's Python environment: Candide can make it."
        self.w._offers.make(Offer(_OFFER, text, "Create it\u2026", lambda: self.show(self.w._meson.show_setup), first=True))
        return True

    def bringing(self, program: str) -> str:
        """The command that installs what builds the project, when the environment lacks it and `program` comes with it; else ""."""
        now, project = self._envs.current, self._envs.project()
        if now.python is None or project is None:
            return ""
        lacking = lacking_builders(project, folder_of(now.python))
        packages = builders_with(self._envs.root, self._envs.folder, project, lacking, program)
        return self._command(*packages) if packages else ""

    def _install_itself(self, then: Callable[[], None]) -> None:
        project = self._envs.project()
        slow = project is not None and project.compiles  # and nothing shows while it does
        self.w.status.value = "Compiling and installing the project, which may take minutes\u2026" if slow else "Installing the project\u2026"
        future = self._worker.submit(self._envs.install_itself)
        future.add_done_callback(lambda done: self.w._post(lambda: self._installed("The project", done, then)))

    def _build_module(self, then: Callable[[], None]) -> None:
        self.w.status.value = "Building the project's Rust module\u2026"
        future = self._worker.submit(self._envs.build_module)
        future.add_done_callback(lambda done: self.w._post(lambda: self._installed("The Rust module", done, then)))

    def _offer_way_out(self, then: Callable[[], object] | None) -> None:
        self._offer_python_it_was_made_for(then) or self._offer_library()

    def _offer_python_it_was_made_for(self, then: Callable[[], object] | None) -> bool:
        if (old := self._envs.too_old) is None:
            return False
        text = f"{old.package}, which the project asks for, was last made for Python {old.python}: Candide can make the environment with it."
        self._offer_python(text, old.python, then)
        return True

    def _offer_library(self) -> bool:
        """Of this computer: a package is compiled with it, and did not find it."""
        if (lacks := self._envs.lacks) is None:
            return False
        text = f"{lacks.package or 'A package'} is compiled here, and needs {lacks.library}: {lacks.command}"
        self.w._offers.make(Offer(_LIBRARY, text, "In a terminal", lambda: self.w._setup.do(Typed(lacks.command)), "Not now", kept=False, first=True))
        return True

    def _offer_the_system_python(self, who_needs: str, modules: tuple[str, ...], then: Callable[[], object] | None) -> bool:
        """Of this computer: the modules a program did not find come with packages of the system's own Python, which the
        project's environment does not see."""
        folder = self._envs.folder / FOLDER
        theirs = system_python.version()
        if (now := self._envs.current).python is None or folder_of(now.python) != folder or not takes(self._envs.folder, theirs):
            return False
        if sees_the_system(folder) and is_of(now.version, theirs):
            return False
        if not (there := system_python.those_there(modules)):
            return False
        named = ", ".join(there[:_NAMED])
        text = f"{who_needs} {named}, which only the system's own Python has: Candide can make the environment with it (Python {theirs})."
        self.w._offers.make(Offer(_SYSTEM, text, "Make it", lambda: self._make_with_the_system(then), first=True))
        return True

    def _offer_system_packages(self, who_needs: str, modules: tuple[str, ...]) -> bool:
        """Of this computer: a package of the system brings the modules a program did not find, those the table knows."""
        manager = package_manager()
        there = system_python.those_there(modules)
        known = tuple(module for module in modules if module not in there and system_python.command_for((module,), manager))
        command = system_python.command_for(known, manager)
        if command is None or not takes(self._envs.folder, system_python.version()):
            return False
        verb = "comes" if len(known) == 1 else "come"
        text = f"{who_needs} {', '.join(known[:_NAMED])}, which {verb} with a package of the system: {command}"
        self.w._offers.make(Offer(_SYSTEM_PACKAGES, text, "In a terminal", lambda: self.w._setup.do(Typed(command)), "Not now", kept=False, first=True))
        return True

    def _make_with_the_system(self, then: Callable[[], object] | None) -> None:
        """The environment again, with the Python of the system: with what was chosen for it last, what the project suggests otherwise, and then `then`."""
        project, note = self._envs.project(), read_note(self._envs.folder / FOLDER)
        include = [name for name in note.include if name in project.choices] if note and project else list(project.suggested) if project else []
        self._after = then
        self._start_making({"include": include, "version": "", "install_project": note.itself if note else True, "system_packages": True})

    def _command(self, *packages: str) -> str:
        inside = f"{self._envs.root}{os.sep}"
        try:
            commands = installations(self._envs.current.python, self._envs.project(), *packages, uv=uv_program())
        except ValueError as error:
            return str(error)
        return " && ".join(shlex.join([pathlib.Path(program).name, *(part.replace(inside, "") for part in rest)]) for program, *rest in commands)

    def _install(self, *packages: str, then: Callable[[], None]) -> None:
        named = ", ".join(map(name_in, packages))
        self.w.status.value = f"Installing {named}\u2026"
        future = self._worker.submit(self._envs.install, *packages)
        future.add_done_callback(lambda done: self.w._post(lambda: self._installed(named, done, then, len(packages) > 1)))

    def _installed(self, package: str, done: Future, then: Callable[[], None], many: bool = False) -> None:
        if (error := done.exception()) is not None:
            self.w.status.value = str(error)
            self._offer_way_out(then)
            return
        self.w.status.value = f"{package} {'are' if many else 'is'} installed"
        then()

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.py_title),
                vb.form(
                    lambda: (
                        vb.form_row("Python", w.py_version),
                        vb.form_row("Install also", w.py_with),
                        vb.form_row("", w.py_choices),
                        vb.form_row("", w.py_itself),
                    )
                ),
                vb.widget(w.py_commands),
                vb.visible_if(w.py_no_uv, lambda: vb.hstack(w.py_uv_text, w.py_get_uv)),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.py_cancel), vb.enabled_if(w.py_ready, lambda: vb.widget(w.py_go)))),
            )
        )

    def show(self, then: Callable[[], object] | None = None, version: str = "") -> None:
        """`then`: what waits for the environment. `version`: the Python proposed."""
        w, now = self.w, self._envs.current
        if self._envs.making:
            w.status.value = "The environment is being made: see its output"
            return
        declared = self._envs.project()
        self._project = project = declared or PythonProject()
        self._after = then
        w.py_title.value = (
            f"Python {now.version} in {now.folder}. Making it again replaces .venv, once the new one is ready." if now.python
            else "Makes .venv in the project's folder. Tests, runs, terminals and the language server use it at once."
        )
        w.py_version.value = version or (python_named(self._envs.folder) if uv_program() is not None else "")
        w.py_no_uv.value = uv_program() is None
        w.py_with.value = ", ".join(project.suggested or self._part_shown(project))
        no_choice = "The project has no extras" if declared else "It begins empty: no file of the project says what it needs. What its code imports is offered next."
        w.py_choices.value = f"The {'folder' if project.parts else 'project'} has: {', '.join(project.choices)}" if project.choices else no_choice
        w.py_itself.value = project.installs and (uv_program() is None or not project.compiles)
        trusted = Trust().trusts(self._envs.root)
        w.py_go.text = ("Make it again" if now.python else "Create") if trusted else "Trust this folder and create"
        self._preview()
        w.py_popup.open = True

    def _has_itself(self, modules) -> bool:
        """Whether one of these modules is written in the project."""
        folder = self._envs.folder
        return any(_holds(own, module) for own in (folder, *(folder / member for member in self._envs.members())) for module in modules)

    def _part_shown(self, project: PythonProject) -> list[str]:
        """The package, among several side by side, of the file one works on."""
        shown = f"{self._envs.root / (self.w.core.shown_file() or '')}"
        return [part for part in project.parts if shown.startswith(f"{self._envs.folder / part}{os.sep}")]

    def choose(self) -> None:
        """The quick popup, with the environments there are."""
        root = self._envs.root
        there = {_named(folder, root): folder for folder in candidates(root, self._envs.folder)}
        picks = {**({_AUTOMATIC: None} if chosen(root) else {}), **there}
        self.w._choose([*picks, _ANOTHER], lambda label: self._browse() if label == _ANOTHER else self._chosen(picks[label]), "Which Python runs this project?")

    def _browse(self) -> None:
        prism.choose_files(self._browsed, kind="folder", title="Choose the environment's folder")

    def _browsed(self, folders: list[str], error: str) -> None:
        if error:
            self.w.status.value = error
        elif folders:
            self._chosen(pathlib.Path(folders[0]))

    def _chosen(self, folder: pathlib.Path | None) -> None:
        try:
            self.w.status.value = self._envs.choose(str(folder or ""))
        except ValueError as error:
            self.w.status.value = str(error)

    def _get_uv(self) -> None:
        self.w.py_popup.open = False
        self.w._setup.show()

    def _asked(self) -> dict:
        w = self.w
        return {
            "include": [name for name in re.split(r"[,\s]+", w.py_with.value) if name],
            "version": w.py_version.value.strip(),
            "install_project": bool(w.py_itself.value),
        }

    def _preview(self) -> None:
        """The very commands that will run, or why there are none."""
        if self._project is None:
            return
        asked = self._asked()
        try:
            commands = self._envs.commands(asked["include"], asked["version"], asked["install_project"])
        except ValueError as error:
            self.w.py_commands.value, self.w.py_ready.value = str(error), False
        else:
            self.w.py_commands.value, self.w.py_ready.value = "\n".join(map(shlex.join, commands)), True

    def _create(self) -> None:
        self.w.py_popup.open = False
        self.w._offers.withdraw(_OFFER)
        self.w._offers.withdraw(_OLDER)
        self.w._offers.withdraw(_LIBRARY)
        self.w._offers.withdraw(_FETCH)
        self.w._offers.withdraw(_SYSTEM)
        self.w._offers.withdraw(_SYSTEM_PACKAGES)
        if not Trust().trusts(self._envs.root):
            Trust().trust(self._envs.root)
            self.w.offer_reopen()
        self._start_making(self._asked())

    def _start_making(self, asked: dict) -> None:
        self._asked_last = asked
        self.w._reveal_panel("build")
        future = self.w._run_command(_CREATE, worker=self._worker, **asked)
        future.add_done_callback(lambda done: self.w._post(lambda: self._made(done, asked)))

    def _offer_newer_uv(self, asked: dict) -> bool:
        if not (version := self._envs.newer_uv):
            return False
        text = f"This project asks for uv {version} or newer, and yours is older: Candide can get the newest for itself."
        self.w._offers.make(Offer(_FETCH, text, "Get it", lambda: self._get_newer_uv(version, asked), "Not now", kept=False, first=True))
        return True

    def _get_newer_uv(self, version: str, asked: dict) -> None:
        self.w.status.value = "Getting the newest uv\u2026"
        future = self._worker.submit(tools.install, f"uv>={version}")
        future.add_done_callback(lambda done: self.w._post(lambda: self._installed("uv", done, lambda: self._start_making(asked))))

    def _offer_to_fetch(self, asked: dict) -> bool:
        """The Python that is not on this computer."""
        if not (version := self._envs.to_fetch):
            return False
        text = f"This needs Python {version}, which is not on this computer: uv can download it, for you alone."
        self.w._offers.make(Offer(_FETCH, text, "Get it", lambda: self._start_making({**asked, "download_python": True}), "Not now", kept=False, first=True))
        return True

    def _made(self, done: Future, asked: dict) -> None:
        self._asked_last = {}
        self.refresh()
        if self._instead:
            version, self._instead = self._instead, ""
            self._start_making({**asked, "version": version})
            return
        if self._offer_newer_uv(asked) or self._offer_to_fetch(asked):  # what waits for the environment still does
            return
        then, self._after = self._after, None
        said = "" if done.cancelled() or done.exception() else str(done.result())
        if self._offer_python_it_was_made_for(then):
            return
        if gone := gone_module(modules_not_found([said])) or gone_name(said):
            self._offer_older("The project needs", gone, then)
            return
        if self._offer_library():
            return
        if self._envs.current.python is None or self._envs.current.incomplete:
            return
        if then is not None:
            if self._envs.made:  # else the one from before is still there, and would say the same
                then()
        elif self._envs.project() is None:
            self._worker.submit(self._imports).add_done_callback(lambda done: self.w._post(lambda: self._offer_imports(done.result())))

    def _imports(self) -> tuple[str, ...]:
        """What the code of a project that declares nothing imports."""
        root = self._envs.folder
        listed = (path for path in self.w.core.workspace.files() if path.endswith(".py") and not is_vendored(path))
        files = [self._envs.root / path for path in itertools.islice(listed, _MOST_READ)]
        return imported(map(text_of, files), dict.fromkeys([root, root / "src", *(file.parent for file in files)]))

    def _offer_imports(self, modules: tuple[str, ...]) -> None:
        if modules:
            self.lacks("The project's code imports", modules, lambda: None)
