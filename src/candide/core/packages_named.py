"""The package to install for a module that a project's tests did not find. The name of a module does not tell: one of that name
may be anybody's. So it is only one that the project names itself: in an extra, a group, a requirements file, or the
`pip install` lines of its CI; or one of a few that everybody knows. And none of a project that uses another index than PyPI, where the same name may be anybody's:
which of its packages come from which is not to be guessed."""

from __future__ import annotations

import itertools
import os
import pathlib
import re
import shlex
import tomllib
from collections.abc import Collection, Container, Iterable, Iterator

from candide.core import poetry
from candide.core.files import read_regular
from candide.core.python_env import PythonProject, pyproject_of
from candide.core.python_needs import included
from candide.core.python_packages import canonical, name_in, needs_named, requirement

NO_MODULE = "ModuleNotFoundError"
_NO_FIXTURE = re.compile(r"fixture '(\w{1,40})' not found")
# The plugin of pytest that gives a fixture no test finds without it.
PLUGINS = {
    "mocker": "pytest_mock", "httpx_mock": "pytest_httpx", "requests_mock": "requests_mock", "benchmark": "pytest_benchmark", "httpserver": "pytest_httpserver",
    "qtbot": "pytest_qt", "data_regression": "pytest_regressions", "aiohttp_client": "pytest_aiohttp", "respx_mock": "respx", "freezer": "pytest_freezer",
}
_RPM_SHIM = "Failed to import system RPM module"  # the `rpm` of PyPI, which only leads to that of the system
_NOT_FOUND = re.compile(r"No module named '([^'\n]{1,200})'")
_NOT_RUN = re.compile(r"^\S[^\n]*: No module named ([A-Za-z_]\w{0,99})$")
_MESON_LACKS = re.compile(r"ERROR: \S+ is missing modules: ([\w., ]{1,500})")
_INSTALLS = re.compile(r"\bpip3?[ \t]+install[ \t]+(?P<words>[^\n]{1,2000})")
_ENDS = re.compile(r"\s(?:&&|\|\|?|;|#)\s|;\s")  # what follows is another command
_OF_THE_SHELL = re.compile(r"[;&|$`(){}\\]")
_IS_A_FILE = re.compile(r"\.(?:txt|in|toml|cfg|py|whl|zip|gz|lock|ya?ml)$", re.IGNORECASE)
_A_FOLDER = ("-f", "--find-links")
_HARMLESS = ("--no-index", "--upgrade", "-U", "--force-reinstall", "--no-deps", "--pre", "--quiet", "-q", "--verbose", "-v", "--user", "--no-cache-dir", "--break-system-packages", "--system")
_ANOTHER_INDEX = re.compile(r"index[-_]?url|--(?:default-|no-)?index\b|find[-_]links|\b(?:PIP|UV)_\w*INDEX|\bpip3?[ \t]+config\b|\bpip\.(?:conf|ini)\b", re.IGNORECASE)
_LINKS = re.compile(r"dependency[-_]links|easy_install|find[-_]links|index[-_]url", re.IGNORECASE)  # of a setup.py or a setup.cfg
_PYPI = ("https://pypi.org/simple", "https://pypi.python.org/simple")
_SHORT_FOR_IT = re.compile(r"(?<!\S)[\"']?-[A-Za-z]*[if]")  # of "pip install"
_CI = (".github/workflows/*.yml", ".github/workflows/*.yaml", ".gitlab-ci.yml")
_REQUIREMENTS = ("*requirements*.txt", "*requirements*.in", "requirements/*", "test/requirements*.txt", "tests/requirements*.txt", "constraints*.txt")
_MOST_FILES, _MOST_BYTES, _MOST_COMMANDS = 50, 500_000, 200  # read while the window waits
_MOST_TOGETHER = 15  # of an extra: a longer one brings much that is not needed
_CALLED = {  # those whose package has another name
    "attr": "attrs", "Bio": "biopython", "bs4": "beautifulsoup4", "Crypto": "pycryptodome", "cv2": "opencv-python", "dateutil": "python-dateutil",
    "docx": "python-docx", "dotenv": "python-dotenv", "elftools": "pyelftools", "fitz": "pymupdf", "fontTools": "fonttools", "git": "gitpython",
    "jose": "python-jose", "jwt": "pyjwt", "magic": "python-magic", "markdown_it": "markdown-it-py", "OpenGL": "pyopengl", "OpenSSL": "pyopenssl",
    "paho": "paho-mqtt", "PIL": "pillow", "pkg_resources": "setuptools", "pptx": "python-pptx", "psycopg2": "psycopg2-binary",
    "pyaudioop": "audioop-lts",  # what pydub asks for last: Python 3.13 has audioop no more
    "pywt": "pywavelets",
    "serial": "pyserial", "skimage": "scikit-image", "sklearn": "scikit-learn", "socks": "pysocks", "usb": "pyusb", "yaml": "pyyaml", "zmq": "pyzmq",
}
# Offered to a project that names them nowhere, as notebooks and scripts do: by the name of the package, each looked at on PyPI.
_WELL_KNOWN = frozenset(
    """aiohttp altair appdirs astropy astroquery attrs audioop-lts beautifulsoup4 biopython blosc2 bokeh boto3 botocore cartopy cattrs cdflib certifi cffi click
    cloudpickle cryptography cvxpy cycler cyclopts cython dask ddt defusedxml diskcache django duckdb emcee fastapi flask fonttools fsspec geopandas
    gmpy2 gmsh h5netcdf h5py httpx humanize hypothesis igraph imageio ipykernel ipython ipywidgets jax jinja2 joblib jsonpickle jsonschema keras
    keyring lightgbm llvmlite lmfit lxml markdown markdown-it-py matplotlib mpi4py mpmath msgpack msgspec nbformat netcdf4 networkx nibabel nltk numba
    numcodecs numexpr numpy openai opencv-python openpyxl orjson packaging paho-mqtt pandas paramiko patsy pillow pint platformdirs playwright plotly
    polars prettytable psutil psycopg2-binary pyarrow pyparsing pybind11 pycdfpp pycryptodome pydantic pydot pyelftools pygame pygments pymongo pymupdf pyopengl
    pypdf pypdfium2 pyqt5 pyqt6 pyqtgraph pyserial pyside2 pyside6 pysocks pytest pytest-cov pytest-mock python-dateutil python-docx pytz pyusb
    pyvista pywavelets pyyaml pyzmq qtpy redis regex reportlab requests rich s3fs scikit-image scikit-learn scipy seaborn selenium setuptools shapely
    simpy sounddevice soundfile spacepy speasy spiceypy sqlalchemy starlette statsmodels structlog sunpy sympy tables tabulate tensorflow termcolor
    tifffile toml torch tornado tqdm transformers trimesh typer typing-extensions uncertainties urllib3 uvicorn vispy vtk watchdog websockets werkzeug
    xarray xgboost xlrd xlsxwriter xmltodict zarr zstandard""".split()
)


