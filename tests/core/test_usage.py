"""What programs use, from readings of the processes."""

import pytest

from candide.core.usage import TOGETHER, Alerts, Limits, Machine, Peaks, Reading, Usage, program_name

GB = 10**9
MACHINE = Machine(cores=8, memory=32 * GB, available=20 * GB)


def reading(pid, parent, name="x", cpu=0.0, reaped=0.0, memory=0, started=0.0, disk=0):
    return Reading(pid, parent, started, name, cpu, reaped, memory, disk)


@pytest.mark.parametrize(
    "argv, name",
    [
        (["/usr/bin/ninja", "-C", "build"], "ninja"),
        (["/v/bin/python3.14", "-m", "pytest", "-q"], "pytest"),
        (["python", "-u", "-m", "candide.lsp"], "candide.lsp"),
        (["/v/bin/python", "/v/bin/meson", "test"], "meson test"),
        (["python", "tools/plot.py"], "plot"),
        (["/L/Python.framework/Versions/3.13/Resources/Python.app/Contents/MacOS/Python", "plot.py"], "plot"),
        (["python", "-c", "print(1)"], "python"),
        (["node", "/n/node_modules/claude-code-acp/dist/index.js"], "claude-code-acp"),
        (["-zsh"], "zsh"),
        (["C:\\tools\\clangd.exe", "--log=error"], "clangd"),
        ([], "kworker"),
        ([""], "kworker"),
        (["python", "-m"], "python"),
    ],
)
def test_a_program_has_the_name_a_person_gives_it(argv, name):
    assert program_name(argv, "kworker") == name


def test_a_program_counts_everything_it_started():
    usage = Usage(1)
    usage.take(0, [reading(1, 0, "Candide", memory=5), reading(2, 1, "ninja", memory=10), reading(3, 2, "c++", memory=30), reading(4, 3, "cc1plus", memory=70)])
    ninja, candide = usage.programs()
    assert (ninja.name, ninja.memory, ninja.processes, ninja.busiest) == ("ninja", 110, 3, "cc1plus")
    assert (candide.memory, candide.busiest) == (5, "")


def test_compilers_that_came_and_went_between_two_readings_are_counted():
    usage = Usage(1)
    usage.take(0, [reading(1, 0), reading(2, 1, cpu=1), reading(3, 2, cpu=4)])
    usage.take(2, [reading(1, 0), reading(2, 1, cpu=1, reaped=11)])  # 3 ended, and others of 1 to 7 seconds
    ninja = next(p for p in usage.programs() if p.pid == 2)
    assert ninja.cpu == pytest.approx(100 * 7 / 2)


def test_a_program_that_ends_is_not_candides_own_use():
    usage = Usage(1)
    usage.take(0, [reading(1, 0, cpu=1), reading(2, 1, cpu=60)])
    usage.take(3, [reading(1, 0, cpu=1, reaped=60)])
    assert usage.running()[0].cpu == 0


def test_an_ended_program_keeps_its_peak_and_a_short_one_is_forgotten():
    usage = Usage(1)
    usage.take(100, [reading(1, 0), reading(2, 1, "ninja", memory=9, started=50), reading(3, 1, "git", started=99)])
    usage.take(103, [reading(1, 0)])
    [candide, ended] = usage.programs()
    assert (ended.name, ended.peak_memory, ended.ended) == ("ninja", 9, 103) and candide.pid == 1


def test_another_program_with_the_same_pid_is_another_one():
    usage = Usage(1)
    usage.take(20, [reading(1, 0), reading(2, 1, "a", cpu=50)])
    usage.take(23, [reading(1, 0), reading(2, 1, "b", cpu=1, started=22)])
    assert [(p.name, p.cpu, p.ended) for p in usage.programs() if p.pid == 2] == [("b", 0, None), ("a", 0, 23)]


def told(usage, alerts, times, memory=0, cpu_per_second=0.0, machine=MACHINE):
    found = []
    for at in times:
        usage.take(at, [reading(1, 0), reading(2, 1, "leaky", memory=memory, cpu=at * cpu_per_second)])
        found += alerts.check(usage, machine, Limits(50, 10))
    return [alert.title for alert in found]


def test_a_lot_of_memory_is_told_once_and_not_for_an_instant():
    usage, alerts = Usage(1), Alerts()
    assert told(usage, alerts, (0, 3), 20 * GB) == []
    assert told(usage, alerts, (6, 9, 12), 20 * GB) == ["leaky uses a lot of memory"]
    assert told(usage, alerts, (15, 18, 21), 15 * GB) == []
    assert told(usage, alerts, (24, 27, 30), 20 * GB) == []  # never went well below
    assert told(usage, alerts, (33, 36, 39), 1 * GB) == []
    assert told(usage, alerts, (42, 45, 48), 20 * GB) == ["leaky uses a lot of memory"]


def test_a_core_kept_busy_for_long_is_told():
    usage, alerts = Usage(1), Alerts()
    assert told(usage, alerts, range(0, 600, 3), cpu_per_second=1) == []
    assert told(usage, alerts, range(600, 700, 3), cpu_per_second=1) == ["leaky is still busy"]


def test_a_nearly_full_machine_names_the_biggest_here():
    usage, alerts = Usage(1), Alerts()
    full = Machine(8, 32 * GB, 1 * GB)
    assert told(usage, alerts, (0, 3), 2 * GB, machine=full) == ["The memory is nearly full"]


def _taken(usage, peaks, now, *readings):
    usage.take(now, readings)
    peaks.take(now, usage.running())


def test_the_peaks_are_by_name_and_start_again_once_given():
    usage, peaks = Usage(1), Peaks()
    candide = reading(1, 0, "Candide", memory=5)
    for now, memory in ((0, 10), (6, 90), (12, 20), (18, 20)):
        _taken(usage, peaks, now, candide, reading(2, 1, "clangd", cpu=now, memory=memory, disk=100 + now),
               reading(3, 1, "clangd", memory=1), *([reading(4, 1, "git", memory=999)] if now == 0 else []))
    given = peaks.give()
    assert set(given) == {"Candide", "clangd", TOGETHER}  # git was gone before the second reading
    assert (given["clangd"].memory, given["clangd"].cpu, given["clangd"].disk) == (91, 100, 118)
    assert given[TOGETHER].memory == 96 and peaks.give() == {}
    for now in (24, 36):
        _taken(usage, peaks, now, candide, reading(2, 1, "clangd", cpu=18, memory=30, disk=150))
    assert (peaks.give()["clangd"].memory, usage.running()[1].peak_memory) == (30, 90)


def test_the_disk_of_a_program_never_goes_back_and_candides_own_is_not_told():
    usage = Usage(1)
    usage.take(0, [reading(1, 0, disk=500), reading(2, 1, disk=10), reading(3, 2, disk=90)])
    usage.take(3, [reading(1, 0, disk=600), reading(2, 1, disk=20)])
    assert [p.disk for p in sorted(usage.running(), key=lambda p: p.pid)] == [0, 100]
