"""Read-only desktop and process identity. No input or window-management primitives."""

import ctypes as C
import os
from ctypes import wintypes as W
from dataclasses import dataclass
from pathlib import Path

import psutil

from ..contracts import DockError

USER = C.WinDLL("user32", use_last_error=True)
DWM = C.WinDLL("dwmapi", use_last_error=True)
KERNEL = C.WinDLL("kernel32", use_last_error=True)


def api(lib, name, typ, *args):
    func = getattr(lib, name)
    func.restype = typ
    func.argtypes = args
    return func


class GUI(C.Structure):
    _fields_ = (
        [("size", W.DWORD), ("flags", W.DWORD)]
        + [(n, W.HWND) for n in ("active", "focus", "capture", "menu", "move", "caret")]
        + [("area", W.RECT)]
    )


class InputTick(C.Structure):
    _fields_ = [("size", W.UINT), ("tick", W.DWORD)]


getpid = api(USER, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
visible = api(USER, "IsWindowVisible", W.BOOL, W.HWND)
iconic = api(USER, "IsIconic", W.BOOL, W.HWND)
foreground = api(USER, "GetForegroundWindow", W.HWND)
gui = api(USER, "GetGUIThreadInfo", W.BOOL, W.DWORD, C.POINTER(GUI))
cursor = api(USER, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
at_point = api(USER, "WindowFromPoint", W.HWND, W.POINT)
clip_seq = api(USER, "GetClipboardSequenceNumber", W.DWORD)
clip_owner = api(USER, "GetClipboardOwner", W.HWND)
last_input = api(USER, "GetLastInputInfo", W.BOOL, C.POINTER(InputTick))
frame = api(USER, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
attribute = api(DWM, "DwmGetWindowAttribute", W.LONG, W.HWND, W.DWORD, W.LPVOID, W.DWORD)
get_class = api(USER, "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
title = api(USER, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
above = api(USER, "GetWindow", W.HWND, W.HWND, W.UINT)
style = api(USER, "GetWindowLongW", W.LONG, W.HWND, C.c_int)
enum_cb = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
enum = api(USER, "EnumWindows", W.BOOL, enum_cb, W.LPARAM)
peek = api(USER, "PeekMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
translate = api(USER, "TranslateMessage", W.BOOL, C.POINTER(W.MSG))
dispatch = api(USER, "DispatchMessageW", C.c_ssize_t, C.POINTER(W.MSG))
open_desktop = api(USER, "OpenInputDesktop", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
close_desktop = api(USER, "CloseDesktop", W.BOOL, W.HANDLE)


def pump():
    msg = W.MSG()
    while peek(C.byref(msg), None, 0, 0, 1):
        translate(C.byref(msg))
        dispatch(C.byref(msg))


def pid(h):
    p = W.DWORD()
    if h:
        getpid(h, C.byref(p))
    return p.value


def name(h, fn=get_class):
    buf = C.create_unicode_buffer(256)
    fn(h, buf, len(buf))
    return buf.value


def windows():
    out = []

    @enum_cb
    def visit(h, _):
        out.append(h)
        return True

    if not enum(visit, 0):
        raise DockError("ENUM_FAILED")
    return out


def bounds(h, extended=False):
    r = W.RECT()
    if not (extended and attribute(h, 9, C.byref(r), C.sizeof(r)) == 0) and not frame(
        h, C.byref(r)
    ):
        raise DockError("WINDOW_GONE")
    return (r.left, r.top, r.right, r.bottom)


def cloaked(h):
    v = W.DWORD()
    return attribute(h, 14, C.byref(v), 4) != 0 or bool(v.value)


def covered(h):
    """Geometric proxy, not a pixel measurement."""
    x1, y1, x2, y2 = bounds(h, True)
    seen = set()
    other = above(h, 3)
    while other and other not in seen and len(seen) < 2048:
        seen.add(other)
        if (
            visible(other)
            and not iconic(other)
            and not style(other, -20) & 0x800A0
            and not cloaked(other)
        ):
            left, top, right, bottom = bounds(other, True)
            if left <= x1 and top <= y1 and right >= x2 and bottom >= y2:
                return True
        other = above(other, 3)
    return False


@dataclass(frozen=True)
class Target:
    h: int
    main: int
    pids: frozenset
    born: float
    version: str
    initial: tuple

    def owns(self, w):
        return bool(w and (w == self.h or pid(w) in self.pids))

    def check(self, *, deep=False):
        if pid(self.h) != self.main:
            raise DockError("WINDOW_REPLACED")
        if iconic(self.h):
            raise DockError("WINDOW_MINIMIZED")
        if not visible(self.h) or cloaked(self.h):
            raise DockError("WINDOW_HIDDEN")
        if bounds(self.h) != self.initial:
            raise DockError("WINDOW_CHANGED")
        if deep:
            d = open_desktop(0, False, 1)
            if not d:
                raise DockError("DESKTOP_UNAVAILABLE")
            close_desktop(d)
            if psutil.Process(self.main).create_time() != self.born:
                raise DockError("WINDOW_REPLACED")
            for h in windows():
                if (
                    h != self.h
                    and visible(h)
                    and self.owns(h)
                    and not cloaked(h)
                    and name(h) != "tooltips_class32"
                ):
                    raise DockError("APP_POPUP")


def discover():
    procs = {
        p.pid
        for p in psutil.process_iter(["name"])
        if (p.info["name"] or "").lower() == "gemini.exe"
    }
    found = [
        h
        for h in windows()
        if pid(h) in procs and name(h) == "Chrome_WidgetWin_1" and name(h, title) == "Gemini"
    ]
    if len(found) != 1:
        raise DockError("WINDOW_NOT_UNIQUE", count=len(found))
    h = found[0]
    proc = psutil.Process(pid(h))
    exe = Path(proc.exe())
    base = Path(os.environ["LOCALAPPDATA"]) / "Google" / "Gemini"
    if exe.parent.parent != base or not exe.parent.name.startswith("app-"):
        raise DockError("UNEXPECTED_EXECUTABLE")
    target = Target(
        h, proc.pid, frozenset(procs), proc.create_time(), exe.parent.name[4:], bounds(h)
    )
    target.check(deep=True)
    return target


def input_state(target):
    fore = foreground()
    g = GUI(C.sizeof(GUI))
    point = W.POINT()
    tick = InputTick(C.sizeof(InputTick))
    if not gui(0, C.byref(g)) or not cursor(C.byref(point)) or not last_input(C.byref(tick)):
        raise DockError("INPUT_STATE_UNKNOWN")
    return (
        fore,
        g.focus,
        g.capture,
        (point.x, point.y),
        tick.tick,
        clip_seq(),
        target.owns(at_point(point)),
    )


def foreground_risk(target, state):
    if any(target.owns(h) for h in state[:3]):
        return "USER_TAKEOVER"
    if state[-1]:
        return "POINTER_OVER_GEMINI"
