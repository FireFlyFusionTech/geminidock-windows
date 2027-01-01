"""Opt-in Windows sessions backend. A local operator registers a new, isolated lab first."""

import argparse
import asyncio
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .contracts import DockError
from .db import event, local_dir
from .delivery import check_inputs
from .isolation import Layout
from .lease import lease, mutex
from .managed import SessionDB, SessionQueue
from .recovery import finish
from .service import Service
from .state import claim, latch
from .tracing import Trace, summarize
from .worker import Worker, abandon, noop
from .workspace import guarded


class SessionService(Service):
    descriptions = {
        "dispatch": "向真实 Gemini Windows 任务页派发新会话。仅注册项目，使用固定 request_id。超时先查 status。",
        "followup": "向指定真实会话追问。必须使用原项目、conv_id 和最近已完成的 parent_task_id。",
        "status": "只读查询任务状态及经验证的结果。阻塞时交由本机操作者处理。",
    }


def spawn_worker(db, opts):
    cmd = [
        sys.executable,
        "-B",
        "-P",
        "-X",
        "utf8",
        "-m",
        __package__ + ".sessions",
        "work",
        str(db.home.parent),
        "--refresh",
        opts.refresh,
    ]
    if opts.handoff:
        cmd.append("--handoff")
    return subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def validate_lab(lab):
    if (
        not lab.is_absolute()
        or not re.fullmatch("gd-m[456]-[a-z0-9-]{4,48}", lab.name)
        or local_dir(lab) != lab
    ):
        raise DockError("INVALID_LAB")


def backend(lab):
    validate_lab(lab)
    db = SessionDB(guarded(lab, "private"))
    if db.path.exists():
        if lab.name.startswith("gd-m6-"):
            db.layout = Layout.load(db)
        else:
            with db.tx() as c:
                if c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='boundaries'"
                ).fetchone():
                    raise DockError("LAYOUT_CHANGED")
    return db


@contextmanager
def desktop(db, opts, log):
    from .win.managed import SessionDesktop
    from .win.monitor import Monitor
    from .win.native import covered, discover
    from .win.uia import UIA

    target = discover()
    monitor = Monitor(target)
    try:
        with monitor:
            monitor.check(deep=True)
            uia = UIA(monitor, db.mount, log)
            ui = SessionDesktop(uia, log, opts.refresh, db)
            if db.layout:
                db.layout.validate_mounts(uia.registry())
                from .witness import before_write

                ui.write_gate = lambda: before_write(db, ui)
            ui.stop_file = db.home.parent / "STOP"
            try:
                log(
                    "preflight",
                    state=uia.snapshot().safe_summary(),
                    version=target.version,
                    covered=covered(target.h),
                    refresh=opts.refresh,
                    pid=os.getpid(),
                )
                yield ui
                monitor.check()
            finally:
                ui.close()
    finally:
        log("monitor", **monitor.report)
    if monitor.report.get("reason"):
        raise DockError(monitor.report["reason"])


def initialize(db, opts, log):
    if not opts.project or db.path.exists():
        raise DockError("NEW_LAB_REQUIRED")
    if db.home.parent.name.startswith("gd-m6-"):
        db.layout = Layout.create(db.home.parent, opts.mount, opts.exchange)
    elif getattr(opts, "exchange", None) or getattr(opts, "mount", None):
        raise DockError("M6_REQUIRED")
    paths = []
    for p in opts.project:
        path = local_dir(p)
        if db.layout:
            db.layout.project(p)
        if (
            path != p
            or (not db.layout and db.home.parent not in path.parents)
            or db.home in path.parents
            or path == db.home
        ):
            raise DockError("PROJECT_NOT_ALLOWED")
        if any(path == v or path in v.parents or v in path.parents for v in paths):
            raise DockError("PROJECT_OVERLAP")
        paths.append(path)
    with desktop(db, opts, log) as ui:
        ui.handoff()
        db.initialize()
        if db.layout:
            db.layout.save(db)
        for path in paths:
            db.register("m4", path, account=ui.u.account)
    log("initialized", projects=len(paths))


