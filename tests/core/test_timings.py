import pytest

from candide.core.timings import (
    Change,
    Measure,
    Timed,
    benchmarks_of,
    compared,
    gathered,
    keep,
    read,
    said_change,
    said_time,
)

GOOGLE = """\
Run on (8 X 2300 MHz CPU s)
CPU Caches:
  L1 Data 32 KiB (x4)
  L1 Instruction 32 KiB (x4)
  L2 Unified 256 KiB (x4)
  L3 Unified 8192 KiB (x1)
Load Average: 0.52, 0.58, 0.59
------------------------------------------------------------------------------------------
Benchmark                                Time             CPU   Iterations
------------------------------------------------------------------------------------------
BM_Sort/1024                           5123 ns         5120 ns       136000
BM_Sort/4096                          22456 ns        22400 ns        31000
BM_Sort/1024_mean                     5100 ns         5100 ns       136000
BM_Sort/1024_median                   5120 ns         5120 ns       136000
BM_Sort/1024_stddev                     50 ns           50 ns       136000
------------------------------------------------------------------------------------------
"""

GO = """\
goos: linux
goarch: amd64
pkg: example.com/sort
cpu: Intel(R) Core(TM) i7-9700K CPU @ 3.60GHz
BenchmarkSort-8   \t   10000\t    123456 ns/op\t    1234 B/op\t       56 allocs/op
BenchmarkSortLarge-8   \t    5000\t    234567.8 ns/op\t    5678 B/op\t      123 allocs/op
PASS
ok  \texample.com/sort\t2.345s
"""

RUST = """\
running 2 tests
test sort_all ... bench:      12,345 ns/iter (+/- 678)
test sort_some ... bench:      12,345.67 ns/iter (+/- 678.90)

test result: ok. 0 passed; 0 failed; 0 ignored; 2 measured
"""

CRITERION = """\
sort/1024             time:   [1.2345 ms 1.2456 ms 1.2567 ms]
                       change: [-2.3456% -1.2345% -0.1234%] (p = 0.00 < 0.05)
sort/4096             time:   [5.6789 ms 5.7890 ms 5.8901 ms]
a_very_long_benchmark_name_that_does_not_fit_on_one_line
                       time:   [12.345 ms 12.456 ms 12.567 ms]
"""

NANOBENCH = """\
|   ns/op |   op/s | err% |     total | benchmark
|--------:|-------:|-----:|----------:|:----------
|  1,234  | 810,000| 0.1% |   1.23ms  | `sort`
|  5,678  | 176,000| 0.2% |   5.68ms  | `sort_large`
"""

GB_HEADER = "Benchmark                                Time             CPU   Iterations"


def test_google_benchmark_format():
    assert benchmarks_of(GOOGLE.splitlines()) == pytest.approx({"BM_Sort/1024": 5123e-9, "BM_Sort/4096": 22456e-9})


def test_google_benchmark_needs_its_header():
    lines = ["BM_Sort/1024                           5123 ns         5120 ns       136000"]
    assert benchmarks_of(lines) == {}


def test_go_format():
    assert benchmarks_of(GO.splitlines()) == pytest.approx({"BenchmarkSort": 123456e-9, "BenchmarkSortLarge": 234567.8e-9})


def test_rust_format():
    assert benchmarks_of(RUST.splitlines()) == pytest.approx({"sort_all": 12345e-9, "sort_some": 12345.67e-9})


def test_criterion_format():
    assert benchmarks_of(CRITERION.splitlines()) == pytest.approx(
        {
            "sort/1024": 1.2456e-3,
            "sort/4096": 5.7890e-3,
            "a_very_long_benchmark_name_that_does_not_fit_on_one_line": 12.456e-3,
        }
    )


def test_criterion_micro_signs():
    lines = [
        "sort/1024             time:   [1.2345 \u00b5s 1.2456 \u00b5s 1.2567 \u00b5s]",
        "sort/2048             time:   [1.2345 \u03bcs 1.2456 \u03bcs 1.2567 \u03bcs]",
        "sort/4096             time:   [1.2345 ps 1.2456 ps 1.2567 ps]",
    ]
    assert benchmarks_of(lines) == pytest.approx({"sort/1024": 1.2456e-6, "sort/2048": 1.2456e-6, "sort/4096": 1.2456e-12})


def test_nanobench_format():
    assert benchmarks_of(NANOBENCH.splitlines()) == pytest.approx({"sort": 1234e-9, "sort_large": 5678e-9})


def test_each_nanobench_table_is_read_in_its_own_unit():
    lines = NANOBENCH.splitlines() + [
        "|   ms/op |   op/s | err% |     total | benchmark",
        "|--------:|-------:|-----:|----------:|:----------",
        "|  2      | 500    | 0.1% |   2.00ms  | `slow`",
    ]
    assert benchmarks_of(lines) == pytest.approx({"sort": 1234e-9, "sort_large": 5678e-9, "slow": 2e-3})


