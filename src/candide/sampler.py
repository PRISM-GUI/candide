"""Runs a Python program as `python PATH` would, and notes where its time goes: `python sampler.py OUT PATH [args]`, or
`python sampler.py OUT -m MODULE [args]` for a module, or a package that runs.

It runs in the project's Python, whatever is installed there: only the standard library, Python 3.8 or later, and nothing
of Candide's. `python sampler.py OUT --join PID SECONDS` notes a program that runs already, from Python 3.14 on, with the Python it
runs in. In a notebook's kernel, `start_here(OUT)` and `end_here()` note what a cell does, and the processes it starts in
the folder `OUT.processes`. A thread looks at every thread's stack about every 5 ms and gives it the time gone since its last look; so a
C function that keeps the others from running counts for as long as it took. OUT gets a line a stack, from the outside in:
`thread;function (file:first line);... microseconds`. Before them, for each line of code that is of no library, the time while it ran, with what
it called in libraries: `# line file:line microseconds`.

When CANDIDE_PROFILE_PROCESSES names a folder, each Python process the program starts writes the same in a file of it: a copy
made by fork, or another Python, which sampler_start/sitecustomize.py brings here."""

import atexit
import contextlib
import io
import os
import signal
import sys
import threading
import types
from time import perf_counter, sleep, time_ns  # kept: a program may replace those of the module

_EVERY = 0.005
_LEAST_REST = 5  # times what a look cost: a program with many threads is not slowed down more than that
_DEEPEST = 200
_MOST_STACKS = 50000
_MOST_NAMES = 20000
_MOST_LETTERS = 24000000
_WRITE_EVERY = 1.0
_WRITE_SOON = 0.1  # of a Python the program started: Windows ends one at once, so what was last written is all that is kept
_CUT = "..."
_OVER = ".over"  # after the name of OUT: a program that was joined is noted to the end
_ANSWERS = 5.0  # seconds a program has to let us in
_OWN = (lambda: 0).__code__.co_filename
_BEGINS = threading.Thread._bootstrap.__code__
_LIBRARIES = tuple({os.path.join(each, "") for each in (sys.prefix, sys.base_prefix, os.path.dirname(os.__file__))} - {os.sep})
_PACKAGES = ("site-packages", "dist-packages")
_FOLDER = "CANDIDE_PROFILE_PROCESSES"
_LAST = -1000  # of what multiprocessing does at the end of a process
_ASKS = {"start_here", "end_here"}  # what Candide runs before and after a cell is no part of it


