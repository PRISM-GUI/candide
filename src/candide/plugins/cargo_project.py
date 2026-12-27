"""What `cargo metadata` says of a project: its packages, what each builds, their features; and the profiles of its Cargo.toml."""

from __future__ import annotations

import pathlib
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass

LIBRARIES = {"lib", "rlib", "dylib", "cdylib", "staticlib", "proc-macro"}
DEFAULT = "default"
_ROOM = {"bin": "", "example": "examples"}  # of the profile's folder, where cargo puts the program
_BUILT_IN = ("debug", "release")


@dataclass(frozen=True)
class Crate:
    """One thing a package builds: its library, a program, an example or a file of tests."""

    package: str
    kind: str  # "lib", "bin", "example", "test", "bench"
    name: str
    source: pathlib.Path  # its root file
    folder: pathlib.Path  # the package's
    tested: bool
    harness: bool = True  # False: a program of its own says what its tests are

    @property
    def shown(self) -> str:
        return {"lib": f"{self.name} (library)", "example": f"{self.name} (example)", "bench": f"{self.name} (benchmark)"}.get(self.kind, self.name)

    @property
    def flags(self) -> tuple[str, ...]:
        """What chooses it in its package, on cargo's command line."""
        return ("--lib",) if self.kind == "lib" else (f"--{self.kind}", self.name)

    @property
    def runs(self) -> bool:
        return self.kind in _ROOM

    def program(self, folder: pathlib.Path, suffix: str) -> pathlib.Path:
        """Where cargo leaves it, `folder` being the profile's."""
        return folder / _ROOM[self.kind] / f"{self.name}{suffix}"


@dataclass(frozen=True)
class CargoProject:
    root: pathlib.Path  # the workspace's: what cargo and rustc name files from
    target: pathlib.Path  # the folder of what is built
    crates: tuple[Crate, ...] = ()
    features: tuple[tuple[str, str, tuple[str, ...]], ...] = ()  # (package, feature, those it turns on)

    @property
    def packages(self) -> list[str]:
        return sorted({crate.package for crate in self.crates} | {package for package, _name, _on in self.features})


def project_of(metadata: dict) -> CargoProject:
    packages = [package for package in metadata["packages"] if package["id"] in metadata["workspace_members"]]
    return CargoProject(
        pathlib.Path(metadata["workspace_root"]),
        pathlib.Path(metadata["target_directory"]),
        tuple(crate for package in packages for crate in _crates(package)),
        tuple((package["name"], name, tuple(on)) for package in packages for name, on in package["features"].items()),
    )


def _crates(package: dict) -> Iterable[Crate]:
    folder = pathlib.Path(package["manifest_path"]).parent
    for target in package["targets"]:
        kind = "lib" if LIBRARIES & set(target["kind"]) else target["kind"][0]
        if kind != "custom-build":
            yield Crate(package["name"], kind, target["name"], pathlib.Path(target["src_path"]), folder, bool(target.get("test")))


def own_harness(manifest: str) -> set[tuple[str, str]]:
    """The (kind, name) of the tests and benchmarks of a Cargo.toml that say `harness = false`."""
    said = _read(manifest)
    found = [(kind, each) for kind in ("test", "bench") if isinstance(said.get(kind), list) for each in said[kind] if isinstance(each, dict)]
    return {(kind, str(each.get("name"))) for kind, each in found if each.get("harness") is False}


def _read(manifest: str) -> dict:
    try:
        return tomllib.loads(manifest)
    except (tomllib.TOMLDecodeError, RecursionError):
        return {}


def built_for(configuration: str) -> str:
    """The machine that a .cargo/config.toml has the project built for; "" when it says none, or several."""
    said = _read(configuration).get("build")
    target = said.get("target") if isinstance(said, dict) else None
    target = target[0] if isinstance(target, list) and len(target) == 1 else target
    return target.rpartition("/")[2].removesuffix(".json") if isinstance(target, str) else ""


def runs_here(machine: str, system: str, processor: str) -> bool:
    """Whether a program for `machine`, as thumbv6m-none-eabi or x86_64-unknown-linux-musl, runs on this computer."""
    processor = {"arm64": "aarch64", "amd64": "x86_64"}.get(processor.lower(), processor.lower())
    return machine.startswith(f"{processor}-") and system.lower() in machine.split("-")[1:]


def profiles_of(manifest: str) -> list[str]:
    """The folder names of the profiles a Cargo.toml gives: debug and release, then its own."""
    declared = _read(manifest).get("profile", {})
    own = [name for name, said in declared.items() if isinstance(said, dict) and "inherits" in said] if isinstance(declared, dict) else []
    return [*_BUILT_IN, *sorted(set(own) - {*_BUILT_IN, "dev"})]


def profile_flags(folder: str) -> list[str]:
    return {"debug": [], "release": ["--release"]}.get(folder, ["--profile", folder])


def feature_names(project: CargoProject) -> dict[str, tuple[str, str]]:
    """What each feature is called here -> its package and its name: the package is said only where there are several."""
    several = len(project.packages) > 1
    return {f"{package}/{name}" if several else name: (package, name) for package, name, _on in project.features}


def on_by_default(project: CargoProject) -> set[tuple[str, str]]:
    """The features that each package's `default` turns on, itself included."""
    turned_on = {(package, name): on for package, name, on in project.features}
    found: set[tuple[str, str]] = set()
    waiting = [each for each in turned_on if each[1] == DEFAULT]
    while waiting:
        package, name = each = waiting.pop()
        if each in turned_on and each not in found:
            found.add(each)
            waiting += [(package, other) for other in turned_on[each]]
    return found


def feature_flags(project: CargoProject, chosen: Iterable[str], defaults: bool, package: str = "") -> list[str]:
    """`package`: the only one that is built, "" for all."""
    names = feature_names(project)
    wanted = [names[name] for name in chosen if name in names and package in ("", names[name][0])]
    said = ",".join(f"{owner}/{name}" for owner, name in sorted(wanted))
    return [*([] if defaults else ["--no-default-features"]), *(["--features", said] if said else [])]
