"""Out-of-context WinEvents plus independent input samples, with a sticky stop latch."""

import ctypes as C
import multiprocessing as mp
import os
import time
from collections import Counter
from ctypes import wintypes as W

from ..contracts import DockError
from . import native as n

CB = C.WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG, W.LONG, W.DWORD, W.DWORD)
install = n.api(
    n.USER, "SetWinEventHook", W.HANDLE, W.DWORD, W.DWORD, W.HANDLE, CB, W.DWORD, W.DWORD, W.DWORD
)
unhook = n.api(n.USER, "UnhookWinEvent", W.BOOL, W.HANDLE)
REASONS = (
    "",
    "USER_TAKEOVER",
    "POINTER_OVER_GEMINI",
    "MONITOR_LOST",
    "CLIPBOARD_INTERFERENCE",
    "WINDOW_CHANGED",
    "INPUT_STATE_UNKNOWN",
    "LAB_FOREGROUND",
    "WINDOW_MINIMIZED",
    "WINDOW_HIDDEN",
    "APP_POPUP",
)
MAX_GAP = 0.30


def latch(shared, code):
    if not shared[1]:
        shared[1] = REASONS.index(code) if code in REASONS else REASONS.index("MONITOR_LOST")


def observe(target, parent, shared, pipe):
    start = time.monotonic()
    stats = Counter()
    events = []
    mine = {parent, os.getpid()}

    def record(name):
        stats[name] += 1
        if len(events) < 160:
            events.append([round(time.monotonic() - start, 4), name])

    @CB
    def on_event(_, what, h, obj, child, thread, tick):
        if what == 3:
            record("foreground_events")
            if target.owns(h):
                record("gem_foreground_events")
                latch(shared, "USER_TAKEOVER")
            if n.pid(h) in mine:
                record("lab_foreground_events")
                latch(shared, "LAB_FOREGROUND")
        elif target.owns(h):
            if what == 0x8005:
                record("gem_object_focus")
            elif what == 8:
                record("gem_capture_events")
                latch(shared, "USER_TAKEOVER")
            elif what == 0x16:
                record("gem_minimize")
                latch(shared, "WINDOW_MINIMIZED")

    hooks = []
    maximum = 0
    first = None
    prior = None
    no_foreground_since = None
    try:
        hooks = [install(x, x, None, on_event, 0, 0, 0) for x in (3, 8, 0x16, 0x8005)]
        if not all(hooks):
            raise DockError("MONITOR_LOST")
        first = n.foreground()
        last = time.monotonic()
        while not shared[2]:
            n.pump()
            now = time.monotonic()
            maximum = max(maximum, now - last)
            if now - last > MAX_GAP:
                latch(shared, "MONITOR_LOST")
            last = now
            if stats["samples"] % 40 == 0:
                try:
                    target.check(deep=True)
                    stats["coverage_checks"] += 1
                    stats["fully_covered"] += int(n.covered(target.h))
                except DockError as exc:
                    record("window_check_failed")
                    latch(shared, exc.code)
            try:
                state = n.input_state(target)
            except DockError as exc:
                record("bad_samples")
                latch(shared, exc.code)
                time.sleep(0.005)
                continue
            stats["samples"] += 1
            # During a switch the foreground HWND can briefly be null. Hooks,
            # GUI focus, capture and pointer checks stay active. No action may
            # pass the guard while the foreground owner is unresolved.
            if not state[0]:
                shared[3] = 1
                stats["empty_foreground_samples"] += 1
                if no_foreground_since is None:
                    no_foreground_since = now
                if now - no_foreground_since >= 0.08:
                    latch(shared, "INPUT_STATE_UNKNOWN")
            else:
                no_foreground_since = None
            for key, w in zip(("foreground", "focus", "capture"), state[:3]):
                if target.owns(w):
                    stats["gem_" + key + "_samples"] += 1
                if n.pid(w) in mine:
                    stats["lab_" + key + "_samples"] += 1
                    latch(shared, "LAB_FOREGROUND")
            if risk := n.foreground_risk(target, state):
                latch(shared, risk)
            if prior:
                for idx, key in enumerate(
                    ("foreground", "focus", "capture", "pointer", "last_input", "clipboard")
                ):
                    if prior[idx] != state[idx]:
                        stats[key + "_changes"] += 1
                if prior[5] != state[5]:
                    owner = n.clip_owner()
                    if target.owns(owner) or n.pid(owner) in mine:
                        record("owned_clipboard_change")
                        latch(shared, "CLIPBOARD_INTERFERENCE")
                    elif owner:
                        record("other_clipboard_change")
                    else:
                        record("unattributed_clipboard_change")
            if not state[5]:
                latch(shared, "INPUT_STATE_UNKNOWN")
            if state[0] and prior and prior[0] == state[0]:
                shared[3] = 0
            prior = state
            shared[0] = time.monotonic_ns()
            if time.monotonic() - start > 900 or not mp.parent_process().is_alive():
                break
            time.sleep(0.004)
    except Exception:
        latch(shared, "MONITOR_LOST")
    finally:
        for handle in hooks:
            if handle:
                unhook(handle)
        pipe.send(
            dict(
                stats=dict(stats),
                timeline=events,
                max_gap_ms=round(maximum * 1000, 2),
                elapsed=round(time.monotonic() - start, 3),
                reason=REASONS[shared[1]],
                hooks_installed=len(hooks) == 4 and all(hooks),
                same_foreground=bool(prior and prior[0] == first),
            )
        )
        pipe.close()


class Monitor:
    def __init__(self, target):
        self.target = target
        ctx = mp.get_context("spawn")
        # Last sample, sticky reason, stop request, foreground unresolved.
        self.shared = ctx.RawArray("q", 4)
        self.pipe, child = ctx.Pipe(duplex=False)
        self.proc = ctx.Process(
            target=observe, args=(target, os.getpid(), self.shared, child), daemon=True
        )
        self.report = {}

    def __enter__(self):
        self.proc.start()
        until = time.monotonic() + 8
        while (
            not self.shared[0]
            and not self.shared[1]
            and self.proc.is_alive()
            and time.monotonic() < until
        ):
            time.sleep(0.02)
        return self

    def check(self, *, deep=False):
        if self.shared[1]:
            raise DockError(REASONS[self.shared[1]])
        if not self.proc.is_alive() or (time.monotonic_ns() - self.shared[0]) > MAX_GAP * 1e9:
            raise DockError("MONITOR_LOST")
        self.target.check(deep=deep)
        state = n.input_state(self.target)
        risk = n.foreground_risk(self.target, state)
        if risk:
            latch(self.shared, risk)
            raise DockError(risk)
        if not state[0] or self.shared[3]:
            raise DockError("INPUT_STATE_UNKNOWN")
        if self.shared[1]:
            raise DockError(REASONS[self.shared[1]])

    def __exit__(self, *args):
        time.sleep(0.45)
        self.shared[2] = 1
        try:
            if self.pipe.poll(4):
                self.report = self.pipe.recv()
        except EOFError:
            pass
        finally:
            self.proc.join(2)
            if self.proc.is_alive():
                self.proc.terminate()
                self.proc.join(2)
            self.pipe.close()
        if not self.report:
            self.report = {"reason": "MONITOR_LOST"}