class Sampler:
    def __init__(self, out, inside=None, ignored=(), cell_of=None, writing=_WRITE_EVERY):
        """`inside`: {thread: names}, one of which only what runs with these global names counts, and what that calls.
        `cell_of(file)`: what to call the file of a notebook's cell, None for another file. `writing`: the seconds between
        two writings of OUT."""
        self._inside, self._ignored, self._cell_of = inside or {}, set(ignored), cell_of
        self._writing = writing
        self._over = False
        self._out = os.path.abspath(out)
        self._start = os.getcwd()  # the program may go elsewhere, and its files are named from here
        self._process = os.getpid()
        self._stacks = {}
        self._code_lines = {}
        self._seen = {}  # thread: what it ran at the last look
        self._names = {}
        self._files = {}
        self._lock = threading.RLock()  # a signal may come while its thread writes
        self._thread = threading.Thread(target=self._look, name="sampler", daemon=True)
        self._last = perf_counter()

    def start(self):
        self._thread.start()
        with self._lock:  # on a busy machine it has seen this very start
            self._stacks.clear()
            self._code_lines.clear()
            self._seen.clear()
            self._last = perf_counter()

    def _look(self):
        self._ignored.add(threading.get_ident())
        cost, next_write = 0.0, self._last + self._writing
        while True:
            sleep(max(_EVERY, _LEAST_REST * cost))
            if self._over:
                return
            before = perf_counter()
            with self._lock:
                self._note()
            looked = perf_counter()
            _stop_again()
            cost = looked - before
            if looked > next_write:  # for a program that is killed
                self.write()
                done = perf_counter()
                next_write = done + max(self._writing, 20 * (done - looked))

    def _note(self):
        now = perf_counter()
        gone, self._last = now - self._last, now
        seen, self._seen = self._seen, {}
        for thread, frame in sys._current_frames().items():
            if thread != self._thread.ident and thread not in self._ignored:
                stack = self._stack(frame, self._inside.get(thread))
                if stack:
                    self._seen[thread] = stack, self._line(frame)
                # Nothing of the program runs there any more: on a busy machine this look may come long after the end.
                stack, line = self._seen.get(thread) or seen.get(thread) or ((), None)
                self._add(stack, thread, gone)
                if line is not None and (line in self._code_lines or len(self._code_lines) < _MOST_NAMES):
                    self._code_lines[line] = self._code_lines.get(line, 0.0) + gone

    def _add(self, stack, thread, gone):
        if not stack:
            return
        known = threading._active.get(thread)  # not enumerate(): the program may hold its lock
        if known is None and stack[0] == self._name(_BEGINS):  # it begins or ends, for an instant without a name
            return
        key = (_clean(known.name if known is not None else "thread"),) + stack
        if key not in self._stacks and len(self._stacks) >= _MOST_STACKS:
            key = (key[0], "(other stacks)")
        self._stacks[key] = self._stacks.get(key, 0.0) + gone

    def _stack(self, frame, inside=None):
        """From the outside in; the middle of one that is too deep is left out."""
        found, begins = [], 0
        while frame is not None:
            name = self._name(frame.f_code)
            if name:
                found.append(name)
                if frame.f_globals is inside:
                    begins = len(found)
            frame = frame.f_back
        if inside is not None:
            del found[begins:]
        found.reverse()
        if len(found) > _DEEPEST:
            half = _DEEPEST // 2
            found[half:-half] = [_CUT]
        return tuple(found)

    def _line(self, frame):
        """The innermost one that is of no library: `file:line`."""
        while frame is not None:
            file = self._file(frame.f_code)
            if file:
                return "%s:%d" % (file, frame.f_lineno or frame.f_code.co_firstlineno)
            frame = frame.f_back
        return None

    def _file(self, code):
        """"" for one of a library."""
        known = self._files.get(code.co_filename)
        if known is None:
            if len(self._files) >= _MOST_NAMES:
                self._files.clear()
            file = self._place(code.co_filename)
            cell = self._cell_of is not None and self._cell_of(code.co_filename) is not None
            is_library = not cell and (code.co_filename in (_OWN, "") or file.startswith(("<",) + _LIBRARIES) or any(each in file for each in _PACKAGES))
            known = self._files[code.co_filename] = "" if is_library else _clean(file)
        return known

    def _name(self, code):
        """`function (file:first line)`; "" for what the program did not call: this file, and the import machinery."""
        known = self._names.get(id(code))  # two functions of different files can be equal
        if known is None:
            if len(self._names) >= _MOST_NAMES:
                self._names.clear()
            known = self._names[id(code)] = (self._written(code), code)
        return known[0]

    def _written(self, code):
        file = code.co_filename
        if file == _OWN or file.startswith("<frozen importlib") or _ASKS.intersection(code.co_names):
            return ""
        return _clean("%s (%s:%d)" % (getattr(code, "co_qualname", code.co_name), self._place(file), code.co_firstlineno))

    def _place(self, file):
        cell = self._cell_of(file) if self._cell_of is not None else None
        if cell is not None:
            return cell
        return file if file.startswith("<") else os.path.normpath(os.path.join(self._start, file))

    def write(self):
        """All that is known, in one go: who reads OUT never sees half of it."""
        if os.getpid() != self._process:  # a copy of the program, made by fork: its time is not known here
            return
        with self._lock, contextlib.suppress(OSError):  # a full disk is not the program's trouble
            with io.open(self._out + ".new", "w", encoding="utf-8", errors="replace") as file:
                file.writelines(self._lines())
            os.replace(self._out + ".new", self._out)

    def _lines(self):
        """The longest first: those left out when there are too many are the shortest."""
        for line, seconds in sorted(self._code_lines.items(), key=lambda each: each[1], reverse=True):
            yield "# line %s %d\n" % (line, seconds * 1e6)
        size = 0
        for stack, seconds in sorted(self._stacks.items(), key=lambda each: each[1], reverse=True):
            line = "%s %d\n" % (";".join(stack), seconds * 1e6)
            size += len(line)
            if size > _MOST_LETTERS:
                return
            yield line

    def finish(self):
        if os.getpid() != self._process:
            return
        with self._lock:
            self._note()
            self.write()
            self._over = True


