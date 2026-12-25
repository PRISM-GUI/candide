import json

from candide.core.breakpoints import Breakpoints, is_valid
from candide.core.line_marks import read_saved, write_saved


def test_the_breakpoints_with_their_fields_survive_a_save_and_a_load(tmp_path):
    (tmp_path / "a.py").write_text("x\n" * 10, encoding="utf-8")
    breakpoints = Breakpoints()
    breakpoints.edit("a.py", 1, condition="i == 3", hit_condition=">= 2")
    breakpoints.edit("a.py", 4, log_message="x={x}")
    breakpoints.edit("a.py", 6, enabled=False)
    breakpoints.toggle("a.py", 8)
    file = tmp_path / "breakpoints.json"

    write_saved(file, breakpoints.to_data())
    loaded = Breakpoints()
    loaded.restore(read_saved(file, tmp_path, is_valid))

    assert loaded.lines("a.py") == [1, 4, 6, 8]
    assert loaded.get("a.py", 1).condition == "i == 3"
    assert loaded.get("a.py", 1).hit_condition == ">= 2"
    assert loaded.get("a.py", 4).log_message == "x={x}"
    assert loaded.get("a.py", 6).enabled is False
    assert loaded.marks("a.py")[3] == (8, "breakpoint")


def test_a_path_that_no_longer_exists_is_dropped_on_load(tmp_path):
    (tmp_path / "here.py").write_text("x\n", encoding="utf-8")
    file = tmp_path / "breakpoints.json"
    file.write_text(
        json.dumps({"here.py": [{"line": 0}], "gone.py": [{"line": 0}]}), encoding="utf-8"
    )

    assert sorted(read_saved(file, tmp_path, is_valid)) == ["here.py"]


def test_a_missing_or_broken_file_loads_nothing(tmp_path):
    assert read_saved(tmp_path / "none.json", tmp_path, is_valid) == {}
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert read_saved(broken, tmp_path, is_valid) == {}


def test_a_saved_line_past_the_end_of_the_file_is_clamped_when_the_file_is_opened():
    breakpoints = Breakpoints()
    breakpoints.restore({"a.py": [{"line": 50}, {"line": 2}]})

    breakpoints.clamp("a.py", 10)

    assert breakpoints.lines("a.py") == [2, 9]


def test_clamping_two_breakpoints_onto_one_line_keeps_one():
    breakpoints = Breakpoints()
    breakpoints.restore({"a.py": [{"line": 50}, {"line": 60}]})

    breakpoints.clamp("a.py", 10)

    assert breakpoints.lines("a.py") == [9]


def test_the_data_holds_only_what_the_user_set():
    breakpoints = Breakpoints()
    breakpoints.toggle("a.py", 1)
    breakpoints.apply_results("a.py", [(1, False, None, "pending")])

    assert breakpoints.to_data() == {"a.py": [{"line": 1}]}


def test_writing_leaves_no_temporary_file(tmp_path):
    write_saved(tmp_path / "breakpoints.json", {"a.py": [{"line": 1}]})

    assert [each.name for each in tmp_path.iterdir()] == ["breakpoints.json"]


def test_a_change_is_saved_in_the_project_and_loaded_when_it_is_opened_again(tmp_path):
    from candide.core.core import open_workspace

    (tmp_path / "a.py").write_text("x\n" * 5, encoding="utf-8")
    first = open_workspace(tmp_path)
    try:
        first.breakpoints.edit("a.py", 2, condition="x > 1")
        saved = json.loads((tmp_path / ".candide" / "breakpoints.json").read_text(encoding="utf-8"))
        assert saved == {"a.py": [{"line": 2, "condition": "x > 1"}]}
    finally:
        first.close()

    second = open_workspace(tmp_path)
    try:
        assert second.breakpoints.get("a.py", 2).condition == "x > 1"
    finally:
        second.close()


def test_a_file_deleted_since_is_dropped_when_the_project_is_opened(tmp_path):
    from candide.core.core import open_workspace

    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / "breakpoints.json").write_text(json.dumps({"gone.py": [{"line": 1}]}), encoding="utf-8")

    core = open_workspace(tmp_path)
    try:
        assert core.breakpoints.paths() == []
    finally:
        core.close()


def test_what_the_adapter_says_does_not_rewrite_the_saved_file(tmp_path):
    from candide.core.core import open_workspace

    (tmp_path / "a.py").write_text("x\n" * 5, encoding="utf-8")
    core = open_workspace(tmp_path)
    try:
        core.breakpoints.toggle("a.py", 1)
        file = tmp_path / ".candide" / "breakpoints.json"
        before = file.stat().st_mtime_ns

        core.breakpoints.apply_results("a.py", [(1, False, None, "pending")])

        assert file.stat().st_mtime_ns == before
        assert json.loads(file.read_text(encoding="utf-8")) == {"a.py": [{"line": 1}]}
    finally:
        core.close()