_COLLECTION = "galaxy.yml"  # of an Ansible collection, at its top


def not_run_by_python(line: str) -> tuple[str, ...]:
    """What `python -m` did not find, which it says in other words than an import."""
    return tuple(_NOT_RUN.findall(line))


def modules_not_found(outputs: Iterable[str], built: Container[str] = ()) -> tuple[str, ...]:
    """The modules whose absence made a test fail, from what each said. A part of a module that is there counts only when it
    is one the project has to build, one of `built`."""
    names = itertools.chain.from_iterable(map(_lacking_in, outputs))
    return tuple(dict.fromkeys(name for name in names if name.isidentifier() or name in built))


def _lacking_in(output: str) -> Iterator[str]:
    yield from _NOT_FOUND.findall(output)
    yield from (PLUGINS[name] for name in _NO_FIXTURE.findall(output) if name in PLUGINS)
    if _RPM_SHIM in output:
        yield "rpm"
    for modules in _MESON_LACKS.findall(output):
        yield from filter(None, re.split(r"[, ]+", modules))


def packages_for(root: pathlib.Path, folder: pathlib.Path, project: PythonProject, modules: Iterable[str]) -> dict[str, str]:
    """What to install for each of `modules`, with the versions the project asks for; without those it names nowhere, but for
    the well-known. `folder`: where the Python project is, `root` or below it."""
    ci = _ci_of_pypi(root, folder, project)
    if ci is None:
        return {}
    wanted = {canonical(_CALLED.get(module, module)): module for module in modules}
    needs = _needs(folder, project, ci)
    elsewhere = _from_elsewhere(root, folder, project, needs)
    found: dict[str, str] = {}
    for need in needs:
        name = name_in(need)
        module = wanted.get(name)
        if module is not None and module not in found and name not in elsewhere and (asked := _plain(need)):
            found[module] = asked
    installs = canonical(" ".join(line["words"] for text in ci for line in _INSTALLS.finditer(text)))  # as something else: a folder, a file
    for name in _WELL_KNOWN.intersection(wanted).difference(elsewhere):
        if name in installs:
            continue
        if not any((folder / there).exists() for there in (wanted[name], f"{wanted[name]}.py")):  # its own module, not found from there
            found.setdefault(wanted[name], name)
    if "ansible" in wanted and (folder / _COLLECTION).is_file():  # what runs any collection, though few name it
        found.setdefault(wanted["ansible"], "ansible-core")
    return {module: found[module] for module in wanted.values() if module in found}


