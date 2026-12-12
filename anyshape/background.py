"""Keep a process of ours out of the Dock and the app switcher: only the window belongs there.

A library that opens a window, even one off screen, first makes its process a regular application
(the graphics library under `render` does, and so do plotting windows), and macOS then shows it as a
blank icon named after the interpreter. Our processes start as background ones, so refusing that one
call keeps them so. The daemon, the render helper and any process that builds a design call `stay()`.
"""
from __future__ import annotations

import sys

_refuse = None  # the runtime keeps only the address, so the function must live as long as the process


def stay() -> None:
    """Idempotent. 2 ms the first time; the geometry kernel loads the same framework anyway."""
    global _refuse
    if sys.platform != "darwin" or _refuse is not None:
        return
    import ctypes
    P = ctypes.c_void_p
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc = ctypes.CDLL("/usr/lib/libobjc.dylib")
    for name, args in (("objc_getClass", [ctypes.c_char_p]), ("sel_registerName", [ctypes.c_char_p]),
                       ("class_getInstanceMethod", [P, P]), ("method_setImplementation", [P, P])):
        getattr(objc, name).restype, getattr(objc, name).argtypes = P, args
    _refuse = ctypes.CFUNCTYPE(ctypes.c_bool, P, P, ctypes.c_long)(lambda *_: True)
    method = objc.class_getInstanceMethod(objc.objc_getClass(b"NSApplication"),
                                          objc.sel_registerName(b"setActivationPolicy:"))
    objc.method_setImplementation(method, ctypes.cast(_refuse, P))