def test_ansi_codes_are_stripped():
    lines = [GB_HEADER, "\x1b[32mBM_Sort/1024\x1b[0m                           5123 ns         5120 ns       136000"]
    assert benchmarks_of(lines) == pytest.approx({"BM_Sort/1024": 5123e-9})


def test_what_is_no_benchmark():
    lines = [
        "Hello, world!",
        "This is just some output",
        "12345",
        "test result: ok. 0 passed; 0 failed",
        "| not | a | nanobench | table |",
        "BenchmarkSort-8   no-number-here   ns/op",
    ]
    assert benchmarks_of(lines) == {}


def test_a_hostile_line_is_skipped():
    lines = ["A" * 100_000, GB_HEADER, "BM_X/1  100 ns  100 ns  1000"]
    assert benchmarks_of(lines) == pytest.approx({"BM_X/1": 100e-9})


def test_a_line_over_2000_characters_is_skipped():
    assert benchmarks_of(["X" * 2001]) == {}
    assert benchmarks_of(["X" * 2000]) == {}


def test_a_name_over_200_characters_is_cut():
    name = "N" * 250
    lines = [GB_HEADER, f"{name}  100 ns  100 ns  1000"]
    assert list(benchmarks_of(lines)) == ["N" * 200]


def test_at_most_500_names():
    lines = [GB_HEADER] + [f"BM_{i}  100 ns  100 ns  1000" for i in range(600)]
    assert len(benchmarks_of(lines)) == 500


def test_gathered_whole_program_first_then_common_benchmarks():
    walls = [1.0, 1.1, 0.9]
    printed = [{"a": 0.1, "b": 0.2, "c": 0.3}, {"a": 0.11, "b": 0.22}, {"a": 0.09, "b": 0.19, "c": 0.29}]
    assert gathered(walls, printed) == (
        Timed("", (1.0, 1.1, 0.9)),
        Timed("a", (0.1, 0.11, 0.09)),
        Timed("b", (0.2, 0.22, 0.19)),
    )


def test_gathered_no_benchmarks():
    assert gathered([1.0, 2.0], [{}, {}]) == (Timed("", (1.0, 2.0)),)


def _measure(program: str, parts: tuple[Timed, ...], when: str = "2024-01-01T00:00:00") -> Measure:
    return Measure(program, when, "abc123", False, parts)


def test_compared_medians_and_quartiles_odd():
    now = _measure("prog", (Timed("", (1.0, 2.0, 3.0, 4.0, 5.0)),))
    change = compared(now, None)[0]
    assert change.name == ""
    assert change.seconds == 3.0
    assert change.spread == 1.5  # Q1=1.5, Q3=4.5, (4.5-1.5)/2
    assert change.before is None
    assert change.factor is None
    assert not change.is_sure


def test_compared_medians_and_quartiles_even():
    now = _measure("prog", (Timed("", (1.0, 2.0, 3.0, 4.0)),))
    change = compared(now, None)[0]
    assert change.seconds == 2.5
    assert change.spread == 1.0  # Q1=1.5, Q3=3.5, (3.5-1.5)/2


def test_compared_spread_of_two_and_one():
    now = _measure("prog", (Timed("", (1.0, 3.0)), Timed("a", (5.0,))))
    changes = compared(now, None)
    assert changes[0].spread == 1.0  # Q1=1, Q3=3
    assert changes[1].spread == 0.0


def test_compared_finds_before_by_name():
    now = _measure("prog", (Timed("", (2.0,) * 6), Timed("a", (1.0,) * 6)))
    before = _measure("prog", (Timed("", (1.0,) * 6), Timed("b", (5.0,) * 6)))
    changes = compared(now, before)
    assert len(changes) == 2
    assert changes[0].before == 1.0
    assert changes[0].factor == 0.5
    assert changes[1].before is None
    assert changes[1].factor is None
    assert not changes[1].is_sure


def test_compared_clearly_slower_is_sure():
    now = _measure("prog", (Timed("", tuple(float(x) for x in range(20, 30))),))
    before = _measure("prog", (Timed("", tuple(float(x) for x in range(1, 11))),))
    assert compared(now, before)[0].is_sure


def test_compared_shuffled_same_values_not_sure():
    values = tuple(float(x) for x in range(1, 11))
    now = _measure("prog", (Timed("", values),))
    before = _measure("prog", (Timed("", tuple(reversed(values))),))
    assert not compared(now, before)[0].is_sure


def test_compared_fewer_than_five_not_sure():
    now = _measure("prog", (Timed("", (1.0, 2.0, 3.0, 4.0)),))
    before = _measure("prog", (Timed("", (5.0, 6.0, 7.0, 8.0)),))
    assert not compared(now, before)[0].is_sure


def test_compared_factor_none_when_seconds_zero():
    now = _measure("prog", (Timed("", (0.0,) * 6),))
    before = _measure("prog", (Timed("", (1.0,) * 6),))
    change = compared(now, before)[0]
    assert change.factor is None
    assert not change.is_sure


