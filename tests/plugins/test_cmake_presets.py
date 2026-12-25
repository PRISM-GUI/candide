import json

import pytest

from candide.plugins.cmake_presets import Preset, read_presets


@pytest.mark.parametrize(
    "said",
    [
        "", "[]", "3", '{"configurePresets": 3}', '{"configurePresets": [1, {"hidden": false}, null]}',
        '{"include": "a"}', '{"include": [3, "CMakePresets.json", "nowhere.json"]}',
    ],
)
def test_a_file_that_is_not_as_it_should_be_has_no_presets(tmp_path, said):
    (tmp_path / "CMakePresets.json").write_text(said)
    assert read_presets(tmp_path) == []


def test_presets_that_inherit_from_each_other_in_a_circle(tmp_path):
    said = {
        "configurePresets": [{"name": "c"}],
        "buildPresets": [
            {"name": "a", "inherits": "b"}, {"name": "b", "inherits": "a"}, {"name": "ok", "inherits": ["a", "far"]},
            {"name": "far", "configurePreset": "c"}, {"name": "lost", "configurePreset": "gone"},
        ],
    }
    (tmp_path / "CMakePresets.json").write_text(json.dumps(said))
    assert read_presets(tmp_path) == [Preset("configure", "c", "c"), Preset("build", "ok", "c"), Preset("build", "far", "c")]


def test_a_build_preset_says_all_it_asks_for(tmp_path):
    said = {
        "configurePresets": [{"name": "c"}],
        "buildPresets": [
            {"name": "a", "configurePreset": "c", "targets": "one", "inherits": ["b", "elsewhere"]},
            {"name": "b", "hidden": True, "targets": ["two", 3], "nativeToolOptions": ["-k", "0"]},
        ],
    }
    (tmp_path / "CMakePresets.json").write_text(json.dumps(said))
    assert read_presets(tmp_path)[1].asks == ("one", "two", "3", "-k", "0", "elsewhere")


def test_a_file_outside_the_project_is_not_read(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (tmp_path / "out.json").write_text('{"configurePresets": [{"name": "x"}]}')
    (root / "CMakePresets.json").write_text('{"include": ["../out.json"]}')
    assert read_presets(root) == []
