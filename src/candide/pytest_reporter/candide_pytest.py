"""Loaded into the project's own pytest (`-p candide_pytest`): writes each test found and each
result, one JSON object a line, to the file CANDIDE_PYTEST_REPORT names.

Runs in the project's Python, whatever it has: only the standard library and pytest here.
"""

import importlib
import importlib.util
import json
import os
import re
import sys
import types

import pytest

REPORT = "CANDIDE_PYTEST_REPORT"
PLACE = "CANDIDE_PYTEST_PLACE"  # which of the folders this pytest runs, when several run one after another
ONE_PROCESS = "CANDIDE_PYTEST_ONE_PROCESS"  # a debugger follows this process only
REPEAT = "CANDIDE_PYTEST_REPEAT"  # as many times at most, until a test fails
BUILT = "CANDIDE_BUILT"  # what the build makes: before the sources of the same package, in the folder pytest runs in
DJANGO_SETTINGS = "DJANGO_SETTINGS_MODULE"  # set by Candide when the project is a Django one
_MAX_MESSAGE = 2000
_COLOURS = re.compile(r"\x1b\[[0-9;]*m")
_MAX_GALAXY = 100000
_OF_GALAXY = re.compile(r"""^(namespace|name):[ \t]*["']?([a-z_][a-z0-9_]*)["']?[ \t]*(?:#.*)?$""", re.M)
_PLACES = (
    re.compile(r"^(\S.*?):(\d+): in ", re.M),
    re.compile(r'^(?:E\s+)?\s*File "(.+?)", line (\d+)', re.M),
)


def _import_what_is_built():
    built = [folder for folder in os.environ.get(BUILT, "").split(os.pathsep) if folder]
    sys.path[:] = [*built, *(folder for folder in sys.path if folder not in built)]


_import_what_is_built()


def pytest_load_initial_conftests(early_config, args):
    _stand_in_for_its_collection(str(getattr(early_config, "rootpath", None) or early_config.rootdir))
    # The tests repeat in this process too: xdist shares them out once.
    if (os.environ.get(ONE_PROCESS) or os.environ.get(REPEAT)) and early_config.pluginmanager.hasplugin("xdist"):
        args.append("-n0")


def _stand_in_for_its_collection(root):
    """The code of an Ansible collection imports itself as ansible_collections.NAMESPACE.NAME, the folders it lies in once it is
    installed: here the project stands for the last one. Not with pytest-ansible, which does it its own way."""
    named = _collection_at(root)
    if named is None or _is_there("pytest_ansible") or _is_there(named):
        return
    parent = None
    for name in ("ansible_collections", named.rpartition(".")[0], named):
        module = _imported(name) if name != named else None
        if module is None:
            module = types.ModuleType(name)
            module.__path__ = [root] if name == named else _installed(name)
            sys.modules[name] = module
        if parent is not None:
            setattr(parent, name.rpartition(".")[2], module)
        parent = module


def _collection_at(root):
    try:
        with open(os.path.join(root, "galaxy.yml"), encoding="utf-8", errors="replace") as file:
            text = file.read(_MAX_GALAXY)
    except OSError:
        return None
    said = dict(reversed(_OF_GALAXY.findall(text)))
    return "ansible_collections.{namespace}.{name}".format(**said) if len(said) == 2 else None


def _installed(name):
    """The folders where Ansible keeps the other collections, or those of one namespace."""
    kept = os.environ.get("ANSIBLE_COLLECTIONS_PATH") or os.pathsep.join(["~/.ansible/collections", "/usr/share/ansible/collections"])
    folders = (os.path.join(os.path.expanduser(each), *name.split(".")) for each in kept.split(os.pathsep) if each)
    return [folder for folder in folders if os.path.isdir(folder)]


