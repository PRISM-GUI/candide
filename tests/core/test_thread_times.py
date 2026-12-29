import os
import shutil
import subprocess
import sys
import time

import pytest

from candide.core.thread_times import Thread, Watch, children_of, reason

NANOSECONDS = 1_000_000_000


def _thread(proc, pid, tid, name, state, wchan, ran, queued):
    """A task folder as Linux makes it: `ran` and `queued` in nanoseconds."""
    folder = proc / str(pid) / "task" / str(tid)
    folder.mkdir(parents=True, exist_ok=True)
    # The kernel writes "\n" there, whatever the system: `name` is read back as it is.
    (folder / "comm").write_text(f"{name}\n", encoding="utf-8", newline="\n")
    (folder / "stat").write_text(f"{tid} ({name}) {state} {pid} 1024 0 0 0\n", encoding="utf-8", newline="\n")
    (folder / "wchan").write_text(wchan, encoding="utf-8", newline="\n")  # the kernel writes no newline there
    (folder / "schedstat").write_text(f"{int(ran * NANOSECONDS)} {int(queued * NANOSECONDS)} 12 4\n", encoding="utf-8", newline="\n")


def _process(proc, pid, parent, command, name="perf"):
    """A process folder, with the name the kernel gives it and the command line it was started with."""
    folder = proc / str(pid)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "comm").write_text(f"{name}\n", encoding="utf-8", newline="\n")
    (folder / "stat").write_text(f"{pid} ({name}) S {parent} 1024 0 0 0\n", encoding="utf-8", newline="\n")
    (folder / "cmdline").write_bytes(b"\0".join(os.fsencode(each) for each in command) + b"\0")


@pytest.mark.parametrize(
    ("state", "wchan", "said"),
    [
        ("R", "futex_do_wait", ""),
        ("R", "0", ""),
        ("S", "futex_do_wait", "a lock or another thread"),
        ("S", "futex_wait_queue_me", "a lock or another thread"),
        ("S", "hrtimer_nanosleep", "a pause it asked for"),
        ("S", "do_nanosleep", "a pause it asked for"),
        ("S", "do_wait", "another program"),
        ("S", "do_waiter", "something else"),
        ("S", "poll_schedule_timeout.constprop.0", "an event"),
        ("S", "do_select", "an event"),
        ("S", "pipe_read", "data from another program or the network"),
        ("S", "tcp_recvmsg", "data from another program or the network"),
        ("S", "unix_stream_read_generic", "data from another program or the network"),
        ("S", "n_tty_read", "the terminal"),
        ("S", "folio_wait_bit_common", "the disk"),
        ("S", "jbd2_log_wait_commit", "the disk"),
        ("D", "some_symbol_of_a_driver", "the disk"),
        ("D", "futex_do_wait", "a lock or another thread"),
        ("S", "0", "something else"),
        ("S", "", "something else"),
    ],
)
def test_what_a_thread_waits_for(state, wchan, said):
    assert reason(state, wchan) == said


def test_the_time_each_thread_ran_was_ready_and_waited(tmp_path):
    proc = tmp_path / "proc"
    _thread(proc, 1234, 1001, "holder", "R", "0", 0.25, 0.50)
    _thread(proc, 1234, 1002, "waiter", "S", "futex_do_wait", 0.25, 0.25)
    _thread(proc, 1234, 1003, "sleeper", "S", "hrtimer_nanosleep", 0.25, 0.50)
    _thread(proc, 1234, 1004, "poller", "S", "poll_schedule_timeout.constprop.0", 0.25, 0.50)
    watch = Watch(lambda: [1234], proc=proc)
    watch.look(0.0)
    _thread(proc, 1234, 1001, "holder", "R", "0", 1.50, 1.25)
    _thread(proc, 1234, 1002, "waiter", "S", "futex_wait_queue_me", 0.50, 0.50)
    _thread(proc, 1234, 1004, "poller", "S", "futex_do_wait", 0.50, 1.00)
    shutil.rmtree(proc / "1234" / "task" / "1003")  # that thread ended
    watch.look(2.0)
    assert watch.stop() == (
        Thread("waiter", 1, 0.25, 0.25, 1.50, "a lock or another thread"),
        Thread("poller", 1, 0.25, 0.50, 1.25, "an event"),  # the first reason it had, both being as many
        Thread("holder", 1, 1.25, 0.75, 0.00, ""),  # it ran and was ready to run all the time
        Thread("sleeper", 1, 0.00, 0.00, 0.00, ""),  # seen once: no time to tell
    )


