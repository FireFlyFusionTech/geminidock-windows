"""Admission, identity, session reservation and profile-scoped snapshots."""

import json
import secrets

from .contracts import DockError, Status, digest, encode
from .db import TERMINAL, event, identity, local_dir, uid
from .workspace import inputs, prepare_prompt, sha

JOIN = """SELECT t.*,r.request_id,r.intent_hash,r.request_hash,r.created,
           s.project,s.account,s.route,s.binding,s.active,s.last_ready,s.last_turn_hash,
           p.path,p.identity,p.profile,w.pause,w.guard,
           i.armed_at,i.returned,i.observed
    FROM tasks t JOIN requests r USING(task_id)
    JOIN sessions s USING(conv_id) JOIN projects p USING(project)
    JOIN worker_state w ON w.id=1 LEFT JOIN send_intents i USING(task_id) """


def fetch(c, task_id):
    row = c.execute(JOIN + " WHERE t.task_id=?", (task_id,)).fetchone()
    if not row:
        raise DockError("NOT_FOUND")
    return dict(row)


def lookup(db, tid):
    with db.tx() as c:
        return fetch(c, tid)


def replay(c, key, request_hash):
    prior = c.execute("SELECT * FROM requests WHERE request_id=?", (key,)).fetchone()
    if prior:
        if request_hash != prior["request_hash"]:
            raise DockError("IDEMPOTENCY_CONFLICT", next_action="REVIEW")
        return prior["task_id"]


def reserve(c, project, body, task_id):
    if body["kind"] == "dispatch":
        conv = uid("cv_")
        c.execute(
            """INSERT INTO sessions(conv_id,project,account,binding,active)
                     VALUES(?,?,?,'provisional',?)""",
            (conv, project["project"], project["account"], task_id),
        )
        return conv
    conv = body["conv_id"]
    row = c.execute(
        "SELECT * FROM sessions WHERE conv_id=? AND project=?", (conv, project["project"])
    ).fetchone()
    if not row:
        raise DockError("SESSION_NOT_FOUND")
    if row["active"]:
        raise DockError("SESSION_BUSY", task_id=row["active"])
    if row["binding"] != "bound" or not row["route"] or row["account"] != project["account"]:
        raise DockError("SESSION_UNAVAILABLE", next_action="REVIEW")
    if row["last_ready"] != body["parent_task_id"]:
        raise DockError("STALE_PARENT", next_action="REVIEW")
    if (
        c.execute(
            """UPDATE sessions SET active=?,revision=revision+1
           WHERE conv_id=? AND revision=? AND active IS NULL AND last_ready=?""",
            (task_id, conv, row["revision"], body["parent_task_id"]),
        ).rowcount
        != 1
    ):
        raise DockError("SESSION_BUSY")
    return conv


def check_intent(c, key, intent_hash, now):
    prior = c.execute(
        """SELECT t.task_id,t.stage FROM tasks t JOIN requests r USING(task_id)
             WHERE r.intent_hash=? AND (t.updated>=? OR t.stage NOT IN ('FAILED','COMPLETED','ABANDONED')
             OR t.delivery='UNKNOWN') ORDER BY t.seq DESC LIMIT 1""",
        (intent_hash, now - 86400),
    ).fetchone()
    if prior:
        if (
            prior["stage"] in TERMINAL
            and c.execute(
                """SELECT 1 FROM repeat_permits
            WHERE request_id=? AND original=? AND expires>?""",
                (key, prior["task_id"], now),
            ).fetchone()
        ):
            return prior["task_id"]
        raise DockError("POSSIBLE_DUPLICATE", task_id=prior["task_id"])


