import pathlib

import pytest

from candide.plugins.cargo_project import built_for, feature_flags, feature_names, on_by_default, profile_flags, profiles_of, project_of, runs_here


def _package(name, features, *targets):
    return {"id": name, "name": name, "manifest_path": f"/w/{name}/Cargo.toml", "features": features, "targets": [
        {"kind": [kind], "name": target, "src_path": f"/w/{name}/{target}.rs", "test": kind != "example"} for kind, target in targets]}


def _project(*packages):
    return project_of({"packages": [*packages, _package("elsewhere", {}, ("lib", "x"))], "workspace_root": "/w", "target_directory": "/w/target",
                       "workspace_members": [package["id"] for package in packages]})


ONE = _package("one", {"default": ["fast"], "fast": ["dep:x", "faster"], "faster": [], "slow": []},
               ("cdylib", "one"), ("bin", "one"), ("example", "hello"), ("test", "it"), ("custom-build", "build"))


def test_what_a_package_builds():
    crates = {crate.shown: crate for crate in _project(ONE).crates}
    assert list(crates) == ["one (library)", "one", "hello (example)", "it"]
    assert [crate.flags for crate in crates.values()] == [("--lib",), ("--bin", "one"), ("--example", "hello"), ("--test", "it")]
    folder = pathlib.Path("/w/target/debug")
    assert crates["one"].program(folder, "") == folder / "one" and crates["hello (example)"].program(folder, ".exe") == folder / "examples" / "hello.exe"


def test_the_features_of_one_package_and_of_several():
    alone, several = _project(ONE), _project(ONE, _package("two", {"slow": []}))
    assert list(feature_names(alone)) == ["default", "fast", "faster", "slow"]
    assert {"one/slow", "two/slow"} <= set(feature_names(several))
    assert on_by_default(alone) == {("one", "default"), ("one", "fast"), ("one", "faster")}
    assert feature_flags(alone, [], True) == []
    assert feature_flags(alone, ["slow", "gone"], False) == ["--no-default-features", "--features", "one/slow"]
    assert feature_flags(several, ["one/slow", "two/slow"], True, "two") == ["--features", "two/slow"]


def test_the_profiles():
    assert profiles_of('[profile.dev]\nopt-level = 1\n[profile.release-lto]\ninherits = "release"\n[profile.bench]\n') == ["debug", "release", "release-lto"]
    assert profiles_of("not toml [") == profiles_of("profile = 3") == ["debug", "release"]
    assert [profile_flags(name) for name in ("debug", "release", "lto")] == [[], ["--release"], ["--profile", "lto"]]


@pytest.mark.parametrize(("said", "machine"), [
    ('[build]\ntarget = "thumbv6m-none-eabi"', "thumbv6m-none-eabi"), ('[build]\ntarget = ["riscv32imc-esp-espidf"]', "riscv32imc-esp-espidf"),
    ('[build]\ntarget = "targets/avr-atmega328p.json"', "avr-atmega328p"), ('[build]\ntarget = ["a-b-c", "d-e-f"]', ""), ("[build]\njobs = 2", ""), ("build = 3", ""),
    ("not toml [", ""), ("[build]\ntarget = 3", ""),
])  # fmt: skip
def test_the_machine_a_project_is_built_for(said, machine):
    assert built_for(said) == machine


@pytest.mark.parametrize(("machine", "system", "processor", "here"), [
    ("x86_64-unknown-linux-musl", "Linux", "x86_64", True), ("aarch64-apple-darwin", "Darwin", "arm64", True), ("x86_64-pc-windows-msvc", "Windows", "AMD64", True),
    ("x86_64-pc-windows-gnu", "Linux", "x86_64", False), ("x86_64-unknown-none", "Linux", "x86_64", False), ("thumbv6m-none-eabi", "Linux", "x86_64", False),
    ("wasm32-wasip1", "Linux", "x86_64", False), ("aarch64-unknown-linux-gnu", "Linux", "x86_64", False),
])  # fmt: skip
def test_what_runs_on_this_computer(machine, system, processor, here):
    assert runs_here(machine, system, processor) is here