def test_a_thread_that_begins_while_one_looks_has_all_its_time_and_one_that_ended_no_more(tmp_path):
    proc = tmp_path / "proc"
    watch = Watch(lambda: [1234], proc=proc)
    watch.look(0.0)
    _thread(proc, 1234, 1001, "worker", "S", "futex_do_wait", 0.25, 0.50)
    watch.look(1.0)
    _thread(proc, 1234, 1001, "worker", "S", "futex_do_wait", 0.50, 0.50)
    watch.look(2.0)
    _thread(proc, 1234, 1001, "worker", "Z", "0", 0.50, 0.50)
    watch.look(9.0)
    assert watch.stop() == (Thread("worker", 1, 0.50, 0.50, 0.75, "a lock or another thread"),)


def test_a_thread_named_with_a_bracket_and_spaces(tmp_path):
    proc = tmp_path / "proc"
    _thread(proc, 7, 71, "my worker ) (", "S", "futex_do_wait", 0.0, 0.0)
    watch = Watch(lambda: [7], proc=proc)
    watch.look(0.0)
    assert [thread.name for thread in watch.stop()] == ["my worker ) ("]


def test_the_threads_of_one_name_are_added_together(tmp_path):
    proc = tmp_path / "proc"
    _thread(proc, 9, 91, "worker", "S", "futex_do_wait", 0.0, 0.0)
    _thread(proc, 9, 92, "worker", "S", "futex_do_wait", 0.0, 0.0)
    watch = Watch(lambda: [9], proc=proc)
    watch.look(0.0)
    _thread(proc, 9, 91, "worker", "S", "futex_do_wait", 0.50, 0.0)
    _thread(proc, 9, 92, "worker", "S", "futex_do_wait", 0.50, 0.0)
    watch.look(2.0)
    assert watch.stop() == (Thread("worker", 2, 1.00, 0.00, 3.00, "a lock or another thread"),)


def test_a_program_that_made_hundreds_of_threads_has_the_new_ones_followed(tmp_path):
    proc = tmp_path / "proc"
    watch = Watch(lambda: [9], proc=proc)
    for number in range(400):
        _thread(proc, 9, number, "short", "R", "0", 0.25, 0.0)
        watch.look(float(number))
        shutil.rmtree(proc / "9" / "task" / str(number))
    assert [thread.count for thread in watch.stop()] == [400]


def test_a_program_that_starts_late_is_seen_at_the_next_look(tmp_path):
    proc, found = tmp_path / "proc", iter([[], [9], [9]])
    _thread(proc, 9, 91, "short", "S", "do_wait", 0.0, 0.0)
    watch = Watch(lambda: next(found), proc=proc)
    for now in (0.0, 0.02, 0.10):
        watch.look(now)
    assert [thread.waited for thread in watch.stop()] == [pytest.approx(0.08)]


def test_a_thread_that_goes_leaves_the_others(tmp_path):
    proc = tmp_path / "proc"
    _thread(proc, 3, 31, "gone", "S", "futex_do_wait", 0.0, 0.0)
    watch = Watch(lambda: [3], proc=proc)
    watch.look(0.0)
    shutil.rmtree(proc / "3" / "task" / "31")
    watch.look(1.0)
    assert watch.stop() == (Thread("gone", 1, 0.00, 0.00, 0.00, ""),)


def test_a_file_that_cannot_be_read_passes_that_thread_over(tmp_path):
    proc = tmp_path / "proc"
    _thread(proc, 5, 51, "read", "S", "futex_do_wait", 0.0, 0.0)
    _thread(proc, 5, 52, "half", "S", "futex_do_wait", 0.0, 0.0)
    (proc / "5" / "task" / "52" / "schedstat").write_text("nothing\n", encoding="utf-8")
    watch = Watch(lambda: [5], proc=proc)
    watch.look(0.0)
    assert [thread.name for thread in watch.stop()] == ["read"]


def test_the_programs_that_descend_from_the_one_that_holds_the_data(tmp_path):
    proc, data = tmp_path / "proc", tmp_path / "profile-1.perf"
    _process(proc, 100, 1, ["/usr/bin/perf", "record", "-o", str(data)])
    _process(proc, 200, 100, ["/usr/bin/perf", "stat", "-o", str(tmp_path / "profile-1.counts")])
    _process(proc, 300, 200, ["/p/build/prog", "--fast"], name="prog")
    _process(proc, 400, 1, ["/p/other"], name="other")
    _process(proc, 500, 1, ["/usr/bin/perf", "record", "-o", str(tmp_path / "profile-2.perf")])
    assert children_of(data, proc=proc) == [300]  # not perf itself, which runs the program
    assert children_of(tmp_path / "nothing-holds-this.perf", proc=proc) == []


@pytest.mark.skipif(sys.platform != "linux", reason="the kernel of Linux writes /proc")
def test_a_program_that_sleeps_waited_for_its_pause():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
    try:
        watch = Watch(lambda: [child.pid])
        watch.start()
        time.sleep(0.7)
        found = watch.stop()
    finally:
        child.kill()
        child.communicate()
    assert len(found) == 1
    (thread,) = found
    assert thread.waited > 0.1 and thread.mostly == "a pause it asked for"
