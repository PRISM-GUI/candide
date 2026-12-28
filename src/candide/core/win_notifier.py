"""Windows' notifications with nothing to install: an icon beside the clock says them, and Windows shows what it says as
a notification of its own. The icon stays while a click is waited for: Windows tells it, and brings the program that was
clicked to the front when it asks. https://learn.microsoft.com/en-us/windows/win32/shell/notification-area"""

from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import NamedTuple, Protocol

_LOGGER = logging.getLogger(__name__)
_KEPT_SECONDS = 600  # a click is waited for that long
_LOOK_SECONDS = 0.25
_END_SECONDS = 2.0


class Note(NamedTuple):
    title: str
    text: str
    clicked: Callable[[], None]
    missed: Callable[[], None]  # Windows did not take it


class Icon(Protocol):
    """All its functions are for the thread that made it."""

    def show(self, title: str, text: str) -> bool: ...
    def clicked(self, seconds: float) -> bool:
        """Waits at most that long."""

    def hide(self) -> None: ...
    def close(self) -> None: ...


class WinNotifier:
    """One icon, and the thread that has it. `notify` and `close` are for any thread."""

    def __init__(self, make_icon: Callable[[], Icon] | None = None):
        self._make_icon = make_icon or TrayIcon
        self._notes: queue.SimpleQueue[Note | None] = queue.SimpleQueue()
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def notify(self, note: Note) -> None:
        with self._lock:
            if self._closed.is_set():
                return
            self._notes.put(note)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="candide-notify", daemon=True)
                self._thread.start()

    def close(self) -> None:
        """Waits for the icon to go: one whose program ended stays there until the pointer passes over it."""
        with self._lock:
            self._closed.set()
            self._notes.put(None)
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(_END_SECONDS)

    def _work(self) -> None:
        try:
            icon = self._make_icon()
        except OSError:
            self._miss_all()
            return
        try:
            while (note := self._next()) is not None:
                while note is not None:
                    note = self._follow(icon, note)
        finally:
            icon.close()

    def _next(self) -> Note | None:
        return None if self._closed.is_set() else self._notes.get()

    def _miss_all(self) -> None:
        while (note := self._next()) is not None:
            self._called(note.missed)

    def _called(self, callback: Callable[[], None]) -> None:
        """The caller's own, which may fail: the icon goes on serving the notes after it."""
        try:
            callback()
        except Exception:
            _LOGGER.exception("a note's own failed")

    def _follow(self, icon: Icon, note: Note) -> Note | None:
        """Until it is clicked or too old; or a newer one takes its place, which is given back.
        simplify: a click on an older one that is still listed counts for the newest: there is one icon."""
        shown = icon.show(note.title, note.text)
        if not shown:
            self._called(note.missed)
        until = time.monotonic() + _KEPT_SECONDS
        while shown and time.monotonic() < until and not self._closed.is_set():
            if not self._notes.empty():
                return self._notes.get()
            if icon.clicked(_LOOK_SECONDS):
                self._called(note.clicked)
                break
        icon.hide()
        return None


_NIM_ADD, _NIM_MODIFY, _NIM_DELETE = 0, 1, 2
_NIF_MESSAGE, _NIF_ICON, _NIF_TIP, _NIF_INFO = 0x01, 0x02, 0x04, 0x10
_NIIF_INFO, _NIIF_RESPECT_QUIET_TIME = 0x01, 0x80
_WM_LBUTTONUP, _WM_APP, _WM_USER = 0x0202, 0x8000, 0x0400
_NOTE_CLICKED = _WM_USER + 5  # NIN_BALLOONUSERCLICK
_ICON_SAYS = _WM_APP + 1  # the message the icon's own window gets
_WS_POPUP = 0x80000000
_QS_ALLINPUT, _PM_REMOVE = 0x04FF, 0x0001
_STOCK_ICON = 32512  # IDI_APPLICATION


# The types of Windows, by their sizes: ctypes.wintypes has them too, but its WCHAR has another size on other systems.
_Handle, _Long, _Word, _Text = ctypes.c_void_p, ctypes.c_int32, ctypes.c_uint32, ctypes.c_wchar_p
_Param = ctypes.c_ssize_t


class _Guid(ctypes.Structure):
    _fields_ = [("data1", _Word), ("data2", ctypes.c_uint16), ("data3", ctypes.c_uint16), ("data4", ctypes.c_uint8 * 8)]


