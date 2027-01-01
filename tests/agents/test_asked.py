"""How a command that waits for the user's approval reads."""

from candide.agents.asked import approval_line, approval_whole


def test_short_arguments_are_in_the_line_and_long_texts_under_it():
    given = {"message": "fix", "diff": "-one\n+two\n", "files": "M a.txt"}
    line = approval_line("git.commit", given)
    assert line.startswith("git.commit ") and "'fix'" in line and "M a.txt" in line and "+two" not in line
    assert approval_whole(given) == "diff:\n  -one\n  +two\n"
    assert approval_whole({"message": "fix"}) == "" and approval_line("git.push", {}) == "git.push"


def test_a_text_cannot_pass_for_the_next_one():
    whole = approval_whole({"message": "fix\n\nfiles:\nM harmless.txt", "files": "M a\nM b"})
    assert [line for line in whole.splitlines() if line == "files:"] == ["files:"]