_here = None  # what notes the cell that runs, in a kernel
_before = {}  # what the kernel's environment had, while a cell is noted
_follows_copies = False


def start_here(out):
    """In a notebook's kernel, on the thread of the cells. The kernel's own threads do not count, those a cell starts do."""
    global _here, _before
    shell = sys.modules["IPython"].get_ipython()
    named = getattr(shell.compile, "format_code_name", None)  # ("Cell", "In[3]"), from IPython 8 on

    def cell_of(file):
        found = named(file) if named is not None else None
        return found[1] if found else None

    me = threading.get_ident()
    others = set(sys._current_frames()) - {me}
    _here = Sampler(out, inside={me: shell.user_global_ns}, ignored=others, cell_of=cell_of)
    _here.start()
    with contextlib.suppress(OSError):  # no folder, or one somebody else made: the cell alone is noted
        os.mkdir(out + ".processes", 0o700)
        _before = {name: os.environ.get(name) for name in (_FOLDER, "PYTHONPATH")}
        os.environ[_FOLDER] = os.path.abspath(out + ".processes")
        _follow_the_others()
        _follow_the_copies()


def end_here():
    global _here
    while _before:
        name, value = _before.popitem()
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    ended, _here = _here, None
    if ended is not None:
        ended.finish()


def _clean(name):
    """What separates the frames and the lines is not in a name."""
    return " ".join(name.replace(";", ":").split())


_mine = None  # what notes this process


def _note_this_one(out, inside=None, cell_of=None, writing=_WRITE_EVERY):
    global _mine
    _mine = Sampler(out, inside=inside, cell_of=cell_of, writing=writing)
    _mine.start()


def _finish():
    if _mine is not None:
        _mine.finish()


def _on_stop(number, _frame):
    """Stop ends the program where it is, as it would without us, once OUT is written."""
    try:
        _finish()
    finally:
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)


_heard = None  # a pipe where Python writes each signal as it comes: its two ends, and which file each is (on a Mac, not the same)
_to_stop = False
_HIGH = 200  # a Mac allows 256 files


def _hear_stop():
    """A signal that comes just before the main thread waits in C is only acted on once that wait has ended: a Pool, which
    ends its processes with one, would wait for ever. The pipe tells the sampler's thread, which sends it again."""
    global _heard, _to_stop
    if not hasattr(signal, "pthread_kill"):
        return
    ours, _heard, _to_stop = _heard, None, False
    before = signal.set_wakeup_fd(-1)
    if before != -1 and (ours is None or before != ours[1]):  # the program has one of its own
        signal.set_wakeup_fd(before, warn_on_full_buffer=False)
        return
    if ours is not None and _is_pipe(ours):  # the other process's
        os.close(ours[0])
        os.close(ours[1])
    read, write = map(_out_of_the_way, os.pipe())
    for end in (read, write):
        os.set_blocking(end, False)
    signal.set_wakeup_fd(write, warn_on_full_buffer=False)
    _heard = read, write, _files_at(read, write)


def _out_of_the_way(end):
    """At a number the program's next files do not take: it may close this one at any time, and one of its own that took the
    number between the look and the read would lose what is written in it."""
    import fcntl  # not on Windows, where nothing is heard

    with contextlib.suppress(OSError, ValueError):  # fewer files allowed: it stays where it is
        high = fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, _HIGH)
        os.close(end)
        return high
    return end


