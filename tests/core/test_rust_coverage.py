import pytest

from candide.core import rust_coverage, setup
from candide.core.rust_coverage import counter


@pytest.fixture
def there(monkeypatch):
    programs = {}
    for name in ("LLVM_COV", "LLVM_PROFDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(rust_coverage, "find", lambda name, **_how: programs.get(name))
    monkeypatch.setattr(rust_coverage.shutil, "which", programs.get)
    return programs


def test_what_is_missing_to_count_the_lines(there, tmp_path):
    by_rustup, by_the_system = tmp_path / "toolchains/stable", tmp_path / "usr"
    assert counter(str(by_rustup)).lacks == rust_coverage.PROGRAM
    there["cargo-llvm-cov"] = "/bin/cargo-llvm-cov"
    assert counter(str(by_rustup)).lacks == counter(str(by_the_system)).lacks == rust_coverage.TOOLS
    there |= {"llvm-cov": "/bin/llvm-cov", "llvm-profdata": "/bin/llvm-profdata"}
    assert counter(str(by_rustup)).lacks == rust_coverage.TOOLS  # its LLVM may be another than the system's
    assert counter(str(by_the_system)).env == {"LLVM_COV": "/bin/llvm-cov", "LLVM_PROFDATA": "/bin/llvm-profdata"}
    (by_rustup / "lib/rustlib/x/bin").mkdir(parents=True)
    (by_rustup / "lib/rustlib/x/bin/llvm-cov").touch()
    assert counter(str(by_rustup)) == rust_coverage.Counter("/bin/cargo-llvm-cov")


def test_it_is_offered_in_a_rust_project(there, tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "_output", lambda *_args, **_how: str(tmp_path / "toolchains/stable"))
    monkeypatch.setattr(setup, "package_manager", lambda: "dnf")

    def check():
        return next(each for each in setup.checks([], build="cargo", python=False, on_github=False) if each.title == "Rust coverage")

    assert check().missing and not check().needed and check().fix == setup.Typed("cargo install cargo-llvm-cov --locked")
    there["cargo-llvm-cov"] = "/bin/cargo-llvm-cov"
    assert check().fix == setup.Typed("rustup component add llvm-tools")