def _is_there(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _imported(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def pytest_configure(config):
    _import_what_is_built()  # a conftest.py beside the package put its folder first
    path = os.environ.get(REPORT)
    # An xdist worker says nothing: the process that started it hears every result.
    if path and not hasattr(config, "workerinput"):
        reporter = _Reporter(config, path)
        config.pluginmanager.register(reporter, "candide-reporter")
        if os.environ.get(REPEAT) and not config.option.collectonly:
            config.pluginmanager.register(_Repeater(int(os.environ[REPEAT])), "candide-repeater")
        if _lacks_django(config):
            reporter.note(kind="lacks", package="pytest-django")


def _lacks_django(config):
    """Django's tests are run by pytest-django: this says when the project has Django and not that."""
    if not os.environ.get(DJANGO_SETTINGS) or config.pluginmanager.hasplugin("django"):
        return False
    return importlib.util.find_spec("django") is not None


class _Repeater:
    """Runs the tests again and again, each time as pytest does: what the fixtures made is taken down in between."""

    def __init__(self, times):
        self._times = times
        self._inside = False

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtestloop(self, session):
        if self._inside:
            return None  # pytest's own
        self._inside = True
        for _ in range(self._times):
            session.config.hook.pytest_runtestloop(session=session)
            if session.testsfailed:
                break
        return True


class _Reporter:
    def __init__(self, config, path):
        self._root = str(getattr(config, "rootpath", None) or config.rootdir)  # pytest 6.0 has only the second, and later ones may be told to leave it out
        self._started_in = str(config.invocation_params.dir)
        self._file = open(path, "a", encoding="utf-8")
        self._tests = {}  # the running tests' phases so far

    def pytest_collection_finish(self, session):
        self._write(kind="found", tests=[[item.nodeid, *self._line(item.location)] for item in session.items])

    def pytest_collectreport(self, report):
        if report.failed:
            message, places = self._failure(report.longrepr)
            self._write(kind="broken", id=report.nodeid, message=message, places=places)

    def pytest_runtest_logreport(self, report):
        if report.outcome == "rerun":  # pytest-rerunfailures: the test starts again
            self._tests.pop(report.nodeid, None)
            return
        test = self._tests.setdefault(report.nodeid, {"result": "", "seconds": 0.0, "message": "", "places": []})
        if not hasattr(report, "context"):  # a subtest's time is in its test's
            test["seconds"] += getattr(report, "duration", 0.0)
        result = _result(report)
        if result and test["result"] not in ("FAIL", "ERROR"):
            test["result"] = result
            if report.longrepr:
                test["message"], test["places"] = self._failure(report.longrepr)
        # Any other phase than these is a crashed worker's: nothing comes after it.
        if report.when not in ("setup", "call"):
            self._tests.pop(report.nodeid)
            if test["result"]:
                path, line = self._line(report.location)
                self._write(kind="result", id=report.nodeid, path=path, line=line, **test)

    def pytest_sessionfinish(self, session):
        self._write(kind="end", stopped=bool(session.shouldstop or session.shouldfail), place=os.environ.get(PLACE, ""))
        self._file.close()

    def _line(self, location):
        path, line = location[0], location[1]
        return os.path.normpath(os.path.join(self._root, path)), line or 0

    def _failure(self, longrepr):
        """What went wrong, and the lines it went through, the innermost last."""
        if isinstance(longrepr, tuple):  # a skip: its file, line and reason
            return str(longrepr[-1])[:_MAX_MESSAGE], []
        crash = getattr(longrepr, "reprcrash", None)
        if crash is None:
            return self._from_text(_COLOURS.sub("", str(longrepr)))
        entries = getattr(getattr(longrepr, "reprtraceback", None), "reprentries", ())
        spots = [entry.reprfileloc for entry in entries if getattr(entry, "reprfileloc", None)]
        places = [self._place(spot.path, spot.lineno) for spot in [*spots, crash]]
        return "\n".join([str(crash.message), *_modules_behind(longrepr)])[:_MAX_MESSAGE], places

    def _from_text(self, text):
        errors = [line[1:].strip() for line in text.splitlines() if line.startswith("E ")]
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        message = "\n".join(errors) if errors else "\n".join(lines[-1:])
        found = sorted(match for pattern in _PLACES for match in _matches(pattern, text))
        return message[:_MAX_MESSAGE], [self._place(path, line) for _at, path, line in found]

    def _place(self, path, line):
        return [os.path.normpath(os.path.join(self._started_in, str(path))), max(int(line) - 1, 0)]

    def _write(self, **record):
        self._file.write(json.dumps(record) + "\n")
        self._file.flush()

    def note(self, **record):
        """One record that is not about a test: what the project lacks, say."""
        self._write(**record)


def _modules_behind(longrepr):
    """The modules not found that the project's own words stand for: `raise RuntimeError("install the extra") from error`."""
    chain = getattr(longrepr, "chain", ())
    said = [str(crash.message) for _entries, crash, then in chain[:-1] if crash is not None and "direct cause" in str(then)]
    return [each for each in said if "No module named" in each]


def _matches(pattern, text):
    return [(match.start(), match.group(1), match.group(2)) for match in pattern.finditer(text)]


def _result(report):
    """A phase's word in the test's result, as Meson names results; "" when it says nothing."""
    expected = hasattr(report, "wasxfail")
    if report.failed:
        return "FAIL" if report.when == "call" or report.when not in ("setup", "teardown") else "ERROR"
    if report.skipped:
        return "EXPECTEDFAIL" if expected else "SKIP"
    # simplify: a test marked xfail that passes is a pass, as pytest counts it unless strict.
    return "OK" if report.when == "call" else ""