def _files_at(*ends):
    return [os.fstat(end).st_ino for end in ends]


def _is_pipe(heard):
    """Whether the program has not closed it: its number may be another file's by now."""
    try:
        return _files_at(*heard[:2]) == heard[2]
    except OSError:
        return False


def _stop_again():
    """One look after it was heard: the main thread had the time to act on it."""
    global _to_stop
    if _heard is None or not _is_pipe(_heard):
        return
    if _to_stop and signal.getsignal(signal.SIGTERM) is _on_stop:
        signal.pthread_kill(threading.main_thread().ident, signal.SIGTERM)
    with contextlib.suppress(OSError):  # nothing was heard
        _to_stop = signal.SIGTERM in os.read(_heard[0], 4096)


def _note_until_the_end(out, writing=_WRITE_EVERY):
    atexit.register(_finish)  # first in, last out: after the program's threads and its own atexit
    signal.signal(signal.SIGTERM, _on_stop)
    _note_this_one(out, writing=writing)
    _follow_the_copies()


def _follow_the_copies():
    global _follows_copies
    if not _follows_copies and hasattr(os, "register_at_fork"):
        os.register_at_fork(before=_hold_stop, after_in_parent=_let_stop, after_in_child=_follow_a_copy)
        _follows_copies = True


_masks = {}  # thread that makes a copy: the signals it had blocked


def _hold_stop():
    """While fork works: the copy forgets a signal that comes before it is ready, and a Pool that has ended it waits for ever.
    One that is blocked waits in the system."""
    _masks[threading.get_ident()] = signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGTERM])


def _let_stop():
    mask = _masks.pop(threading.get_ident(), None)
    if mask is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def _new_out():
    return os.path.join(os.environ[_FOLDER], "%d-%d.folded" % (os.getpid(), time_ns()))


def _follow_a_copy():
    """In a process fork has just made."""
    try:
        _note_the_copy()
    finally:
        _let_stop()


def _note_the_copy():
    if _FOLDER not in os.environ:
        if signal.getsignal(signal.SIGTERM) is _on_stop:  # it has nothing to write: it ends as it would without us
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
        return
    with contextlib.suppress(OSError, RuntimeError, ValueError):  # no folder to be in, no thread more: it runs, not noted
        _hear_stop()
        if _here is not None:  # of a kernel, in a cell: there the cell is what is noted
            _note_this_one(_new_out(), dict.fromkeys([threading.get_ident()], *_here._inside.values()), _here._cell_of)
            if signal.getsignal(signal.SIGTERM) == signal.SIG_DFL:  # how a Pool ends its processes
                signal.signal(signal.SIGTERM, _on_stop)
        else:
            _note_this_one(_new_out())
        util = sys.modules.get("multiprocessing.util")
        if util is not None:  # its processes end without atexit
            util.register_after_fork(_mine, lambda mine: util.Finalize(None, mine.finish, exitpriority=_LAST))


def follow_this_one():
    """In a Python the program has just started."""
    if _FOLDER in os.environ:
        with contextlib.suppress(OSError, RuntimeError, ValueError):  # the last: an interpreter within another
            _hear_stop()
            _note_until_the_end(_new_out(), _WRITE_SOON)  # neither atexit nor a signal comes on Windows, where a Pool ends it at once


def _follow_the_others():
    """The Pythons this one starts find sampler_start/sitecustomize.py before their own."""
    if _FOLDER in os.environ:
        start = os.path.join(os.path.dirname(os.path.abspath(_OWN)), "sampler_start")
        os.environ["PYTHONPATH"] = os.pathsep.join([start] + [each for each in [os.environ.get("PYTHONPATH")] if each])


def _program_of(name):
    """The spec of what `python -m name` runs: a module, or the __main__ of a package."""
    import importlib.util  # only now: a program run by its path starts with nothing more than Python loads

    found = importlib.util.find_spec(name)
    if found is None:
        sys.exit("No module named %s" % name)
    if found.submodule_search_locations is None:
        return found
    program = importlib.util.find_spec(name + ".__main__")
    if program is None:
        sys.exit("%s is a package and cannot be run" % name)
    return program