def with_its_extra(root: pathlib.Path, folder: pathlib.Path, project: PythonProject, packages: Collection[str]) -> tuple[str, tuple[str, ...]]:
    """The extra or group that names all of `packages`, and them with the rest of it: what needs one of them soon needs the others. The
    name is "" when there is none, or one too long to be asked for whole. In a folder whose files name no package, they come with what
    its CI installs beside them."""
    needs = needs_named(folder, project)
    ci = _ci_of_pypi(root, folder, project)
    elsewhere = _from_elsewhere(root, folder, project, _needs(folder, project, ci)) if ci is not None else set()
    for extra in (*project.extras, *project.groups):
        asked = [need for place, need in needs if place == extra]
        own = tuple(plain for need in asked if name_in(need) not in elsewhere and (plain := _plain(need)) and (";" not in need or plain in packages))
        if ci is not None and set(packages) <= set(own) and len(own) <= _MOST_TOGETHER:
            return extra, own
    beside = _beside(packages, ci, elsewhere) if ci and not needs else ()
    return "", beside or tuple(packages)


def _beside(packages: Collection[str], ci: list[str], elsewhere: Container[str]) -> tuple[str, ...]:
    """The most that one `pip install` with all of `packages` installs, when all of it are packages of PyPI."""
    found: tuple[str, ...] = ()
    for command in itertools.chain.from_iterable(map(_commands, ci)):
        asked = _all_packages_in(command)
        own = tuple(dict.fromkeys(map(_plain, asked)))
        if set(packages) <= set(own) and all(own) and len(own) <= _MOST_TOGETHER and not any(name_in(need) in elsewhere for need in asked):
            found = max(found, own, key=len)
    return found


def builders_with(root: pathlib.Path, folder: pathlib.Path, project: PythonProject, lacking: tuple[str, ...], name: str) -> tuple[str, ...]:
    """What to install so that Meson or CMake finds the program `name`: all that builds the project and its environment is `lacking`,
    when one of these brings it, going by their names. () otherwise."""
    wanted = canonical(name)
    brings = [each for each in map(name_in, lacking) if each == wanted or each.startswith(f"{wanted}-")]
    asked, ci = tuple(map(_plain, lacking)), _ci_of_pypi(root, folder, project)
    if not brings or not all(asked) or ci is None:
        return ()
    elsewhere = _from_elsewhere(root, folder, project, [*_needs(folder, project, ci), *project.builders])
    return () if elsewhere.intersection(map(name_in, lacking)) else asked


def _needs(folder: pathlib.Path, project: PythonProject, ci: list[str]) -> list[str]:
    """Each line of the project's files and of its CI that names a package."""
    return [*(need for _place, need in needs_named(folder, project)), *itertools.chain.from_iterable(map(_installed_by, ci))]


def _from_elsewhere(root: pathlib.Path, folder: pathlib.Path, project: PythonProject, needs: list[str]) -> set[str]:
    """The packages that PyPI may have under the same name, and that are not the project's."""
    return {name_in(need) for need in needs if "@" in need}.union([canonical(project.name)], *map(_sources, _places(root, folder)))


def _places(root: pathlib.Path, folder: pathlib.Path) -> list[pathlib.Path]:
    return [folder, *(each for each in folder.parents if each.is_relative_to(root))]  # uv reads its settings in those above too


def of_pypi(root: pathlib.Path, folder: pathlib.Path, project: PythonProject, needs: Iterable[str]) -> tuple[str, ...]:
    """Those of `needs` that are PyPI's, or name their address: none when the project asks another index, or may."""
    if _ci_of_pypi(root, folder, project) is None:
        return ()
    elsewhere = set[str]().union(*map(_sources, _places(root, folder)))
    return tuple(need for need in needs if name_in(need) not in elsewhere)


def _ci_of_pypi(root: pathlib.Path, folder: pathlib.Path, project: PythonProject) -> list[str] | None:
    """The files of the project's CI; None when its packages may come from another index than PyPI."""
    places = _places(root, folder)
    ci, others = _texts(root, _CI), _all_requirements(root, places)
    if ci is None or others is None or any(map(_has_its_own_index, places)) or sum(len(_INSTALLS.findall(text)) for text in ci) > _MOST_COMMANDS:
        return None
    texts = [*(_without_own_wheel(text, project.name) for text in ci), *others]
    return None if _uses_another_index(texts) else ci


def _installs_own_wheel(command: str, name: str) -> bool:
    """The project's own package, just built, from the folder it is in: no index is asked, and nothing else is named."""
    said = _words(command)
    folders = {at + 1 for at, word in enumerate(said) if word in _A_FOLDER}
    left = [word for at, word in enumerate(said) if at not in folders and word not in (*_A_FOLDER, *_HARMLESS)]
    plain = not any("://" in said[at] for at in folders if at < len(said))
    return bool(name) and plain and "--no-index" in said and list(map(canonical, left)) == [canonical(name)]


