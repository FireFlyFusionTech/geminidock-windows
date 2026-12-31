"""Local operator commands for a private M0–M2 simulation."""

import argparse
import json
import re
import sys
from pathlib import Path

from .contracts import DockError, digest, parse
from .db import Database, event
from .queue import Queue, fetch
from .worker import Worker


def inspect_task(db, task_id):
    with db.tx() as c:
        t = fetch(c, task_id)
        return {
            **{
                k: t[k]
                for k in (
                    "task_id",
                    "request_id",
                    "conv_id",
                    "stage",
                    "delivery",
                    "output_state",
                    "reason",
                    "binding",
                    "armed_at",
                    "returned",
                    "observed",
                    "repeat_of",
                    "updated",
                    "pause",
                )
            },
            "marker_hash": digest(t["marker"])[:12],
            "events": [
                dict(row)
                for row in c.execute(
                    """SELECT seq,at,epoch,event,reason
                 FROM events WHERE task_id=? ORDER BY seq""",
                    (task_id,),
                )
            ],
        }


def permit(db, task_id, key):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{8,128}", key):
        raise DockError("INVALID_ARGUMENTS")
    with db.tx(write=True) as c:
        t = fetch(c, task_id)
        finished_first = t["stage"] == "COMPLETED" and not t["parent"]
        # An expired or changed input may require the very same declaration
        # after correction. Never exempt a task that reached UI preparation.
        safe_failure = (
            t["stage"] == "FAILED"
            and t["delivery"] == "NOT_SENT"
            and t["armed_at"] is None
            and t["baseline"] is None
        )
        if not (finished_first or safe_failure) or t["pause"] or t["active"]:
            raise DockError("REPEAT_NOT_ALLOWED")
        if c.execute(
            "SELECT 1 FROM requests WHERE request_id=? UNION SELECT 1 FROM repeat_permits WHERE request_id=?",
            (key, key),
        ).fetchone():
            raise DockError("IDEMPOTENCY_CONFLICT")
        c.execute("INSERT INTO repeat_permits VALUES(?,?,?)", (key, task_id, db.clock() + 120))
        event(c, task_id, db.clock(), "PERMIT_REPEAT", digest(key)[:12])


def command(args):
    db = Database(args.home)
    op = args.op
    if op == "init":
        db.initialize()
    if op in ("init", "register"):
        return {"project_id": db.register(args.profile, args.project), "home": str(db.home)}
    if op == "doctor":
        return {"mode": "simulation", "schema_version": 1, "worker": db.check()}
    if op == "call":
        raw = json.loads(
            sys.stdin.read() if args.json == "-" else Path(args.json).read_text("utf-8-sig")
        )
        import asyncio

        from .service import Service

        return asyncio.run(Service(Queue(db, args.profile)).call(parse(args.tool, raw)))
    if op == "permit-repeat":
        permit(db, args.task_id, args.new_key)
    elif op == "inspect":
        return inspect_task(db, args.task_id)
    elif op in ("reconcile", "resume", "abandon"):
        Worker(db).manage(args.task_id, op, confirm=args.confirm_unsent, reason=args.reason)
        return inspect_task(db, args.task_id)
    else:
        getattr(Worker(db), op)()
    return {"ok": True}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--home", type=Path)
    sub = ap.add_subparsers(dest="op", required=True)
    for name in ("init", "register"):
        p = sub.add_parser(name)
        p.add_argument("--profile", required=True)
        p.add_argument("--project", type=Path, required=True)
    for name in ("doctor", "drain", "pause", "unpause"):
        sub.add_parser(name)
    for name in ("inspect", "reconcile", "resume", "abandon", "permit-repeat"):
        p = sub.add_parser(name)
        p.add_argument("task_id")
        if name == "permit-repeat":
            p.add_argument("new_key")
        elif name != "inspect":
            p.add_argument("--confirm-unsent", action="store_true")
            p.add_argument("--reason")
    p = sub.add_parser("call")
    p.add_argument("--profile", required=True)
    p.add_argument("tool", choices=["dispatch", "status", "followup"])
    p.add_argument("json", help="JSON file or - for stdin")
    try:
        result = command(ap.parse_args())
    except DockError as exc:
        print(json.dumps(exc.payload(), ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, ValueError):
        print("INVALID_LOCAL_INPUT", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