def _run(path, spec=None):
    """Not runpy.run_path: that one forgets the program's `__main__` as soon as its last line ran, while its threads
    and what it registered with atexit still use it."""
    if sys.version_info >= (3, 9):
        path = os.path.abspath(path)  # as Python itself does since then
    main = types.ModuleType("__main__")
    main.__dict__.update(__file__=path, __builtins__=__builtins__, __spec__=spec, __package__=spec and spec.parent)
    if sys.version_info < (3, 14):
        main.__annotations__ = {}  # there from the start, as in a program Python starts
    sys.modules["__main__"] = main
    with io.open(path, "rb") as file:
        code = compile(file.read(), path, "exec", dont_inherit=True)
    exec(code, main.__dict__)


def _say(error):
    """As Python says it, without the frames of this file."""
    trace = error.__traceback__
    while trace is not None and trace.tb_frame.f_code.co_filename == _OWN:
        trace = trace.tb_next
    error.__traceback__ = trace
    sys.excepthook(type(error), error, trace)


def watch(out, seconds, until):
    """In a program that runs already, on its main thread. `until`: after that time (time_ns) nobody waits for it any more."""
    if time_ns() < until:
        threading.Thread(target=_watch, args=(out, seconds), name="sampler's end", daemon=True).start()


def _watch(out, seconds):
    mine = Sampler(out, ignored=[threading.get_ident()])
    mine.start()
    sleep(seconds)
    mine.finish()
    with contextlib.suppress(OSError):
        io.open(out + _OVER, "w").close()


_BRINGS = """import importlib.util as util
found = util.spec_from_file_location("candide_sampler", %r)
sampler = util.module_from_spec(found)
found.loader.exec_module(sampler)
sampler.watch(%r, %r, %r)
"""


def join(out, pid, seconds):
    if not hasattr(sys, "remote_exec"):
        sys.exit("It runs in Python %d.%d: a profiler can join one from 3.14 on" % sys.version_info[:2])
    out, waited = os.path.abspath(out), seconds + _ANSWERS
    mine = os.open(out + ".py", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # the program runs what is in it
    with io.open(mine, "w", encoding="utf-8") as script:
        script.write(_BRINGS % (os.path.abspath(_OWN), out, seconds, time_ns() + int(_ANSWERS * 1e9)))
    try:
        sys.remote_exec(pid, out + ".py")
    except (OSError, RuntimeError) as error:
        os.remove(out + ".py")
        sys.exit("The program was not joined: %s" % error)
    over = perf_counter() + waited
    while perf_counter() < over and not os.path.exists(out + _OVER):
        sleep(0.05)
    if os.path.exists(out + _OVER):  # else the program may still read the script
        os.remove(out + ".py")
        os.remove(out + _OVER)


def main(arguments):
    out, path = arguments[:2]
    module = arguments[2] if path == "-m" else None
    if not getattr(sys.flags, "safe_path", False):  # -P, PYTHONSAFEPATH: neither has the program's folder
        sys.path[0] = os.getcwd() if module else os.path.dirname(os.path.realpath(path))
    spec = _program_of(module) if module else None
    if module:
        path = spec.origin
    sys.argv = [path, *arguments[3:]] if module else arguments[1:]
    _follow_the_others()
    _note_until_the_end(out)
    try:
        _run(path, spec)
    except Exception as error:
        _say(error)
        sys.exit(1)


if __name__ == "__main__":
    if sys.argv[2:3] == ["--join"]:
        join(sys.argv[1], int(sys.argv[3]), float(sys.argv[4]))
        sys.exit()
    if len(sys.argv) < (4 if sys.argv[2:3] == ["-m"] else 3):
        sys.exit("usage: python sampler.py OUT PATH [args], or OUT -m MODULE [args]")
    main(sys.argv[1:])