def test_one_bad_entry_loses_only_itself(tmp_path):
    (tmp_path / "a.py").write_text("x\n", encoding="utf-8")
    file = tmp_path / "breakpoints.json"
    file.write_text(
        json.dumps({"a.py": [{"line": 1, "condition": "ok"}, {"line": "x"}, {"line": 2, "condition": 5}, {"line": 3, "enabled": "no"}, 7]}),
        encoding="utf-8",
    )

    assert read_saved(file, tmp_path, is_valid) == {"a.py": [{"line": 1, "condition": "ok"}]}


def test_a_slow_older_save_never_lands_after_a_newer_one(tmp_path, monkeypatch):
    import threading
    import time

    from candide.core import line_marks
    from candide.core.core import open_workspace

    (tmp_path / "a.py").write_text("x\n" * 5, encoding="utf-8")
    core = open_workspace(tmp_path)
    entered = threading.Event()
    real = line_marks.write_saved
    first = []

    def slow(file, data):
        if not first:
            first.append(1)
            entered.set()
            time.sleep(0.3)
        real(file, data)

    monkeypatch.setattr(line_marks, "write_saved", slow)
    try:
        older = threading.Thread(target=lambda: core.breakpoints.toggle("a.py", 1))
        older.start()
        entered.wait(5)
        core.breakpoints.toggle("a.py", 2)
        older.join()

        saved = json.loads((tmp_path / ".candide" / "breakpoints.json").read_text(encoding="utf-8"))
        assert saved == core.breakpoints.to_data() == {"a.py": [{"line": 1}, {"line": 2}]}
    finally:
        core.close()


def _write(tmp_path, data):
    (tmp_path / "a.py").write_text("x\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x\n", encoding="utf-8")
    file = tmp_path / "breakpoints.json"
    file.write_text(json.dumps(data), encoding="utf-8")
    return file


def test_a_file_keeps_at_most_1000_breakpoints_and_the_rest_are_dropped_with_one_warning(tmp_path, caplog):
    file = _write(tmp_path, {"a.py": [{"line": line} for line in range(1500)]})

    saved = read_saved(file, tmp_path, is_valid)

    assert saved == {"a.py": [{"line": line} for line in range(1000)]}
    assert len([each for each in caplog.records if each.levelname == "WARNING"]) == 1


def test_at_most_10000_breakpoints_are_read_in_all(tmp_path, caplog):
    root = tmp_path
    names = [f"f{index}.py" for index in range(12)]
    for name in names:
        (root / name).write_text("x\n", encoding="utf-8")
    file = root / "breakpoints.json"
    file.write_text(json.dumps({name: [{"line": line} for line in range(1000)] for name in names}), encoding="utf-8")

    saved = read_saved(file, root, is_valid)

    assert sum(len(entries) for entries in saved.values()) == 10000
    assert len(saved) == 10
    assert len([each for each in caplog.records if each.levelname == "WARNING"]) == 1


def test_a_file_within_the_limits_loads_without_a_warning(tmp_path, caplog):
    file = _write(tmp_path, {"a.py": [{"line": line} for line in range(1000)]})

    assert len(read_saved(file, tmp_path, is_valid)["a.py"]) == 1000
    assert not caplog.records


def test_a_file_over_one_megabyte_is_ignored_with_a_warning(tmp_path, caplog):
    file = _write(tmp_path, {"a.py": [{"line": 1, "condition": "x" * 1_100_000}]})

    assert read_saved(file, tmp_path, is_valid) == {}
    assert any(each.levelname == "WARNING" for each in caplog.records)


def test_deeply_nested_json_loads_nothing(tmp_path):
    file = _write(tmp_path, {})
    file.write_text("[" * 500_000, encoding="utf-8")

    assert read_saved(file, tmp_path, is_valid) == {}


def test_a_project_with_a_deeply_nested_breakpoints_file_opens(tmp_path):
    from candide.core.core import open_workspace

    (tmp_path / "a.py").write_text("x\n", encoding="utf-8")
    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / "breakpoints.json").write_text("[" * 500_000, encoding="utf-8")

    core = open_workspace(tmp_path)
    try:
        assert core.breakpoints.paths() == []
    finally:
        core.close()


def test_odd_path_keys_are_dropped_and_the_others_still_load(tmp_path):
    keys = ["x" * 100_000, "a\x00b.py", "../a.py", str(tmp_path / "a.py"), "a.py"]
    file = _write(tmp_path, {key: [{"line": 1}] for key in keys})

    assert read_saved(file, tmp_path, is_valid) == {"a.py": [{"line": 1}]}