class _IconData(ctypes.Structure):
    """NOTIFYICONDATAW."""

    _fields_ = [
        ("size", _Word),
        ("window", _Handle),
        ("id", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("message", ctypes.c_uint32),
        ("icon", _Handle),
        ("tip", ctypes.c_uint16 * 128),
        ("state", _Word),
        ("state_mask", _Word),
        ("info", ctypes.c_uint16 * 256),
        ("version", ctypes.c_uint32),
        ("info_title", ctypes.c_uint16 * 64),
        ("info_flags", _Word),
        ("guid", _Guid),
        ("balloon_icon", _Handle),
    ]


def put_text(field: ctypes.Array, text: str) -> None:
    """As UTF-16 that ends with a NUL, cut to what fits, never in the middle of a character."""
    units = text.encode("utf-16-le", "replace")[: 2 * (len(field) - 1)]
    kept = units.decode("utf-16-le", "ignore").encode("utf-16-le")
    ctypes.memset(field, 0, ctypes.sizeof(field))
    ctypes.memmove(field, kept, len(kept))


class _Message(ctypes.Structure):
    """MSG."""

    _fields_ = [
        ("window", _Handle), ("message", ctypes.c_uint32), ("wparam", ctypes.c_size_t), ("lparam", _Param),
        ("time", _Word), ("x", _Long), ("y", _Long),
    ]


class TrayIcon:
    """The real one. It speaks to a window, so it has one, never shown. OSError where it cannot be made."""

    def __init__(self) -> None:
        self._user32, self._shell32, self._kernel32 = _dlls()
        self._clicked = False
        self._shown = False
        self._procedure = _procedure_type()(self._heard)  # Windows keeps its address: it must live as long
        self._class = f"CandideNotes{id(self):x}"
        self._module = self._kernel32.GetModuleHandleW(None)
        described = _window_class()(procedure=self._procedure, module=self._module, name=self._class)
        if not self._user32.RegisterClassW(ctypes.byref(described)):
            raise ctypes.WinError(ctypes.get_last_error())
        self._window = self._user32.CreateWindowExW(0, self._class, "Candide", _WS_POPUP, 0, 0, 0, 0, None, None, self._module, None)
        if not self._window:
            error = ctypes.get_last_error()
            self._user32.UnregisterClassW(self._class, self._module)
            raise ctypes.WinError(error)

    def show(self, title: str, text: str) -> bool:
        self._clicked = False
        data = self._data(_NIF_MESSAGE | _NIF_ICON | _NIF_TIP | _NIF_INFO)
        data.message = _ICON_SAYS
        data.icon = self._user32.LoadIconW(None, _STOCK_ICON)
        data.info_flags = _NIIF_INFO | _NIIF_RESPECT_QUIET_TIME
        put_text(data.tip, "Candide")
        put_text(data.info_title, title)
        put_text(data.info, text)
        self._shown = bool(self._shell32.Shell_NotifyIconW(_NIM_MODIFY if self._shown else _NIM_ADD, ctypes.byref(data)))
        return self._shown

    def clicked(self, seconds: float) -> bool:
        self._user32.MsgWaitForMultipleObjects(0, None, False, int(seconds * 1000), _QS_ALLINPUT)
        message = _Message()
        while self._user32.PeekMessageW(ctypes.byref(message), None, 0, 0, _PM_REMOVE):
            self._user32.DispatchMessageW(ctypes.byref(message))
        return self._clicked

    def hide(self) -> None:
        if self._shown:
            self._shell32.Shell_NotifyIconW(_NIM_DELETE, ctypes.byref(self._data(0)))
            self._shown = False

    def close(self) -> None:
        self.hide()
        self._user32.DestroyWindow(self._window)
        self._user32.UnregisterClassW(self._class, self._module)

    def _data(self, flags: int) -> _IconData:
        return _IconData(size=ctypes.sizeof(_IconData), window=self._window, id=1, flags=flags)

    def _heard(self, window: int, message: int, wparam: int, lparam: int) -> int:
        if message == _ICON_SAYS:
            self._clicked = self._clicked or lparam & 0xFFFF in (_NOTE_CLICKED, _WM_LBUTTONUP)
            return 0
        return self._user32.DefWindowProcW(window, message, wparam, lparam)


def _procedure_type():
    return ctypes.WINFUNCTYPE(_Param, _Handle, ctypes.c_uint32, ctypes.c_size_t, _Param)


def _window_class():
    """WNDCLASSW."""

    class WindowClass(ctypes.Structure):
        _fields_ = [
            ("style", ctypes.c_uint32), ("procedure", _procedure_type()), ("class_extra", ctypes.c_int),
            ("window_extra", ctypes.c_int), ("module", _Handle), ("icon", _Handle), ("cursor", _Handle),
            ("background", _Handle), ("menu", _Text), ("name", _Text),
        ]

    return WindowClass


def _dlls():
    """Loaded for this file alone: what is said of their functions here holds for nobody else's."""
    user32, shell32, kernel32 = (ctypes.WinDLL(name, use_last_error=True) for name in ("user32", "shell32", "kernel32"))
    pointer, number = ctypes.c_void_p, ctypes.c_uint32
    for library, name, result, *arguments in (
        (kernel32, "GetModuleHandleW", _Handle, _Text),
        (user32, "RegisterClassW", ctypes.c_uint16, pointer),
        (user32, "UnregisterClassW", _Long, _Text, _Handle),
        (user32, "CreateWindowExW", _Handle, _Word, _Text, _Text, _Word, *[ctypes.c_int] * 4, _Handle, _Handle, _Handle, pointer),
        (user32, "DestroyWindow", _Long, _Handle),
        (user32, "DefWindowProcW", _Param, _Handle, number, ctypes.c_size_t, _Param),
        (user32, "LoadIconW", _Handle, _Handle, _Handle),
        (user32, "MsgWaitForMultipleObjects", _Word, _Word, pointer, _Long, _Word, _Word),
        (user32, "PeekMessageW", _Long, pointer, _Handle, number, number, number),
        (user32, "DispatchMessageW", _Param, pointer),
        (shell32, "Shell_NotifyIconW", _Long, _Word, pointer),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return user32, shell32, kernel32
