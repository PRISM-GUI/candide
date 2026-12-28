"""A Python file that is a web application: run as any other it ends at once, or only says how to use it. What serves it, by the framework's own
command for a developer. Read, never run."""

from __future__ import annotations

import ast
import pathlib
import re
import warnings
from typing import NamedTuple

from candide.core.django_project import settings_of
from candide.core.files import project_text
from candide.core.run_as_module import name_and_folder

_FLASK, _ASGI = {"Flask"}, {"FastAPI", "Starlette"}
# Without the first it asks for a mail address when it runs for the first time, and opens the browser before the user says so.
_ONLY_HERE = ("--server.headless", "true", "--server.address", "localhost")
_FACTORY = "create_app"  # by convention, of Flask too: https://flask.palletsprojects.com/patterns/appfactories/
_FLASK_APP = re.compile(r"^FLASK_APP\s*=\s*[\"']?([^\s\"':]+)", re.MULTILINE)


class WebApp(NamedTuple):
    module: str  # that Python runs; "" for the file itself
    words: tuple[str, ...]  # after it
    watching: tuple[str, ...]  # to load again what changes
    alone: tuple[str, ...]  # in one process, for a debugger

    def after_python(self, path: str) -> list[str]:
        return [*(["-m", self.module] if self.module else [path]), *self.words, *self.watching]


def web_app(root: pathlib.Path, path: str) -> WebApp | None:
    """None for a file that runs by itself."""
    text = project_text(root, {}, path) or ""
    file = pathlib.PurePosixPath(path)
    if file.name == "manage.py":
        return WebApp("", ("runserver",), (), ("--noreload",)) if settings_of(text) else None
    if file.suffix != ".py" or (body := _statements(text)) is None:
        return None
    if _is_streamlits(body):
        return WebApp("streamlit", ("run", path, *_ONLY_HERE), ("--server.runOnSave", "true"), ())
    if (said := _application(body)) is None:
        return None
    name, made_by = said
    if made_by in _FLASK or (made_by == _FACTORY and _is_flasks(root, file)):
        return WebApp("flask", ("--app", f"{path}:{name}", "run"), ("--debug",), ("--no-reload",))
    module = name_and_folder(root, file)
    if made_by in _ASGI and module is not None:
        return WebApp("uvicorn", ("--app-dir", str(module.folder), f"{module.name}:{name}"), ("--reload",), ())
    return None


def _is_flasks(root: pathlib.Path, file: pathlib.PurePosixPath) -> bool:
    said = _FLASK_APP.search(project_text(root, {}, ".flaskenv") or "")
    return said is not None and said[1].removesuffix(".py") in (file.as_posix().removesuffix(".py"), file.stem)


def _statements(text: str) -> list[ast.stmt] | None:
    try:
        with warnings.catch_warnings(action="ignore"):
            return ast.parse(text).body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _is_streamlits(body: list[ast.stmt]) -> bool:
    """Its lines make a page with streamlit: they are not only functions that another file calls."""
    names = {name for node in body for name in _names_of_streamlit(node)}
    lines = [node for node in body if not isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    return bool(names) and any(_is_main(node) or any(isinstance(each, ast.Name) and each.id in names for each in ast.walk(node)) for node in lines)


def _names_of_streamlit(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.Import):
        return [each.asname or each.name for each in node.names if each.name == "streamlit"]
    return [each.asname or each.name for each in node.names] if isinstance(node, ast.ImportFrom) and node.module == "streamlit" and not node.level else []


def _application(body: list[ast.stmt]) -> tuple[str, str] | None:
    """Its name in the file, and what made it; None when there is none, or when the file starts it itself."""
    if any(map(_starts_something, body)):
        return None
    return next((made for node in body if (made := _made(node)) is not None), None)


def _is_main(node: ast.stmt) -> bool:
    return isinstance(node, ast.If) and any(isinstance(each, ast.Name) and each.id == "__name__" for each in ast.walk(node.test))


def _starts_something(node: ast.stmt) -> bool:
    return _is_main(node) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and _called(node.value) == "run"


def _made(node: ast.stmt) -> tuple[str, str] | None:
    target = node.targets[0] if isinstance(node, ast.Assign) else node.target if isinstance(node, ast.AnnAssign) else None
    if not isinstance(target, ast.Name) or not isinstance(node.value, ast.Call):
        return None
    made_by = _called(node.value)
    return (target.id, made_by) if made_by in {*_FLASK, *_ASGI, _FACTORY} else None


def _called(call: ast.Call) -> str:
    return call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id if isinstance(call.func, ast.Name) else ""