def execute(db, opts, log, run):
    task = run.t
    review = opts.op == "reconcile"
    if review and task["delivery"] == "NOT_SENT":
        raise DockError("NOT_SUBMITTED")
    if not review and task["stage"] == "QUEUED" and db.clock() >= task["expires"]:
        run.move("FAILED", reason="QUEUE_EXPIRED")
        return
    log("claimed", task_id=run.id, stage=task["stage"], epoch=task["epoch"], review=review)
    try:
        # At FINALIZING, both channels were already proved and committed. Recovery
        # only compares immutable content and completes any missing publication.
        if task["manifest"] is not None and opts.op in ("work", "reconcile"):
            if task["delivery"] != "CONFIRMED" or not task["route"] or not task["answer"]:
                raise DockError("PUBLICATION_CONFLICT")
            finish(run, db.artifacts(task), noop, time.sleep)
            log("local_publication", task_id=run.id)
            return
        with desktop(db, opts, log) as ui:
            if opts.op == "resume-prepared":
                resume_prepared(run, ui)
            elif task["delivery"] != "NOT_SENT":
                ui.for_recovery(task)
            elif task["stage"] == "QUEUED":
                ui.attach(task, handoff=opts.handoff)
            else:
                # With no durable send intent, neither repeat navigation nor recover a draft
                # automatically. A human may already have sent it.
                raise DockError(
                    "PREPARE_INTERRUPTED" if task["stage"] == "PREPARING" else "DRAFT_INTERRUPTED"
                )

            def checkpoint(_):
                if ui.stop_file.exists():
                    raise DockError("OPERATOR_STOP")

            Worker(db, ui=ui, hook=checkpoint).execute(run, read_only=review)
            summarize(SessionQueue(db, "m4"), run.id, log, ui)
    except Exception as exc:
        code = exc.code if isinstance(exc, DockError) else "OBSERVATION_FAILED"
        if run.t["stage"] not in ("FAILED", "COMPLETED", "PAUSED"):
            run.pause(
                code,
                diverged_conv=exc.details.get("diverged_conv")
                if isinstance(exc, DockError)
                else None,
            )
        elif run.t["stage"] != "PAUSED":
            with db.tx(write=True) as c:
                latch(c, code, db.clock())
        if not isinstance(exc, DockError):
            raise
        log("stopped", reason=code, task_id=run.id)


def resume_prepared(run, ui):
    """Continue a verified follow-up after read failure, only before the first edit."""
    t = run.t
    if (
        t["stage"] != "PAUSED"
        or t["reason"] not in ("UIA_UNAVAILABLE", "ROUTE_NOT_STABLE", "PREPARE_INTERRUPTED")
        or t["delivery"] != "NOT_SENT"
        or t["armed_at"] is not None
        or not t["baseline"]
        or not t["parent"]
        or t["last_ready"] != t["parent"]
        or t["binding"] != "bound"
    ):
        raise DockError("NOT_PREPARED")
    check_inputs(run)
    ui.attach_prepared(t)
    with run.transition("PREPARING", expires=run.db.clock() + 120) as (c, now, row):
        if (
            row["pause"] != t["reason"]
            or row["guard"] != t["guard"]
            or c.execute(
                """SELECT 1 FROM events WHERE task_id=? AND event NOT IN
                ('CLAIM','QUEUED','PAUSED','PREFLIGHT_RESUMED','PREPARING','PAGE_RESUMED')""",
                (run.id,),
            ).fetchone()
        ):
            raise DockError("NOT_PREPARED")
        c.execute("UPDATE worker_state SET pause=NULL,guard=guard+1")
        event(c, run.id, now, "PAGE_RESUMED", t["reason"])


