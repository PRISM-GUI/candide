"""Which crates of a folder are built alone, and which one is kept: the pure functions of the Rust plugin."""

import json
import os

import pytest

from candide.plugins.cargo_crates import crates_apart, keep_crate, kept_crate


def test_a_crate_in_the_folder_of_another_is_left_out():
    assert crates_apart(["examples/rp/Cargo.toml", "examples/rp/stm32/Cargo.toml", "a/Cargo.toml"]) == ["a/Cargo.toml", "examples/rp/Cargo.toml"]


def test_a_crate_that_the_project_has_at_the_top_builds_the_others():
    assert crates_apart(["Cargo.toml", "crates/util/Cargo.toml", "examples/hello/Cargo.toml"]) == ["Cargo.toml"]


def test_the_crates_of_examples_tests_and_fixtures_come_last():
    files = ["tests/kit/Cargo.toml", "examples/rp/Cargo.toml", "benches/b/Cargo.toml", "templates/t/Cargo.toml", "fixtures/f/Cargo.toml", "ex/stm32h7/Cargo.toml"]
    assert crates_apart(files) == [
        "ex/stm32h7/Cargo.toml", "benches/b/Cargo.toml", "examples/rp/Cargo.toml", "fixtures/f/Cargo.toml", "templates/t/Cargo.toml", "tests/kit/Cargo.toml",
    ]


def test_somebody_elses_crates_are_not_the_projects():
    assert crates_apart(["subprojects/x/Cargo.toml", "vendor/y/Cargo.toml", "node_modules/z/Cargo.toml", "a/Cargo.toml"]) == ["a/Cargo.toml"]


def test_a_folder_that_has_no_crate():
    assert crates_apart([]) == [] and crates_apart(["src/main.rs", "Cargo.lock", "crates/util/build.rs"]) == []


def test_a_folder_with_many_crates_keeps_a_thousand():
    assert len(crates_apart(f"c{number}/Cargo.toml" for number in range(1500))) == 1000


def test_what_is_kept_is_read_and_written(tmp_path):
    assert kept_crate(None) == "" and kept_crate(tmp_path) == ""
    keep_crate(tmp_path, "examples/rp/Cargo.toml")
    assert kept_crate(tmp_path) == "examples/rp/Cargo.toml"
    assert json.loads((tmp_path / "cargo.kept").read_text(encoding="utf-8")) == {"crate": "examples/rp/Cargo.toml"}


def test_what_the_build_kept_beside_it_stays(tmp_path):
    (tmp_path / "cargo.kept").write_text(json.dumps({"features": {"slow": True}}), encoding="utf-8")
    keep_crate(tmp_path, "a/Cargo.toml")
    assert json.loads((tmp_path / "cargo.kept").read_text(encoding="utf-8")) == {"features": {"slow": True}, "crate": "a/Cargo.toml"}


@pytest.mark.parametrize("said", ['{"crate": 3}', '{"crate": ["a/Cargo.toml"]}', "[]", '"crate"', "no json at all"])
def test_a_file_that_says_something_else_chooses_nothing(tmp_path, said):
    (tmp_path / "cargo.kept").write_text(said, encoding="utf-8")
    assert kept_crate(tmp_path) == ""


@pytest.mark.skipif(os.name == "nt", reason="a link needs a right Windows does not always give")
def test_a_link_to_another_file_chooses_nothing(tmp_path):
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text('{"crate": "a/Cargo.toml"}', encoding="utf-8")
    (tmp_path / "cargo.kept").symlink_to(elsewhere)
    assert kept_crate(tmp_path) == ""


def test_a_file_that_cannot_be_written_says_nothing(tmp_path):
    (tmp_path / "cargo.kept").mkdir()  # where a file belongs, the folder of one is not written over
    keep_crate(tmp_path, "a/Cargo.toml")
    assert kept_crate(tmp_path) == ""
