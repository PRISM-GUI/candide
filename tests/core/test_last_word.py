import threading

from candide.core.last_word import LastWord


def test_only_the_last_of_those_that_wait_is_written_and_a_failure_stops_nothing():
    written, failed, begun, go_on = [], [], threading.Event(), threading.Event()

    def write(what):
        begun.set()
        go_on.wait(5)
        if what == "bad":
            raise OSError("no space left")
        written.append(what)

    word = LastWord(write, failed.append)
    word.put("bad")
    assert begun.wait(5)
    for each in ("one", "two", "three"):
        word.put(each)
    assert not word.close(0.05)  # the disk does not answer
    go_on.set()
    assert word.close(5) and written == ["three"] and [str(error) for error in failed] == ["no space left"]
