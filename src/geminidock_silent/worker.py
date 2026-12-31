"""Single FIFO executor. Desktop writes require an explicitly paired database and adapter."""

import sys
import time

from .contracts import DockError
from .db import Database, event
from .delivery import check_inputs, prepare, submit_once
from .lease import lease
from .receipts import idle, verified_draft
from .recovery import reconcile
from .simulator import Desktop, FakeDesktop
from .state import claim, latch


def noop(_):
    pass


def abandon(run, reason):
    """Local-only operator decision. Never requires a live desktop."""
    if not reason or not reason.strip():
        raise DockError("REASON_REQUIRED")
    with run.transition("ABANDONED", reason="OPERATOR_ABANDONED") as (c, now, row):
        event(c, run.id, now, "ABANDON_REASON", reason[:240])
        if row["stage"] != "QUEUED":
            latch(c, "ABANDONED_REVIEW", now)


class Worker:
    def __init__(self, db, *, ui: Desktop | None = None, hook=noop, sleep=time.sleep):
        self.db = db
        self.ui = ui or FakeDesktop(db.home)
        if getattr(self.ui, "mode", "simulation") != db.mode:
            raise DockError("BACKEND_MISMATCH")
        self.hook = hook
        self.sleep = sleep

    def drain(self, wait_ms=0):
        with lease(self.db, wait_ms) as token:
            while run := claim(self.db, token):
                self.execute(run)

    def execute(self, run, *, read_only=False, manual=False):
        try:
            if self.db.mode != "simulation":
                self.ui.before_action = run.check_write
            t = run.t
            if read_only or t["armed_at"] is not None or t["delivery"] != "NOT_SENT":
                reconcile(
                    run, self.ui, self.hook, self.sleep, restart=True, manual=manual or read_only
                )
                return
            if manual:
                self.resume_draft(run)
            elif t["stage"] in ("QUEUED", "PREPARING"):
                if not prepare(run, self.ui, self.hook, self.sleep):
                    return
            else:
                reconcile(run, self.ui, self.hook, self.sleep, restart=True)
                return
            submit_once(run, self.ui, self.hook)
            reconcile(run, self.ui, self.hook, self.sleep)
        except DockError as exc:
            if exc.code.startswith("STORAGE_") or exc.code == "LOST_LEASE":
                raise
            if (
                exc.code == "SESSION_NOT_VISIBLE"
                and self.db.mode != "sessions"
                and run.t["stage"] == "PREPARING"
                and run.t["route"]
                and run.t["armed_at"] is None
            ):
                page = self.ui.read()
                try:
                    idle(page)
                except DockError as guard:
                    run.pause(guard.code)
                    return
                if page.account == run.t["account"]:
                    run.move("FAILED", reason="SESSION_LOST")
                    return
            run.pause(exc.code, diverged_conv=exc.details.get("diverged_conv"))
        except (OSError, ValueError, KeyError, TypeError):
            run.pause("OBSERVATION_FAILED")
        except Exception as exc:
            # COMError is not an OSError on every Python/COM combination.
            # Keep the portable worker independent of Windows imports.
            if self.db.mode == "simulation" or type(exc).__name__ != "COMError":
                raise
            run.pause("UIA_UNAVAILABLE")

    def pause(self):
        with self.db.tx(write=True) as c:
            latch(c, "OPERATOR_PAUSE", self.db.clock())

    def unpause(self):
        with lease(self.db):
            idle(self.ui.read())
            with self.db.tx(write=True) as c:
                if c.execute("""SELECT 1 FROM tasks WHERE stage NOT IN
                    ('QUEUED','ABANDONED','COMPLETED','FAILED')""").fetchone():
                    raise DockError("UNRESOLVED_TASK")
                c.execute("UPDATE worker_state SET pause=NULL,guard=guard+1")
                event(c, None, self.db.clock(), "UNPAUSE")

    def resume_draft(self, run):
        t = run.t
        if t["reason"] != "DRAFT_INTERRUPTED" or not t["baseline"]:
            raise DockError("DRAFT_NOT_RESUMABLE")
        check_inputs(run)
        verified_draft(t, self.ui.read())
        if self.db.clock() >= t["expires"]:
            raise DockError("QUEUE_EXPIRED")
        with run.transition("DRAFT_VERIFIED") as (c, now, row):
            if (
                row["armed_at"] is not None
                or row["delivery"] != "NOT_SENT"
                or row["pause"] != "DRAFT_INTERRUPTED"
            ):
                raise DockError("DRAFT_NOT_RESUMABLE")
            c.execute("UPDATE worker_state SET pause=NULL,guard=guard+1")
            event(c, run.id, now, "MANUAL_RESUME")

    def manage(self, task_id, command, *, reason=None, confirm=False):
        with lease(self.db) as token:
            run = claim(self.db, token, specific=task_id)
            t = run.t
            if command == "abandon":
                abandon(run, reason)
                return
            if command not in ("reconcile", "resume") or t["stage"] == "QUEUED":
                raise DockError("INVALID_ACTION")
            if command == "resume" and t["delivery"] == "NOT_SENT" and not confirm:
                raise DockError("CONFIRM_DRAFT_REQUIRED")
            self.execute(run, read_only=command == "reconcile", manual=command == "resume")


def main():
    try:
        Worker(Database(sys.argv[1])).drain(wait_ms=5000)
    except DockError as exc:
        if exc.code != "WORKER_BUSY":
            print(exc.code, file=sys.stderr)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
