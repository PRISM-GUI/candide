"""What a test wrote to a file: reports as Catch2 3.16 and doctest 2.4 write them."""

import os
import pathlib
import time

import pytest

from candide.plugins.build_model import MAX_OUTPUT_CHARS, BuildModel, Test, TestResult
from candide.plugins.failing_place import failing_place, what_failed
from candide.plugins.test_reports import failures_in, with_reports

CATCH2 = """<?xml version="1.0" encoding="UTF-8"?>
<Catch2TestRun name="test_input" rng-seed="1" xml-format-version="3" catch2-version="3.16.1">
  <TestCase name="fine" filename="../tests/t.cpp" line="2">
    <OverallResult success="true" skips="0"/>
  </TestCase>
  <TestCase name="is mapped" tags="[input]" filename="../tests/t.cpp" line="5">
    <Expression success="false" type="REQUIRE" filename="../tests/t.cpp" line="7">
      <Original>
        size() &gt; 100
      </Original>
      <Expanded>
        0 > 100
      </Expanded>
    </Expression>
    <OverallResult success="false" skips="0"/>
  </TestCase>
  <TestCase name="throws" filename="../tests/t.cpp" line="8">
    <Expression success="false" type="CHECK" filename="../tests/t.cpp" line="9">
      <Original>f()</Original><Expanded>f()</Expanded>
      <Exception filename="../tests/t.cpp" line="9">no file</Exception>
    </Expression>
    <Exception filename="../tests/t.cpp" line="8">too bad</Exception>
  </TestCase>
</Catch2TestRun>
"""
DOCTEST = """<?xml version="1.0" encoding="UTF-8"?>
<doctest binary="t"><Options order_by="file"/>
  <TestSuite>
    <TestCase name="adds" filename="../tests/t.cpp" line="7">
      <Exception crash="false">
        no
      </Exception>
      <Message type="WARNING" filename="../tests/t.cpp" line="9"><Text>only that</Text></Message>
      <OverallResultsAsserts successes="0" failures="1" test_case_success="false"/>
    </TestCase>
  </TestSuite>
</doctest>
"""
JUNIT = """<testsuites><testsuite name="t"><testcase classname="t.global" name="adds" time="0">
<failure message="1 == 2" type="REQUIRE">
FAILED:
  REQUIRE( f() == 2 )
with expansion:
  1 == 2
at ../tests/t.cpp:7
</failure></testcase></testsuite></testsuites>"""


@pytest.fixture
def root(tmp_path):
    for folder in ("build", "tests"):
        (tmp_path / folder).mkdir()
    (tmp_path / "tests" / "t.cpp").write_text("\n" * 9)
    return tmp_path


def _output(root, command, folder="", result="FAIL", started=0.0, said=""):
    model = BuildModel(root / "build", tests=(Test("t", command=command, folder=folder),), results=(TestResult("t", result, 0.1, said, started=started),))
    return with_reports(model, root).results[0].output


@pytest.mark.parametrize(("report", "said"), [(CATCH2, "REQUIRE( size() > 100 ) with expansion: 0 > 100"), (DOCTEST, "no"), (JUNIT, "REQUIRE( f() == 2 ) with expansion: 1 == 2")])
def test_the_failures_of_a_report_are_read_as_those_printed(root, report, said):
    told = failures_in(report.encode())
    assert failing_place(told, root / "build", root) == ("tests/t.cpp", 6)
    assert what_failed(told).startswith(said)


def test_every_failure_is_there_once():
    told = failures_in(CATCH2.encode())
    assert told.count("FAILED:") == 3 and told.count("no file") == 1 and "too bad" in told and "fine" not in told


def test_a_report_cut_by_a_crash_tells_what_came_before(root):
    told = failures_in(CATCH2[: CATCH2.index('<TestCase name="throws"') + 20].encode())
    assert told.count("FAILED:") == 1
    assert failures_in(b"") == failures_in(b"\x7fELF not a report") == failures_in(b"<html><body>FAILED</body></html>") == ""


@pytest.mark.parametrize(
    "command",
    [("t", "-o", "t.xml", "-r", "xml"), ("t", "--out", "t.xml"), ("t", "--out=t.xml"), ("t", "-r=xml", "-o=t.xml"), ("t", "-dt-out=t.xml"), ("t", "-r", "console", "-r", "xml::out=t.xml")],
)
def test_the_file_is_the_one_its_command_names(root, command):
    (root / "build" / "t.xml").write_text(CATCH2)
    assert _output(root, command, said="exit 42").startswith("exit 42\n\nIn t.xml:\n\n../tests/t.cpp:7: FAILED:")
    assert _output(root, command, result="OK") == ""


def test_the_folder_is_the_one_the_test_runs_in(root):
    (root / "tests" / "t.xml").write_text(CATCH2)
    assert "size()" in _output(root, ("t", "-o", "t.xml"), folder=str(root / "tests"))


def test_a_report_of_an_earlier_run_or_of_elsewhere_is_left_alone(root, tmp_path_factory):
    file = root / "build" / "t.xml"
    file.write_text(CATCH2)
    os.utime(file, (1000, 1000))
    assert _output(root, ("t", "-o", "t.xml"), started=2000) == "" != _output(root, ("t", "-o", "t.xml"), started=1000.5)
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "t.xml"
    elsewhere.write_text(CATCH2)
    assert _output(root, ("t", "-o", str(elsewhere))) == ""
    if hasattr(os, "symlink"):
        file.unlink()
        file.symlink_to(elsewhere)
        assert _output(root, ("t", "-o", "t.xml")) == ""


def test_a_command_that_names_no_file(root):
    assert _output(root, ("t", "-o")) == _output(root, ("t", "-o", "gone.xml")) == _output(root, ("t", "-o", str(pathlib.PurePath("x\0y")))) == ""


def test_a_path_on_the_network_is_never_looked_at(root, monkeypatch):
    looked = []
    monkeypatch.setattr(pathlib.Path, "resolve", lambda self, strict=False: looked.append(self) or self)
    for file, folder in ((r"\\host\share\t.xml", ""), ("//host/share/t.xml", ""), ("t.xml", r"\\host\share"), ("/etc/t.xml", ""), ("../../../t.xml", "")):
        assert _output(root, ("t", "-o", file), folder=folder) == ""
    assert looked == []


@pytest.mark.parametrize(
    "report",
    [
        "<a><TestCase name='x' line='1' filename='t'>" + "<Exception>" * 3_000 + "y" * 100_000 + "</Exception>" * 3_000 + "</TestCase></a>",
        "<a>" + "<Exception filename='t' line='1'>no</Exception>" * 60_000 + "</a>",
        "<a><testcase name='x'><failure>" + "at " * 300_000 + "</failure></testcase></a>",
        "<!DOCTYPE a [<!ENTITY b '" + "b" * 1_000 + "'>]><a><Exception>" + "&b;" * 100_000 + "</Exception></a>",
    ],
)
def test_a_hostile_report_costs_little(report):
    started = time.process_time()
    assert len(failures_in(report.encode())) <= 2 * MAX_OUTPUT_CHARS
    assert time.process_time() - started < 2
