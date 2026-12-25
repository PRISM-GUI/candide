"""Which kernel a notebook runs in: the project's Python, or one of those installed on this machine."""

from __future__ import annotations

import pathlib
from collections.abc import Iterable

from candide.core.kernelspecs import Kernelspec, fitting, folders, installed
from candide.core.notebook import Notebook
from candide.core.notebook_kernel import HELPER
from candide.core.workspace import project_python

OWN = "The Project's Python"


def kernel_command(root: pathlib.Path) -> list[str]:
    return [str(project_python(root)), "-I", str(HELPER)]


def look(root: pathlib.Path) -> list[Kernelspec]:
    """Reads folders: not on the window's thread."""
    return installed(folders(project_python(root)), root)


def by_label(kernels: Iterable[Kernelspec]) -> dict[str, Kernelspec | None]:
    """As the menu names them; None is the project's Python."""
    labels: dict[str, Kernelspec | None] = {OWN: None}
    for spec in kernels:
        where = " (in this project)" if spec.in_project else ""
        label = f"{spec.title}{where}"
        labels[label if label not in labels else f"{spec.title}, {spec.name}{where}"] = spec
    return labels


def asked_by(book: Notebook, kernels: Iterable[Kernelspec]) -> Kernelspec | None:
    return fitting(kernels, book.kernel_name, book.language)


def write_choice(book: Notebook, spec: Kernelspec | None) -> bool:
    """In the notebook, as Jupyter does; whether that changed it."""
    name, title, language = (spec.name, spec.title, spec.language) if spec else ("python3", "Python 3 (ipykernel)", "python")
    if (book.kernel_name, book.language) == (name, language):
        return False
    book.set_kernel(name, title, language)
    return True


def why_none(language: str, kernels: Iterable[Kernelspec]) -> str:
    """Why nothing runs a notebook in a language that is not Python."""
    said = language[:20].capitalize()
    if any(spec.language == language for spec in kernels):
        return f"The kernel for {said} is in this project: choose it in Notebook > Kernel to run it"
    return f"No Jupyter kernel for {said} is installed on this machine"
