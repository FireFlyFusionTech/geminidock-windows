"""Transactional task transitions. All worker mutations check the epoch, owner and CAS version."""

from contextlib import contextmanager

from .contracts import DockError, digest
from .db import TERMINAL, event
from .queue import fetch


def latch(c, reason, now):
    c.execute("UPDATE worker_state SET pause=coalesce(pause,?),guard=guard+1", (reason,))
    event(c, None, now, "PAUSE", reason)


def claim(db, token, *, specific=None):
    with db.tx(write=True) as c:
        state = c.execute("SELECT * FROM worker_state").fetchone()
        if (state["owner"], state["epoch"]) != token:
            raise DockError("LOST_LEASE")
        if not specific:
            if state["pause"]:
                return
            row = c.execute("""SELECT task_id FROM tasks WHERE stage NOT IN ('COMPLETED','ABANDONED','FAILED')
                     ORDER BY (stage='QUEUED'),seq LIMIT 1""").fetchone()
            if not row:
                return
            specific = row["task_id"]
        task = fetch(c, specific)
        if task["stage"] in TERMINAL:
            raise DockError("TERMINAL_TASK")
        if task["active"] != specific:
            raise DockError("OCCUPANCY_LOST")
        c.execute(
            "UPDATE tasks SET epoch=?,version=version+1 WHERE task_id=?", (state["epoch"], specific)
        )
        event(c, specific, db.clock(), "CLAIM")
        return Run(db, token, fetch(c, specific))


class Run:
    def __init__(self, db, token, t):
        self.db, self.token, self.t = db, token, t

    @property
    def id(self):
        return self.t["task_id"]

    def validate(self, c, *, writing=False):
        s = c.execute("SELECT * FROM worker_state").fetchone()
        row = fetch(c, self.id)
        if (
            (s["owner"], s["epoch"]) != self.token
            or row["epoch"] != s["epoch"]
            or row["version"] != self.t["version"]
            or row["active"] != self.id
        ):
            raise DockError("LOST_LEASE")
        if writing:
            if s["pause"] or self.t["guard"] != s["guard"]:
                raise DockError("QUEUE_PAUSED")
            if self.db.clock() >= row["expires"]:
                raise DockError("QUEUE_EXPIRED")
            if row["parent"] and (row["last_ready"] != row["parent"] or row["binding"] != "bound"):
                raise DockError("STALE_PARENT")
        return row

    def check_write(self):
        with self.db.tx() as c:
            self.validate(c, writing=True)

    @contextmanager
    def transition(self, stage, *, writing=False, reason=None, **fields):
        with self.db.tx(write=True) as c:
            row = self.validate(c, writing=writing)
            now = self.db.clock()
            yield c, now, row
            fields.update(stage=stage, updated=now, reason=reason)
            assigns = ",".join(f"{key}=?" for key in fields)
            if (
                c.execute(
                    f"""UPDATE tasks SET {assigns},version=version+1
                 WHERE task_id=? AND version=? AND epoch=?""",
                    (*fields.values(), self.id, row["version"], row["epoch"]),
                ).rowcount
                != 1
            ):
                raise DockError("LOST_LEASE")
            if stage in TERMINAL:
                binding, last, turn = row["binding"], row["last_ready"], row["last_turn_hash"]
                if stage == "COMPLETED":
                    binding, last, turn = "bound", self.id, digest(row["answer"])
                elif stage == "ABANDONED" or row["delivery"] != "NOT_SENT":
                    binding = "suspended"
                elif not row["parent"] or reason == "SESSION_LOST":
                    binding = "lost"
                c.execute(
                    """UPDATE sessions SET active=NULL,last_ready=?,binding=?,last_turn_hash=?,
                       revision=revision+1 WHERE conv_id=? AND active=?""",
                    (last, binding, turn, row["conv_id"], self.id),
                )
            event(c, self.id, now, stage, reason)
            c.execute("UPDATE worker_state SET heartbeat=?", (now,))
            after = fetch(c, self.id)
        # Refresh only after COMMIT, never on rollback or ambiguous commit.
        self.t = after

    def move(self, stage, **kw):
        with self.transition(stage, **kw):
            pass

    def pause(self, reason, *, diverged_conv=None, **kw):
        with self.transition("PAUSED", reason=reason, **kw) as (c, now, row):
            if self.db.mode == "sessions" and reason == "SESSION_DIVERGED":
                c.execute(
                    "UPDATE sessions SET binding='suspended',revision=revision+1 WHERE conv_id=? AND account=?",
                    (diverged_conv or row["conv_id"], row["account"]),
                )
            latch(c, reason, now)

    def confirm(self, route):
        with self.transition("WAIT_RESULT", delivery="CONFIRMED") as (c, now, t):
            if t["route"] and t["route"] != route:
                raise DockError("SESSION_NOT_VISIBLE")
            if c.execute(
                "SELECT 1 FROM sessions WHERE account=? AND route=? AND conv_id!=?",
                (t["account"], route, t["conv_id"]),
            ).fetchone():
                raise DockError("ROUTE_CONFLICT")
            c.execute(
                """UPDATE sessions SET route=?,binding='bound',revision=revision+1
                       WHERE conv_id=?""",
                (route, t["conv_id"]),
            )
            c.execute(
                "UPDATE send_intents SET observed=coalesce(observed,?) WHERE task_id=?",
                (now, self.id),
            )
