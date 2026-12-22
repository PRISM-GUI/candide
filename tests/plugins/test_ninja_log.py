from candide.plugins.ninja_log import made, read_steps

LOG = "# ninja log v7\n0\t1500\t11\ta.o\taaa\n10\t20\t12\tb.o\tbbb\n"


def test_an_output_takes_its_last_line():
    steps = read_steps(LOG + "0\t500\t13\ta.o\taaa\n")
    assert {name: step.seconds for name, step in steps.items()} == {"a.o": 0.5, "b.o": 0.01}


def test_broken_lines_and_no_log_are_nothing():
    assert read_steps(None) == {}
    assert read_steps("# ninja log v7\n0\t15") == {}


def test_only_what_a_build_ran_is_made():
    before = read_steps(LOG)
    after = read_steps(LOG + "0\t1500\t99\ta.o\taaa\n1\t2\t3\tc.o\tccc\n")
    assert sorted(made(before, after)) == ["a.o", "c.o"]
    assert made(before, before) == {}