class Queue:
    def build_prompt(self, project, body, marker, task_id, fingerprints):
        if "bundle" in body:
            raise DockError("M6_REQUIRED")
        return prepare_prompt(body, marker)

    def __init__(self, db, profile):
        self.db, self.profile = db, profile
        with db.tx() as c:
            if not c.execute("SELECT 1 FROM projects WHERE profile=?", (profile,)).fetchone():
                raise DockError("UNKNOWN_PROFILE")

    def accept(self, args, *, approved_inputs=None):
        path = local_dir(args.dir)
        key = args.request_id
        with self.db.tx() as c:
            project = c.execute(
                "SELECT * FROM projects WHERE profile=? AND identity=?",
                (self.profile, identity(path)),
            ).fetchone()
            if not project:
                raise DockError("PROJECT_NOT_ALLOWED")
            body, timeout = args.canonical(project["project"])
            request_hash = digest([body, timeout])
            intent_hash = digest(body)
            existing = replay(c, key, request_hash)
            if existing:
                return existing, False
            check_intent(c, key, intent_hash, self.db.clock())
        marker = secrets.token_hex(16)
        fingerprints = inputs(project, body)
        # Compare the bytes actually being admitted, after the prior-key lookup.
        if approved_inputs is not None and digest(fingerprints) != approved_inputs:
            raise DockError("APPROVED_INPUT_CHANGED")
        task_id = uid("t_")
        prompt = self.build_prompt(project, body, marker, task_id, fingerprints)
        with self.db.tx(write=True) as c:
            now = self.db.clock()
            existing = replay(c, key, request_hash)
            if existing:
                return existing, False
            prior = check_intent(c, key, intent_hash, now)
            if c.execute("SELECT pause FROM worker_state").fetchone()[0]:
                raise DockError("QUEUE_PAUSED", next_action="REVIEW")
            if self.db.mode == "sessions":
                self.db.require_slot(c, key)
            conv = reserve(c, project, body, task_id)
            c.execute(
                """INSERT INTO tasks(task_id,conv_id,parent,marker,body,prompt,prompt_hash,
                    inputs,timeout_min,expires,output_state,updated,repeat_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    task_id,
                    conv,
                    body.get("parent_task_id"),
                    marker,
                    encode(body),
                    prompt,
                    digest(prompt),
                    encode(fingerprints),
                    timeout,
                    now + 120,
                    "PENDING" if body["outputs"] else "NOT_REQUIRED",
                    now,
                    prior,
                ),
            )
            c.execute(
                "INSERT INTO requests VALUES(?,?,?,?,?)",
                (key, request_hash, intent_hash, task_id, now),
            )
            c.execute("DELETE FROM repeat_permits WHERE request_id=?", (key,))
            event(c, task_id, now, "QUEUED")
        return task_id, True

    def status(self, args: Status):
        with self.db.tx() as c:
            query = JOIN + " WHERE p.profile=? "
            if args.task_id or args.request_id:
                selector = "t.task_id" if args.task_id else "r.request_id"
                row = c.execute(
                    query + f"AND {selector}=?", (self.profile, args.task_id or args.request_id)
                ).fetchone()
                if not row:
                    raise DockError("NOT_FOUND")
            else:
                if not args.all:
                    query += " AND t.stage NOT IN ('FAILED','COMPLETED','ABANDONED')"
                rows = c.execute(
                    query + " ORDER BY t.seq DESC LIMIT ? OFFSET ?",
                    (self.profile, args.limit + 1, args.offset),
                ).fetchall()
                return {
                    "schema_version": 1,
                    "mode": self.db.mode,
                    "tasks": [self.describe(r, False) for r in rows[: args.limit]],
                    "more": len(rows) > args.limit,
                    "offset": args.offset,
                    "paused": bool(c.execute("SELECT pause FROM worker_state").fetchone()[0]),
                }
        return self.describe(row, True)

    def describe(self, r, detail):
        stage = r["stage"]
        status = {
            "COMPLETED": "done",
            "FAILED": "failed",
            "ABANDONED": "abandoned",
            "PAUSED": "blocked",
        }.get(stage, "blocked" if r["pause"] else "running")
        result = {
            "schema_version": 1,
            "mode": self.db.mode,
            "status": status,
            **{
                k: r[k]
                for k in (
                    "request_id",
                    "task_id",
                    "conv_id",
                    "stage",
                    "delivery",
                    "output_state",
                    "created",
                    "updated",
                )
            },
            "project_id": r["project"],
            "intent_summary": r["intent_hash"][:16],
            "last_observed_at": r["observed"],
            "retryable": False,
            "reason_code": r["reason"] or (r["pause"] if status == "blocked" else None),
            "session_bound": r["binding"] == "bound",
            "can_followup": bool(
                stage == "COMPLETED"
                and r["binding"] == "bound"
                and not r["pause"]
                and not r["active"]
                and r["last_ready"] == r["task_id"]
            ),
            "next_action": {"running": "POLL", "blocked": "REVIEW"}.get(status, "NONE"),
        }
        if status == "running":
            result["poll_after_ms"] = 2000
        if detail and stage == "COMPLETED":
            files = json.loads(r["manifest"])
            try:
                path = self.db.artifacts(r).publish(r["answer"], files, verify_only=True)
            except (OSError, DockError):
                raise DockError("ARTIFACT_CHANGED", task_id=r["task_id"]) from None
            raw = r["answer"].encode("utf-8")
            if len(raw) > 65536:
                result.update(truncated=True, result_bytes=len(raw), result_sha256=sha(raw))
            result.update(
                result=raw[:65536].decode("utf-8", "ignore"),
                result_path=str(path),
                artifacts=files,
                result_source="chat+files" if files else "chat",
            )
        return result