def test_the_same_middle_is_no_change():
    # Same medians, clearly different distributions: not sure because medians do not differ.
    now = _measure("prog", (Timed("", (1.0, 2.0, 3.0, 4.0, 5.0, 100.0)),))
    before = _measure("prog", (Timed("", (1.0, 2.0, 3.0, 4.0, 5.0, -100.0)),))
    assert not compared(now, before)[0].is_sure


@pytest.mark.parametrize(
    "seconds, said",
    [
        (0.0, "0 s"),
        (0.0123, "12.3 ms"),
        (1.5e-9, "1.5 ns"),
        (100.0, "100 s"),
        (0.9996, "1 s"),
        (0.000999, "999 \u00b5s"),
        (0.0009999, "1 ms"),
        (9.999e-7, "1 \u00b5s"),
        (1.0, "1 s"),
        (119.96, "120 s"),
        (120.0, "2 min 0 s"),
        (125.0, "2 min 5 s"),
        (179.96, "3 min 0 s"),
    ],
)
def test_said_time(seconds, said):
    assert said_time(seconds) == said


def test_said_change_no_before():
    assert said_change(Change("x", 1.0, 0.1, None, None, False)) == ""


def test_said_change_not_sure():
    assert said_change(Change("x", 1.0, 0.1, 2.0, 2.0, False)) == "about the same"


@pytest.mark.parametrize(
    "factor, said",
    [
        (2.1, "2.1\u00d7 faster"),
        (1.1, "1.1\u00d7 faster"),
        (1 / 1.5, "1.5\u00d7 slower"),
        (1 / 1.1, "1.1\u00d7 slower"),
        (1.0 / 0.96, "4% faster"),
        (1.0 / 1.03, "3% slower"),
        (1.05, "5% faster"),
        (0.95, "5% slower"),
    ],
)
def test_said_change_formats(factor, said):
    before = 1.0
    seconds = before / factor
    assert said_change(Change("x", seconds, 0.1, before, factor, True)) == said


def test_keep_and_read_round_trip(tmp_path):
    file = tmp_path / "timings.kept"
    m1 = _measure("prog", (Timed("", (1.0, 2.0)),), "2024-01-01T00:00:00")
    m2 = _measure("prog", (Timed("", (3.0, 4.0)),), "2024-01-02T00:00:00")
    assert keep(file, m1) == [m1]
    assert keep(file, m2) == [m1, m2]
    assert read(file) == [m1, m2]


def test_read_missing_file(tmp_path):
    assert read(tmp_path / "none.json") == []


def test_read_damaged_file(tmp_path):
    file = tmp_path / "timings.kept"
    file.write_text("not json", encoding="utf-8")
    assert read(file) == []


def test_read_wrong_shape(tmp_path):
    file = tmp_path / "timings.kept"
    file.write_text('{"not": "a list"}', encoding="utf-8")
    assert read(file) == []


def test_keep_limit_per_program(tmp_path):
    file = tmp_path / "timings.kept"
    for i in range(60):
        keep(file, _measure("prog", (Timed("", (float(i),)),), f"2024-01-01T00:00:{i:02d}"))
    result = read(file)
    assert len(result) == 50
    assert result[0].when == "2024-01-01T00:00:10"
    assert result[-1].when == "2024-01-01T00:00:59"


def test_keep_limit_total(tmp_path):
    file = tmp_path / "timings.kept"
    for i in range(600):
        keep(file, _measure(f"prog{i % 20}", (Timed("", (float(i),)),), f"2024-01-01T00:00:{i % 60:02d}"))
    assert len(read(file)) == 500


def test_five_runs_of_each_are_enough_when_none_is_as_fast_as_another():
    def measure(*seconds):
        return Measure("a.py", "2026-12-27T01:00:00", "", False, (Timed("", seconds),))

    slow, fast = measure(2.0, 2.1, 2.2, 2.05, 2.15), measure(1.0, 1.1, 1.2, 1.05, 1.15)
    assert compared(fast, slow)[0].is_sure and compared(slow, fast)[0].is_sure  # one order in 126 is that much apart by chance
    assert not compared(measure(1.0, 1.1, 1.2, 1.05, 2.01), slow)[0].is_sure
    assert not compared(measure(1.0, 1.1, 1.2, 1.05), slow)[0].is_sure


def test_a_time_of_nothing_before_is_no_change():
    now, before = (Measure("a.py", "2026-12-27T01:00:00", "", False, (Timed("", (each,) * 6),)) for each in (1.0, 0.0))
    assert said_change(compared(now, before)[0]) == "about the same" == said_change(compared(before, now)[0])


def test_a_few_percent_is_what_a_computer_does_by_itself():
    def measure(first):
        return Measure("a.py", "2026-12-27T01:00:00", "", False, (Timed("", tuple(first + each / 1000 for each in range(20))),))

    assert said_change(compared(measure(1.0), measure(1.03))[0]) == "about the same"
    assert said_change(compared(measure(1.0), measure(1.08))[0]) == "7% faster"
