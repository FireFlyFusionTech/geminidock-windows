"""Independent Windows observer. One short-lived, opt-in write window per lab."""

import argparse
import json
import mmap
import os
import secrets
import struct
import time
from pathlib import Path

from .contracts import DockError, digest, encode
from .db import identity
from .lease import mutex
from .workspace import guarded

FRAME = struct.Struct("<QQQQ")  # observer nonce, monotonic sample time, target HWND, owner PID
LIMIT_NS = 250_000_000


def channel(lab):
    return mmap.mmap(-1, FRAME.size, tagname="Local\\GDSObserver." + digest(str(lab).casefold()))


def require_frame(raw, *, expected=None, hwnd=None):
    token, tick, window, pid = FRAME.unpack(raw)
    if not (token and pid and window and 0 <= time.monotonic_ns() - tick <= LIMIT_NS):
        raise DockError("WITNESS_OFFLINE")
    if (expected is not None and token != expected) or (hwnd and hwnd != window):
        raise DockError("WITNESS_CHANGED")
    return token


def current(lab, **kw):
    if guarded(lab, "STOP").exists():
        raise DockError("OPERATOR_STOP")
    with channel(lab) as view:
        return require_frame(view[:], **kw)


def before_write(db, ui):
    """Keep a stale or replaced supervisor from authorizing the next UIA action."""
    from .setup import Workspace, read_approval

    lab = db.home.parent
    plan = read_approval(lab, ui.t["request_id"])
    Workspace(lab).active(plan["installation"])
    if (
        plan.get("request_hash") != ui.t["request_hash"]
        or type(plan.get("witness")) is not int
        or plan["witness"] <= 0
    ):
        raise DockError("REQUEST_NOT_APPROVED")
    db.layout.validate_mounts(ui.u.registry())
    db.layout.project(ui.t["path"])
    if identity(Path(ui.t["path"])) != ui.t["identity"]:
        raise DockError("PROJECT_CHANGED")
    frozen = json.loads(ui.t["inputs"])
    if frozen:
        if plan.get("input_hash") != digest(frozen):
            raise DockError("APPROVED_INPUT_CHANGED")
        if ui.t["armed_at"] is not None:
            db.artifacts(ui.t).check_inputs(ui.t, copy=False)
    token = current(lab, expected=plan["witness"], hwnd=ui.watch.target.h)
    ui.log("witness", token=token)


def observe(lab, seconds):
    from .sessions import backend
    from .win.monitor import Monitor
    from .win.native import discover

    db = backend(lab)
    if not db.layout:
        raise DockError("M6_REQUIRED")
    db.layout.check()
    run = secrets.randbits(62) + 1
    stop = guarded(lab, f"admin/end-{run}")
    dst = guarded(lab, f"evidence/witness-{run}.jsonl")

    def log(event, **fields):
        data = encode(dict(event=event, token=run, wall=time.time(), pid=os.getpid(), **fields))
        with dst.open("a", encoding="utf-8") as f:
            print(data, file=f, flush=True)
        if event != "pulse":
            print(data, flush=True)

    with mutex(lab / "evidence"), channel(lab) as region:
        watch = Monitor(discover())
        try:
            with watch:
                watch.check(deep=True)
                start = time.monotonic()
                log("start", observer=watch.proc.pid, version=watch.target.version, seconds=seconds)
                pulse = 0
                while time.monotonic() - start < seconds and not stop.exists():
                    if not watch.proc.is_alive() or watch.shared[1] or (lab / "STOP").exists():
                        break
                    stamp = watch.shared[0]
                    raw = FRAME.pack(run, stamp, watch.target.h, os.getpid())
                    require_frame(raw)
                    region[:] = raw
                    now = time.monotonic()
                    if now >= pulse:
                        log("pulse", age_ms=round((time.monotonic_ns() - stamp) / 1e6, 2))
                        pulse = now + 1
                    time.sleep(0.02)
                region[:] = bytes(FRAME.size)
        finally:
            region[:] = bytes(FRAME.size)
            log("end", report=watch.report)
        if not watch.report or watch.report.get("reason"):
            raise DockError(watch.report.get("reason") or "MONITOR_LOST")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("lab", type=Path)
    p.add_argument("--seconds", type=int, default=720)
    p.add_argument("--end", type=int)
    args = p.parse_args()
    if args.end:
        guarded(args.lab, f"admin/end-{args.end}").touch(exist_ok=True)
    elif 1 <= args.seconds <= 860:
        observe(args.lab, args.seconds)
    else:
        p.error("expected 1-860 seconds")
