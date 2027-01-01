"""Takes the pictures of the manual again: each is Candide itself, doing what the picture shows, on a display of its own.

    python docs/pictures/take.py                     every picture
    python docs/pictures/take.py debugging-stop      this one
    python docs/pictures/take.py --list

On Linux with Xvfb, Pillow, python-xlib, git, uv, a C++ compiler, Meson, clangd and gdb. What each picture shows is in scenes.py, the projects it
shows in demo/. Look at each picture before it is committed."""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import os
import pathlib
import secrets
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback

import psutil
from Xlib import XK, X, display
from Xlib.ext import xtest

HERE = pathlib.Path(__file__).resolve().parent
SCALE = 2  # of the pixels, for the screens that have them
SECONDS = 400
_KEYS = {"ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "enter": "Return", "esc": "Escape", ".": "period", ",": "comma", "_": "underscore"}


def main() -> int:
    sys.path.insert(0, str(HERE))
    from scenes import SCENES

    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("names", nargs="*", choices=[[], *SCENES], metavar="NAME")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--out", type=pathlib.Path, default=HERE)
    parser.add_argument("--jobs", type=int, default=4, help="pictures taken at the same time")
    parser.add_argument("--inside", type=pathlib.Path, help=argparse.SUPPRESS)  # the folder of the one scene this process plays
    args = parser.parse_args()
    if args.list:
        print("\n".join(SCENES))
        return 0
    if args.inside:
        play(SCENES[args.names[0]], args.inside, args.out)
    names = args.names or list(SCENES)
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        taken = list(pool.map(lambda name: take(name, SCENES[name], args.out.resolve()), names))
    failed = [name for name, ok in zip(names, taken) if not ok]
    if failed:
        print("failed:", *failed)
    return len(failed)


def take(name: str, scene, out: pathlib.Path) -> bool:
    """One picture, in a process with a display and a home of its own."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="demo-", ignore_cleanup_errors=True) as folder:
        home = pathlib.Path(folder)
        width, height = (side * SCALE for side in scene.size)
        key = display_key(home)
        try:
            with a_display(width, height, key) as number:
                inside = subprocess.Popen(
                    [sys.executable, __file__, name, "--inside", str(home), "--out", str(out)], env=environment(home, number, key), cwd=home
                )
                try:
                    ok = inside.wait(SECONDS) == 0
                finally:
                    end_programs_of(inside.pid)
                    inside.kill()
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"{name}: {error}", flush=True)
            ok = False
    print(f"{name}: {'taken' if ok else 'FAILED'} in {time.monotonic() - started:.0f} s", flush=True)
    return ok


@contextlib.contextmanager
def a_display(width: int, height: int, key: pathlib.Path):
    """An Xvfb of its own, by its number."""
    reading, writing = os.pipe()
    with os.fdopen(reading) as said:
        try:
            server = subprocess.Popen(
                ["Xvfb", "-displayfd", str(writing), "-screen", "0", f"{width}x{height}x24", "-nolisten", "tcp", "-auth", str(key)],
                pass_fds=[writing],
                stderr=subprocess.DEVNULL,
            )
        finally:
            os.close(writing)
        try:
            number = said.readline().strip() if select.select([said], [], [], 30)[0] else ""
            if not number:
                raise OSError("Xvfb gave no display")
            yield number
        finally:
            server.kill()
            server.wait()


def end_programs_of(pid: int) -> None:
    """The servers, debuggers, terminals and agents that window started: each is in a group of its own."""
    with contextlib.suppress(psutil.NoSuchProcess):
        for program in psutil.Process(pid).children(recursive=True):
            with contextlib.suppress(psutil.NoSuchProcess):
                program.kill()


def display_key(home: pathlib.Path) -> pathlib.Path:
    """Without it, another user of the machine could type in the window. The display has no number yet: an entry without one is for any."""
    cookie = secrets.token_bytes(16)
    any_host = (0xFFFF, b"")
    this_host = (256, socket.gethostname().encode())  # python-xlib does not know the first
    file = home / "display-key"
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as key:
        for family, address in (any_host, this_host):
            key.write(struct.pack(">H", family))
            for field in (address, b"", b"MIT-MAGIC-COOKIE-1", cookie):
                key.write(struct.pack(">H", len(field)) + field)
    return file


def environment(home: pathlib.Path, display: str, key: pathlib.Path) -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if name in ("PATH", "PYTHONPATH", "LANG", "CANDIDE_DATA_DIR", "CANDIDE_CACHE_DIR")}
    real = pathlib.Path.home()
    return {
        **kept,
        "HOME": str(home),
        "DISPLAY": f":{display}",
        "XAUTHORITY": str(key),
        "SDL_VIDEODRIVER": "x11",
        "UV_CACHE_DIR": str(real / ".cache" / "uv"),
        "CARGO_HOME": os.environ.get("CARGO_HOME", str(real / ".cargo")),
        "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(real / ".rustup")),
        "GIT_CONFIG_GLOBAL": str(HERE / "demo" / "gitconfig"),
    }


def play(scene, home: pathlib.Path, out: pathlib.Path) -> None:
    """Never returns: a window that closes would ask what to do with the programs it runs."""
    import prism

    from candide.app import build_window
    from candide.core.core import open_workspace
    from candide.core.trust import Trust, user_settings

    root = None
    if scene.project:
        root = home / scene.project
        root.mkdir()
        if (demo := HERE / "demo" / scene.project).is_dir():
            shutil.copytree(demo, root, dirs_exist_ok=True)
    for prepare in scene.before:
        prepare(root or home)
    if root:
        Trust().trust(root)
    settings = user_settings() / "settings.toml"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(f"zoom = {100 * SCALE}\n{scene.settings}", encoding="utf-8")
    window = scene.window(home) if scene.window else build_window(open_workspace(root))

    def act() -> None:
        try:
            scene.play(Stage(window, root, scene.size))
            save(out / f"{scene.name}.png", scene.crop)
        except BaseException:
            traceback.print_exc()
            with contextlib.suppress(Exception):
                save(out / f"failed-{scene.name}.png", None)
            leave(1)
        leave(0)

    threading.Thread(target=act, daemon=True).start()
    width, height = (side * SCALE for side in scene.size)
    prism.run(window, title=f"Candide - {scene.project}" if scene.project else "Candide", width=width, height=height)
    os._exit(1)


def leave(code: int) -> None:
    end_programs_of(os.getpid())
    os._exit(code)


class Stage:
    """What a scene does to the window, from a thread of its own."""

    def __init__(self, window, root: pathlib.Path | None, size: tuple[int, int]):
        self.window, self.root, self.size = window, root, size
        self._display = display.Display()
        self.point(size[0] * 0.6, size[1] - 2)  # out of the way
        self.until(lambda w: True)

    def do(self, call):
        """What `call(window)` gives, run on the window's thread."""
        done, said = threading.Event(), {}

        def run() -> None:
            try:
                said["value"] = call(self.window)
            except BaseException as error:
                said["error"] = error
            done.set()

        post = getattr(self.window, "_post", None)
        if post is None:
            import prism

            prism.post(run)
        else:
            post(run)
        if not done.wait(60):
            raise TimeoutError("the window does not answer")
        if "error" in said:
            raise said["error"]
        return said["value"]

    def until(self, holds, seconds: float = 90) -> None:
        end = time.monotonic() + seconds
        while not self.do(holds):
            if time.monotonic() > end:
                raise TimeoutError(f"never true: {holds.__code__}")
            time.sleep(0.1)

    def rest(self, seconds: float = 1.0) -> None:
        """What has no state to ask for: colours that come, a list that settles."""
        time.sleep(seconds)

    def menu(self, menu: str, label: str) -> None:
        self.do(lambda w: w._menu_bar._choose(f"{menu}_menu", label))

    def open(self, path: str, line: int | None = None, column: int = 0) -> None:
        """Lines as the margin counts them."""
        self.do(lambda w: w._open(path))
        self.until(lambda w: path in w._documents and w._path == path)
        if line is not None:
            self.caret(path, line, column)

    def open_tab(self, path: str) -> None:
        """A file that is no text: a table, a notebook."""
        self.do(lambda w: w._open(path))
        self.until(lambda w: path in w.open_files.to_list())

    def caret(self, path: str, line: int, column: int = 0) -> None:
        self.do(lambda w: w._documents[path].set_caret(line - 1, column))
        self.until(lambda w: w._documents[path].caret == (line - 1, column))

    def panel(self, name: str) -> None:
        self.do(lambda w: w._reveal_panel(name))

    def dock(self, **panels: tuple[str, int]) -> None:
        """Panels that stay beside the open files: left=("files", 220), by side, each with its size."""
        import prism

        def arranged(w) -> None:
            files = w.open_files.to_list() or ["start"]
            layout = prism.dock_group(*files, active=files.index(w.current_file.value) if w.current_file.value in files else 0)
            width, height = self.size
            for side, (name, size) in panels.items():
                group, rest = prism.dock_group(*name.split()), (height if side == "bottom" else width) - size
                first = side == "left"
                layout = prism.dock_split(*((group, layout) if first else (layout, group)), vertical=side == "bottom", sizes=[size, rest] if first else [rest, size])
            names = {each for name, _size in panels.values() for each in name.split()}
            w.layout.auto_open = ""
            w.layout.closed = [name for name in w.layout.closed if name not in names]
            w.layout.auto_hidden = [entry for entry in w.layout.auto_hidden if entry["name"] not in names]
            w.layout.value = layout
            for name in names:
                w.core.panels.let_in(name)

        self.do(arranged)

    def key(self, *chords: str) -> None:
        """As "ctrl+space" or "b", pressed on the keyboard of the display."""
        for chord in chords:
            codes = [self._display.keysym_to_keycode(XK.string_to_keysym(_KEYS.get(name, name))) for name in chord.split("+")]
            for kind, order in ((X.KeyPress, codes), (X.KeyRelease, codes[::-1])):
                for code in order:
                    xtest.fake_input(self._display, kind, code)
            self._display.flush()
            time.sleep(0.05)

    def point(self, x: float, y: float) -> None:
        """The mouse, in the window's own units."""
        xtest.fake_input(self._display, X.MotionNotify, x=int(x * SCALE), y=int(y * SCALE))
        self._display.flush()
        time.sleep(0.1)

    def click(self, x: float, y: float, button: int = 1) -> None:
        self.point(x, y)
        for kind in (X.ButtonPress, X.ButtonRelease):
            xtest.fake_input(self._display, kind, button)
            self._display.flush()
            time.sleep(0.05)


def save(path: pathlib.Path, crop) -> None:
    """With as few colours as an interface needs."""
    from PIL import Image, ImageGrab

    picture = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
    if crop:
        picture = picture.crop([int(side * SCALE) for side in crop])
    picture = picture.convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    picture.save(path, optimize=True)


if __name__ == "__main__":
    sys.exit(main())
