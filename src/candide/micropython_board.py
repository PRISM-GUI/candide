"""Runs one of the project's files on a MicroPython board, with its folder in the board's sight, or copies files to it.
Started with the Python that has mpremote, which talks to the board; Candide's own modules are not there.
    run PORT FOLDER FILE         the keyboard goes to the program, and being stopped stops it on the board too
    copy PORT FOLDER [LIST]      those of the list, as JSON: [[file, its place on the board], …], the file LIST's or our input's;
                                 the board starts again after"""
import contextlib
import errno
import hashlib
import json
import os
import re
import signal
import sys
import threading

try:
    import termios
    import tty
except ImportError:  # Windows
    termios = tty = None

from mpremote.transport import TransportError
from mpremote.transport_serial import SerialTransport

RESTART = b"\x04"
REMOTE = "/remote/"  # where mpremote shows the folder of the computer


def main(asked, port, folder, *file):
    for number in (signal.SIGTERM, signal.SIGINT, getattr(signal, "SIGHUP", signal.SIGINT)):  # the last: its terminal closed
        signal.signal(number, stopped)
    try:
        board = SerialTransport(port)
    except TransportError as error:
        return say(str(error))
    plain = board.serial
    try:
        return run(board, folder, *file) if asked == "run" else copy(board, folder, listing(*file))
    except KeyboardInterrupt:
        board.serial = plain  # without the folder, which answers no more
        board.enter_raw_repl()  # it starts again: its timers and pins stop too
        board.exit_raw_repl()
        return 130
    except (TransportError, OSError) as error:
        return say("The board does not answer: %s" % error)
    finally:
        plain.close()


def listing(*file):
    """What goes on the board, as JSON: from the file a last argument names, else from our input."""
    if not file:
        return json.load(sys.stdin)
    with open(file[0], "rb") as said:
        return json.load(said)


def stopped(*_):
    raise KeyboardInterrupt


def say(text):
    print(text, file=sys.stderr, flush=True)
    return 1


def run(board, folder, file):
    with open(os.path.join(folder, file), "rb") as source:
        text = source.read()
    board.enter_raw_repl()
    port = board.serial
    board.mount_local(folder)
    beside = [os.path.dirname(file), "lib"] if os.path.isdir(os.path.join(folder, "lib")) else [os.path.dirname(file)]
    board.exec("import sys; sys.path[:0] = %r" % [REMOTE + each for each in beside if each])
    board.exec_raw_no_follow(text)
    threading.Thread(target=keyboard, args=(port,), daemon=True).start()
    with keys_at_once():
        _, error = board.follow(None, show)
    leave(board)
    sys.stderr.write(named(error.decode("utf-8", "replace"), file).replace("\r\n", "\n"))
    return 1 if error else 0


def leave(board):
    """The board forgets the folder of the computer, which would keep it waiting for an answer, and is at its prompt again."""
    board.umount_local()
    board.exit_raw_repl()


def show(data):
    sys.stdout.buffer.write(data.replace(b"\r", b"").replace(b"\x04", b""))
    sys.stdout.buffer.flush()


@contextlib.contextmanager
def keys_at_once():
    """In a terminal the board shows what is typed: the terminal neither shows it too nor keeps it until Enter."""
    if termios is None or not sys.stdin.isatty():
        yield
        return
    before = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    try:
        yield
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, before)


def keyboard(port):
    while typed := os.read(sys.stdin.fileno(), 256):
        port.write(typed.replace(b"\r\n", b"\r").replace(b"\n", b"\r"))


def copy(board, folder, files):
    board.enter_raw_repl()  # it starts again without its main.py: what another program left there is gone
    try:
        return copied(board, folder, files)
    finally:
        board.exit_raw_repl()
        board.serial.write(RESTART)


def copied(board, folder, files):
    made, same = {""}, 0
    for file, place in files:
        with open(os.path.join(folder, file), "rb") as source:
            data = source.read()
        if is_there(board, place, data):
            same += 1
            continue
        for parent in parents(place):
            if parent not in made and not board.fs_exists(parent):
                board.fs_mkdir(parent)
            made.add(parent)
        try:
            board.fs_writefile(place, data)
        except OSError as error:
            return say("The board is full: %s does not fit" % file if error.errno == errno.ENOSPC else "%s is not written: %s" % (file, os.strerror(error.errno)))
        print(file, flush=True)
    if same:
        print("%d %s there already" % (same, "file was" if same == 1 else "files were"), flush=True)
    return 0


def is_there(board, place, data):
    try:
        return board.fs_hashfile(place, "sha256") == hashlib.sha256(data).digest()
    except (TransportError, OSError):  # not there, or a board that has no sha256
        return False


def parents(place):
    parts = place.split("/")[:-1]
    return ["/".join(parts[: count + 1]) for count in range(len(parts))]


def named(error, file):
    return re.sub(r'File "(?:<stdin>|/remote/([^"]*))"', lambda found: 'File "%s"' % (found[1] or file), error)


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