def _without_own_wheel(text: str, name: str) -> str:
    def left(line: re.Match) -> str:
        return line["words"].removeprefix(command) if _installs_own_wheel(command := _command_in(line), name) else line[0]

    return _INSTALLS.sub(left, text)


def _uses_another_index(texts: Iterable[str]) -> bool:
    return any(_ANOTHER_INDEX.search(text) or any(map(_SHORT_FOR_IT.search, _commands(text))) or re.search(r"^\s*-[if]", text, re.MULTILINE) for text in texts)


def _has_its_own_index(folder: pathlib.Path) -> bool:
    """As uv, Poetry, PDM, Pipenv and setuptools have it; or what is not read might say so."""
    said = pyproject_of(folder)
    tools = _table(said, "tool")
    uv = _table(tools, "uv")
    asked = (uv.get("index"), uv.get("index-url"), uv.get("extra-index-url"), uv.get("find-links"), _table(uv, "pip"), _table(tools, "poetry").get("source"), _table(tools, "pdm").get("source"))
    unread = os.path.lexists(folder / "pyproject.toml") and not said
    return any(asked) or unread or os.path.lexists(folder / "uv.toml") or _old_files_do(folder)


def _old_files_do(folder: pathlib.Path) -> bool:
    said, pipfile = _texts(folder, ("setup.py", "setup.cfg")), _texts(folder, ("Pipfile",))
    return said is None or pipfile is None or any(map(_LINKS.search, said)) or not all(map(_pipfile_asks_pypi, pipfile))


def _pipfile_asks_pypi(text: str) -> bool:
    """Not when it is not understood."""
    try:
        servers = tomllib.loads(text).get("source", [])
        return all(str(server["url"]).rstrip("/") in _PYPI for server in servers)
    except (ValueError, TypeError, KeyError, RecursionError):
        return False


def _sources(folder: pathlib.Path) -> set[str]:
    said = pyproject_of(folder)
    return set(map(canonical, (*_table(_table(_table(said, "tool"), "uv"), "sources"), *poetry.from_elsewhere(said))))


def _table(said: dict, name: str) -> dict:
    found = said.get(name)
    return found if isinstance(found, dict) else {}


def _all_requirements(root: pathlib.Path, places: list[pathlib.Path]) -> list[str] | None:
    """The requirements files of these folders and what they include; None when one is not read: it is elsewhere, on the web, or missing."""
    waiting = list(dict.fromkeys(file for place in places for pattern in _REQUIREMENTS for file in sorted(place.glob(pattern)) if not file.is_dir()))
    known, texts = set(waiting), []
    while waiting:
        file = waiting.pop()
        said = _read_all([file]) if len(texts) < _MOST_FILES and file.is_relative_to(root) else None
        if said is None:
            return None
        texts += said
        there = {pathlib.Path(os.path.normpath(file.parent / name)) for name in included(said[0])} - known
        known |= there
        waiting += there
    return texts


def _texts(root: pathlib.Path, patterns: tuple[str, ...]) -> list[str] | None:
    return _read_all([file for pattern in patterns for file in sorted(root.glob(pattern)) if not file.is_dir()])


def _read_all(files: list[pathlib.Path]) -> list[str] | None:
    """None when one of them is not read: what it says of another index is not known."""
    if len(files) > _MOST_FILES:
        return None
    try:
        texts = [read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace") for file in files]
    except OSError:
        return None
    return [re.sub(r"\\\r?\n", " ", text) for text in texts]


def _plain(need: str) -> str:
    """With what pip alone reads left out: a comment, a marker, hashes."""
    try:
        return requirement(re.split(r"\s#|;|\s--", need)[0])
    except ValueError:
        return ""


def _commands(text: str) -> list[str]:
    """What each "pip install" of `text` is given."""
    return [_command_in(line) for line in _INSTALLS.finditer(text)]


def _command_in(line: re.Match) -> str:
    return _ENDS.split(line["words"])[0]


def _installed_by(text: str) -> Iterator[str]:
    return itertools.chain.from_iterable(map(_packages_in, _commands(text)))


def _packages_in(words: str) -> list[str]:
    """The word after an option that is not known may be what this one takes: `--group release` names no package."""
    return [word for before, word in itertools.pairwise(["", *_words(words)]) if not word.startswith("-") and (before in _HARMLESS or not before.startswith("-") or "=" in before)]


def _all_packages_in(command: str) -> list[str]:
    """None when a word of it may be anything else, as what an option takes: a package of PyPI may be named "requirements.txt" too."""
    named = [word for word in _words(command) if word not in _HARMLESS]
    doubtful = _OF_THE_SHELL.search(command) or any(word.startswith("-") or _IS_A_FILE.search(word) for word in named)
    return [] if doubtful else named


def _words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:  # a quote that the shell closes on another line
        return command.split()
