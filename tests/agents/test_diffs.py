from candide.agents.diffs import unified


def test_a_change_is_told_line_by_line():
    assert unified("a.py", "one\ntwo\n", "one\n2\n") == "--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n one\n-two\n+2\n"


def test_a_missing_last_newline_does_not_glue_two_lines():
    assert unified("a", "x", "y").splitlines()[3:] == [
        "-x", "\\ No newline at end of file", "+y", "\\ No newline at end of file"]


def test_a_new_file_comes_from_nowhere():
    assert unified("a", None, "x\n").splitlines()[:2] == ["--- /dev/null", "+++ b/a"]
