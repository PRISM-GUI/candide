from candide.plugins.ninja_log import longest, made, read_steps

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


def test_a_long_build_says_which_files_took_the_most():
    ran = read_steps("0\t31400\t1\ta.o\tx\n0\t9000\t1\tb.o\tx\n0\t22000\t1\tc.o\tx\n0\t90000\t1\tapp\tx\n")
    sources = {"a.o": "src/a.cpp", "b.o": "src/b.cpp", "c.o": "src/c.cpp", "other.o": "src/other.cpp"}
    assert longest(ran, sources, 90) == "longest a.cpp 31 s, c.cpp 22 s"
    assert longest(ran, sources, 19) == ""
    assert longest({"a.o": ran["a.o"]}, sources, 32) == ""  # one file: the build's own time says it
