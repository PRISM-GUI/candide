"""Where the time of an agent's call goes."""

import threading
import time

from candide.core import call_times
from candide.core.call_times import timed_call, waiting


def test_what_it_waited_for_is_told_apart():
    with timed_call(time.monotonic() - 1.0) as times:
        with waiting("for_the_user"):
            time.sleep(0.2)
        with waiting("in_line"):
            time.sleep(0.1)
        time.sleep(0.05)
    assert 0.2 <= times.for_the_user < 0.9 and 1.1 <= times.in_line < 1.9 and 0.05 <= times.at_work < 0.8


def test_a_quick_call_says_nothing_and_a_long_one_where_its_time_went():
    with timed_call(time.monotonic()) as times:
        pass
    assert times.said == ""
    times.for_the_user, times.at_work = 60.0, 26.0
    assert "86.0 s: 60.0 s waiting for the user, 26.0 s at work" in times.said and "in line" not in times.said


def test_two_calls_do_not_share_their_times():
    seen = []

    def call(seconds):
        with timed_call(time.monotonic()) as times, waiting("in_line"):
            time.sleep(seconds)
        seen.append(times.in_line)

    threads = [threading.Thread(target=call, args=(seconds,)) for seconds in (0.0, 0.3)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert min(seen) < 0.2 and max(seen) >= 0.3


def test_outside_of_a_call_waiting_counts_for_nothing():
    with waiting("in_line"):
        pass
    assert call_times._CALL.get() is None