def resume_unstarted(run):
    """Operator-only. Only a preflight interruption before PREPARING can re-enter admission."""
    with run.transition("QUEUED", expires=run.db.clock() + 120) as (c, now, t):
        if (
            t["stage"] != "PAUSED"
            or t["guard"] != run.t["guard"]
            or t["pause"] != t["reason"]
            or t["reason"]
            not in (
                "USER_TAKEOVER",
                "INPUT_STATE_UNKNOWN",
                "HANDOFF_REQUIRED",
                "APP_UNAVAILABLE",
                "MONITOR_LOST",
            )
            or t["delivery"] != "NOT_SENT"
            or t["armed_at"] is not None
            or t["baseline"] is not None
            or t["binding"] not in ("provisional", "bound")
            or c.execute(
                """SELECT 1 FROM events WHERE task_id=? AND event NOT IN
                     ('CLAIM','QUEUED','PAUSED','PREFLIGHT_RESUMED')""",
                (run.id,),
            ).fetchone()
            or c.execute(
                """SELECT 1 FROM tasks WHERE task_id<>? AND stage NOT IN
                     ('QUEUED','COMPLETED','ABANDONED','FAILED')""",
                (run.id,),
            ).fetchone()
        ):
            raise DockError("NOT_UNSTARTED")
        c.execute("UPDATE worker_state SET pause=NULL,guard=guard+1")
        event(c, run.id, now, "PREFLIGHT_RESUMED", t["reason"])


def control(db, opts, log):
    if opts.op == "init":
        initialize(db, opts, log)
        return
    if opts.op == "release":
        with desktop(db, opts, log) as ui:
            v = ui.u.snapshot()
            if v.route:
                prev = db.source_page(ui.u.account, v.route)
                ui.source_rows = db.history(prev["task_id"])
                ui.handoff(prev)
            elif opts.handoff:
                ui.handoff()
            else:
                raise DockError("HANDOFF_REQUIRED")
            Worker(db, ui=ui).unpause()
        return
    with lease(db) as token:
        if opts.op in ("abandon", "reconcile", "resume-unstarted", "resume-prepared"):
            run = claim(db, token, specific=opts.task_id)
            if opts.op == "abandon":
                abandon(run, opts.reason)
            else:
                if opts.op == "resume-unstarted":
                    resume_unstarted(run)
                execute(db, opts, log, run)
        else:
            while run := claim(db, token):
                execute(db, opts, log, run)
                opts.handoff = False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "op",
        choices=[
            "init",
            "serve",
            "work",
            "pause",
            "release",
            "reconcile",
            "abandon",
            "resume-unstarted",
            "resume-prepared",
        ],
    )
    parser.add_argument("lab", type=Path)
    parser.add_argument("--project", type=Path, action="append")
    parser.add_argument("--mount", type=Path)
    parser.add_argument("--exchange", type=Path)
    parser.add_argument("--handoff", action="store_true")
    parser.add_argument("--refresh", choices=["off", "bounded"], default="off")
    parser.add_argument("--task-id")
    parser.add_argument("--reason")
    parser.add_argument("--installation")
    parser.add_argument("--restricted", action="store_true")
    opts = parser.parse_args(argv)
    if (
        opts.op in ("reconcile", "abandon", "resume-unstarted", "resume-prepared")
        and not opts.task_id
    ):
        parser.error("--task-id required")
    if sys.platform != "win32":
        parser.error("Windows desktop required")
    try:
        db = backend(opts.lab)
        if opts.op == "serve":
            from .mcp_adapter import serve

            def notify(database):
                return spawn_worker(database, opts)

            queue = SessionQueue(db, "m4")
            if opts.installation:
                from .host import HostService

                service = HostService(queue, notify, opts.installation, opts.restricted)
            elif opts.restricted or opts.lab.name.startswith(("gd-m5-", "gd-m6-")):
                raise DockError("INSTALLATION_REQUIRED")
            else:
                service = SessionService(queue, notify)
            with db.tx() as c:
                pending = c.execute("""SELECT 1 FROM tasks,worker_state WHERE pause IS NULL
                    AND stage NOT IN ('COMPLETED','FAILED','ABANDONED') LIMIT 1""").fetchone()
            if pending:
                service.notify()
            asyncio.run(serve(service, getattr(service, "trace", None)))
            return
        if opts.op == "pause":
            with db.tx(write=True) as c:
                latch(c, "OPERATOR_PAUSE", db.clock())
            return
        with mutex(opts.lab, 125000 if opts.op == "work" else 0, live=True):
            log = Trace(opts.lab)
            try:
                control(db, opts, log)
            except Exception as exc:
                import traceback

                log(
                    "control_error",
                    kind_name=type(exc).__name__,
                    reason=getattr(exc, "code", None),
                    stack=[
                        (Path(f.filename).name, f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)[-6:]
                    ],
                )
                raise
    except DockError as exc:
        print(exc.code, file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
