"""Bounded, non-activating DWM preview for the validated occluded Chromium build."""

import ctypes as C
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes as W

from ..contracts import DockError
from . import native as n


class Class(C.Structure):
    _fields_ = [
        ("style", W.UINT),
        ("callback", C.c_void_p),
        ("extra", C.c_int),
        ("extra2", C.c_int),
        ("instance", W.HANDLE),
        ("icon", W.HANDLE),
        ("cursor", W.HANDLE),
        ("background", W.HANDLE),
        ("menu", W.LPCWSTR),
        ("name", W.LPCWSTR),
    ]


class Properties(C.Structure):
    _fields_ = [
        ("flags", W.DWORD),
        ("destination", W.RECT),
        ("source", W.RECT),
        ("opacity", C.c_ubyte),
        ("visible", W.BOOL),
        ("client", W.BOOL),
    ]


u = n.USER
register = n.api(u, "RegisterClassW", W.ATOM, C.POINTER(Class))
release = n.api(u, "UnregisterClassW", W.BOOL, W.LPCWSTR, W.HANDLE)
module = n.api(n.KERNEL, "GetModuleHandleW", W.HANDLE, W.LPCWSTR)
create = n.api(
    u,
    "CreateWindowExW",
    W.HWND,
    W.DWORD,
    W.LPCWSTR,
    W.LPCWSTR,
    W.DWORD,
    C.c_int,
    C.c_int,
    C.c_int,
    C.c_int,
    W.HWND,
    W.HMENU,
    W.HINSTANCE,
    C.c_void_p,
)
alpha = n.api(u, "SetLayeredWindowAttributes", W.BOOL, W.HWND, W.DWORD, C.c_ubyte, W.DWORD)
show_local = n.api(u, "ShowWindow", W.BOOL, W.HWND, C.c_int)
destroy = n.api(u, "DestroyWindow", W.BOOL, W.HWND)
thumbnail = n.api(n.DWM, "DwmRegisterThumbnail", W.LONG, W.HWND, W.HWND, C.POINTER(W.HANDLE))
update = n.api(n.DWM, "DwmUpdateThumbnailProperties", W.LONG, W.HANDLE, C.POINTER(Properties))
unregister = n.api(n.DWM, "DwmUnregisterThumbnail", W.LONG, W.HANDLE)
CLASS = "TaskListThumbnailWnd"


class Refresh:
    def __init__(self, monitor, mode, log):
        self.monitor = monitor
        self.mode = mode
        self.log = log
        self.spent = 0.0
        self.next_pulse = 0

    @contextmanager
    def window(self, seconds=10):
        self.monitor.check()
        if self.mode == "off":
            yield
            return
        if self.mode != "bounded" or self.monitor.target.version != "1.29.3":
            raise DockError("UNVALIDATED_REFRESH")
        if any(n.visible(h) and n.name(h) in (CLASS, "MultitaskingViewFrame") for h in n.windows()):
            raise DockError("SYSTEM_PREVIEW_BUSY")
        ready, stop = threading.Event(), threading.Event()
        stats = {"duration": 0.0, "ok": False}

        def run():
            wc = Class()
            wc.instance = module(None)
            wc.callback = C.cast(u.DefWindowProcW, C.c_void_p)
            wc.name = CLASS
            w = None
            handle = W.HANDLE()
            registered = register(C.byref(wc))
            started = None
            try:
                if not registered:
                    return
                x = u.GetSystemMetrics(76) - 16
                y = u.GetSystemMetrics(77) - 16
                # NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT, outside virtual bounds.
                w = create(
                    0x080800A0, CLASS, "", 0x80000000, x, y, 1, 1, None, None, wc.instance, None
                )
                if not w or not alpha(w, 0, 0, 2) or not n.style(w, -20) & 0x08000000:
                    return
                if thumbnail(w, self.monitor.target.h, C.byref(handle)):
                    return
                p = Properties(13, W.RECT(0, 0, 1, 1), W.RECT(), 255, 1, 0)
                if update(handle, C.byref(p)):
                    return
                self.monitor.check()
                started = time.monotonic()
                show_local(w, 8)  # SW_SHOWNA, exclusively on our own ephemeral window
                stats["ok"] = bool(n.visible(w) and n.bounds(w)[2] < u.GetSystemMetrics(76))
                ready.set()
                while (
                    time.monotonic() - started < seconds
                    and not self.monitor.shared[1]
                    and not stop.wait(0.01)
                ):
                    n.pump()
            except Exception:
                stats["ok"] = False
            finally:
                ready.set()
                if w:
                    show_local(w, 0)
                    if started is not None:
                        stats["duration"] = round(time.monotonic() - started, 4)
                    n.pump()
                if handle and unregister(handle):
                    stats["ok"] = False
                if w and not destroy(w):
                    stats["ok"] = False
                if registered and not release(CLASS, wc.instance):
                    stats["ok"] = False

        th = threading.Thread(target=run, daemon=True)
        th.start()
        try:
            if not ready.wait(2) or not stats["ok"]:
                raise DockError("REFRESH_UNAVAILABLE")
            self.monitor.check()
            yield
        finally:
            stop.set()
            th.join(2)
            self.log("preview", **stats)
            self.spent += stats["duration"]
            if th.is_alive():
                raise DockError("PREVIEW_STUCK")
        if not stats["ok"]:
            raise DockError("REFRESH_FAILED")

    def pulse(self):
        if self.mode == "off" or time.monotonic() < self.next_pulse or self.spent > 29:
            return
        with self.window(0.9):
            time.sleep(0.65)
        self.next_pulse = time.monotonic() + 5
