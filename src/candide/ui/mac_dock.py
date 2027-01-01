"""A project at work with no window, on a Mac: its closed window goes and it leaves the Dock. AppKit does both only while the program
listens to it, which one that waits for its next window does not: the window would stay there, frozen."""

from __future__ import annotations

import ctypes
import sys

_IN_THE_DOCK, _OUT_OF_IT = 0, 1  # NSApplicationActivationPolicyRegular, NSApplicationActivationPolicyAccessory
_LISTENS_SECONDS = 0.3


def enter() -> None:
    """Main thread, before a window."""
    if sys.platform == "darwin":
        _set_policy(_IN_THE_DOCK)


def leave() -> None:
    """Main thread, after the last window."""
    if sys.platform == "darwin" and _set_policy(_OUT_OF_IT):
        _listen()


def _set_policy(policy: int) -> bool:
    """False for a program that is no application yet: it has had no window."""
    objc = ctypes.CDLL("/usr/lib/libobjc.dylib")
    try:
        app = ctypes.c_void_p.in_dll(ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit"), "NSApp")
    except ValueError:
        return False
    if not app.value:
        return False
    objc.sel_registerName.restype, objc.sel_registerName.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
    send = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(("objc_msgSend", objc))
    send(app.value, objc.sel_registerName(b"setActivationPolicy:"), policy)
    return True


def _listen() -> None:
    core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    core.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
    core.CFRunLoopRunInMode(ctypes.c_void_p.in_dll(core, "kCFRunLoopDefaultMode"), _LISTENS_SECONDS, False)
