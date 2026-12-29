from candide.core import perf

# As perf 7.3 prints it, cut short.
SAID = """\
perf-exec 41 
\tffffffff9b0ff084 x86_pmu_enable ([kernel.kallsyms])

my prog 41 
\t    7f12ab30c1f0 [unknown] (/usr/lib64/libm.so.6)
\t          401136 app::Grid<int, 4>::fill(int, char) (/home/a (b)/prog)
\t          401190 main (/home/a (b)/prog)

my prog 41 
\t          401136 app::Grid<int, 4>::fill(int, char) (/home/a (b)/prog)
\t          401190 main (/home/a (b)/prog)

my prog 41 
\t          401136 app::Grid<int, 4>::fill(int, char) (/home/a (b)/prog)
\t          401190 main (/home/a (b)/prog)
worker 42 
\t               0 [unknown] ([unknown])
"""


def _folded(text):
    reader = perf.Reader()
    for line in text.splitlines():
        reader.line(line)
    return reader.folded()


def test_what_perf_prints_becomes_stacks_from_the_outside_in():
    fill = "app::Grid<int, 4>::fill(int, char)"
    assert _folded(SAID).splitlines() == [
        f"my prog;main;{fill} 2002",
        f"my prog;main;{fill};[libm.so.6] 1001",
        "worker;[unknown] 1001",
    ]


def test_samples_without_a_stack_are_counted_and_said():
    reader = perf.Reader()
    for line in ("prog 1 ", "\t 41 main (/a)", "", "prog 1 ", "", "prog 1 ", ""):
        reader.line(line)
    assert reader.folded() == "prog;[stack not read] 2002\nprog;main 1001\n"
    assert reader.note == "perf could not read 67% of the stacks"
    assert perf.Reader().note == ""


def test_what_is_no_sample_is_passed_over():
    assert _folded("") == ""
    assert _folded("Warning:\nProcessed 12 events\n\t 40 lost ()\n\n\t 41 main (/a)\n") == ""


def test_the_commands_name_the_program_last():
    # PurePosixPath: the arguments are the same on every system, `/x/a.counts` not `\x\a.counts`.
    data = perf.pathlib.PurePosixPath("/x/a.perf")
    recorded = perf.record_command("/bin/perf", data, perf.pathlib.PurePosixPath("/x/a.counts"), ["/b/prog"])
    assert recorded[-2:] == ["--", "/b/prog"] and recorded[recorded.index("--") + 1 :][:5] == ["/bin/perf", "stat", "-x,", "-o", "/x/a.counts"]
    assert perf.script_command("/bin/perf", data)[:4] == ["/bin/perf", "script", "-i", str(data)]


def test_a_refusal_is_said_in_plain_words(tmp_path, monkeypatch):
    level = tmp_path / "level"
    monkeypatch.setattr(perf, "_LEVEL", level)
    said = ["Error:", "Consider adjusting /proc/sys/kernel/perf_event_paranoid setting to open"]
    level.write_text("4\n")
    assert "sudo sysctl kernel.perf_event_paranoid=2" in perf.refused(said)
    level.write_text("2\n")
    assert "container" in perf.refused(said)
    assert perf.refused(["the program printed this"]) == ""


def test_what_the_processor_counted_is_said_in_words():
    said = "# started on Sat\n\n4200,,instructions:u,527,83.00,,\n2100,,cycles:u,5,83.00,,\n310,,branches:u,5,83.00,,\n31,,branch-misses:u,5,83.00,,\n21,,cache-misses:u,5,1,,\n"
    assert perf.counted(said) == "2.0 instructions a cycle \u00b7 10.0% of the branches guessed wrong \u00b7 5 cache misses in 1,000 instructions"
    two_kinds = "300,,cpu_core/instructions/u,1,1,,\n100,,cpu_atom/instructions/u,1,1,,\n100,,cpu_core/cycles/u,1,1,,\n<not counted>,,cpu_atom/cycles/u,0,0,,\n"
    assert perf.counted(two_kinds) == "4.0 instructions a cycle"
    assert perf.counted("<not supported>,,instructions:u,0,100.00,,\n<not supported>,,cycles:u,0,100.00,,\n") == "" == perf.counted("")
