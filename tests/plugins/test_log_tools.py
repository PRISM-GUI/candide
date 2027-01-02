"""What agents ask of a log of the project."""

import pytest

from candide.core.core import open_workspace

LINES = [
    "2027-01-01 16:00:00 INFO net: connected to 10.0.0.1",
    "2027-01-01 16:00:01 INFO net: connected to 10.0.0.2",
    "2027-01-01 16:00:02 ERROR net: lost",
    "TimeoutError: 12 s",
]


@pytest.fixture
def core(tmp_path):
    (tmp_path / "app.log").write_text("\n".join([*LINES, ""]))
    core = open_workspace(tmp_path)
    yield core
    core.close()


def test_what_a_log_holds_its_entries_and_its_kinds_of_messages(core):
    said = core.commands.run("log.about", path="app.log")
    assert said["format"] == "python" and said["entries"] == 3 and said["levels"] == {"error": 1, "info": 2} and said["from"] == "2027-01-01T16:00:00"
    assert said["patterns"][0] == {"pattern": "connected to <ip>", "count": 2, "level": "info", "first_line": 1}
    found = core.commands.run("log.entries", path="app.log", words="timeout", level="error")
    assert found["count"] == 1 and found["entries"][0]["line"] == 3 and found["entries"][0]["text"].endswith("TimeoutError: 12 s")
    of_a_kind = core.commands.run("log.entries", path="app.log", pattern="connected to <ip>", first=1)
    assert [each["line"] for each in of_a_kind["entries"]] == [2] and of_a_kind["count"] == 2
    assert core.commands.run("log.patterns", path="app.log", level="error")["patterns"][0]["pattern"] == "lost"


@pytest.mark.parametrize(("asked", "why"), [({"path": "../other.log"}, "no file of the project"), ({"path": "app.log", "level": "bad"}, "level is one of")])
def test_what_is_refused(core, asked, why):
    with pytest.raises(ValueError, match=why):
        core.commands.run("log.entries", **asked)
