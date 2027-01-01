"""A narrow, local view of an already registered M6 project. No submit or UI authority."""

import json
from pathlib import Path

from . import proof
from .contracts import DockError, Status, digest, encode, parse
from .db import identity, uid
from .isolation import checked, overlap
from .managed import PROMPT_LIMIT, SessionQueue
from .packets import MAX_ROUND
from .plans import immutable, outside_mounts
from .queue import lookup
from .sessions import backend
from .workspace import guarded, inputs, read_file


class Exchange:
    def __init__(self, job, lab, project):
        lab = checked(lab)
        project = checked(project)
        db = backend(lab)
        if not db.layout:
            raise DockError("M6_REQUIRED")
        db.layout.project(project)
        for path in (job.root, job.job):
            if overlap(path, lab) or overlap(path, db.mount):
                raise DockError("UNSAFE_LAYOUT")
        outside_mounts(job.root, job.job, lab)
        with db.tx() as c:
            row = c.execute(
                "SELECT * FROM projects WHERE profile='m4' AND identity=?", (identity(project),)
            ).fetchone()
        if not row or project != Path(row["path"]):
            raise DockError("PROJECT_NOT_ALLOWED")
        self.project = dict(row)
        self.path = project
        self.queue = SessionQueue(db, "m4")
        self.db = db
        self.channel = dict(
            kind="desktop",
            lab=str(lab),
            project=str(project),
            project_id=row["project"],
            storage=identity(db.path),
            layout=list(db.layout.ids),
        )
        if job.state["channel"] and self.channel != job.state["channel"]:
            raise DockError("CHANNEL_MISMATCH")

    @classmethod
    def reopen(cls, job):
        channel = job.state["channel"]
        if not channel or channel["kind"] != "desktop":
            raise DockError("CHANNEL_MISMATCH")
        return cls(job, channel["lab"], channel["project"])

    def available(self):
        if guarded(self.db.layout.root, "STOP").exists():
            raise DockError("STOP_REQUESTED")
        state = self.queue.status(Status(limit=1))
        if state["paused"]:
            raise DockError("QUEUE_PAUSED")
        if state["tasks"]:
            raise DockError("QUEUE_BUSY", task_id=state["tasks"][0]["task_id"])

    def parent(self, job):
        if not job.last:
            raise DockError("NO_PARENT")
        prior = self.queue.status(Status(task_id=job.last["task_id"]))
        if (
            not prior["can_followup"]
            or prior["conv_id"] != job.last["conv_id"]
            or prior["project_id"] != self.project["project"]
        ):
            raise DockError("STALE_PARENT")
        return dict(parent_task_id=prior["task_id"], conv_id=prior["conv_id"])

    def text_limit(self, mode):
        """Price the worst case (including a supplement) with the real session template."""
        hashes = {f"packs/{'0' * 24}/{i + 1}.txt": "0" * 64 for i in range(MAX_ROUND)}
        body = dict(
            inputs=list(hashes),
            outputs=proof.outputs(mode),
            text="",
            bundle=dict(mode=mode, sha256=digest(hashes)),
        )
        overhead = self.queue.build_prompt(self.project, body, "0" * 32, uid("t_"), hashes)
        return PROMPT_LIMIT - len(overhead)

    def check_grant(self, job):
        outside_mounts(
            job.root, job.job, self.db.layout.root, required=self.db.mount, project=self.project
        )

    def build(self, job, record, text, followup):
        self.check_grant(job)
        refs = record["refs"]
        paths = [f"packs/{record['key']}/{i + 1}.txt" for i in range(len(refs))]
        hashes = {p: s["sha256"] for p, s in zip(paths, refs, strict=True)}
        mode = job.plan["mode"]
        turn = dict(text=text, **self.parent(job)) if followup else dict(brief_text=text)
        args = parse(
            record["tool"],
            dict(
                request_id=record["request_id"],
                dir=str(self.path),
                inputs=paths,
                outputs=proof.outputs(mode),
                bundle=dict(mode=mode, sha256=digest(hashes)),
                **turn,
            ),
        )
        body, timeout = args.canonical(self.project["project"])
        prompt = self.queue.build_prompt(self.project, body, "0" * 32, uid("t_"), hashes)
        record.update(
            prompt_chars=len(prompt),
            request_hash=digest([body, timeout]),
            inputs=hashes,
            args=args.model_dump(exclude_none=True),
        )
        if self.status(record):
            raise DockError("REQUEST_EXISTS")

    def stage(self, job, record, packets):
        self.available()
        self.check_grant(job)
        if record["tool"] == "followup":
            self.parent(job)
        self.db.layout.project(self.path)
        if identity(self.path) != self.project["identity"]:
            raise DockError("PROJECT_CHANGED")
        args = parse(record["tool"], record["args"])
        body, timeout = args.canonical(self.project["project"])
        if digest([body, timeout]) != record["request_hash"]:
            raise DockError("CHECKPOINT_CHANGED")
        for rel, data in zip(body["inputs"], packets, strict=True):
            immutable(self.path, rel, data)
        if inputs(self.project, body) != record["inputs"]:
            raise DockError("BUNDLE_CHANGED")
        immutable(job.job, f"rounds/{record['seq']}/request.json", encode(record["args"]).encode())

    def status(self, record):
        try:
            status = self.queue.status(Status(request_id=record["request_id"]))
        except DockError as exc:
            if exc.code == "NOT_FOUND":
                return None
            raise
        row = lookup(self.db, status["task_id"])
        if (
            row["project"] != self.project["project"]
            or row["request_hash"] != record["request_hash"]
            or json.loads(row["inputs"]) != record["inputs"]
            or digest([json.loads(row["body"]), row["timeout_min"]]) != record["request_hash"]
            or digest(row["prompt"]) != row["prompt_hash"]
        ):
            raise DockError("TASK_MISMATCH")
        return {
            k: status[k]
            for k in (
                "task_id",
                "status",
                "conv_id",
                "stage",
                "delivery",
                "output_state",
                "reason_code",
                "can_followup",
            )
        }

    def collect(self, job, record):
        status = self.status(record)
        if not status:
            raise DockError("NOT_SUBMITTED")
        if (
            status["stage"] != "COMPLETED"
            or status["delivery"] != "CONFIRMED"
            or status["output_state"] != "VERIFIED"
        ):
            raise DockError("UNVERIFIED_TASK", task_id=status["task_id"], stage=status["stage"])
        self.available()
        request = read_file(guarded(job.job, f"rounds/{record['seq']}/request.json"))[0]
        if request != encode(record["args"]).encode():
            raise DockError("REQUEST_CHANGED")
        row = lookup(self.db, status["task_id"])
        files = self.db.artifacts(row)
        manifest = json.loads(row["manifest"])
        if len(manifest) != 1 or manifest[0]["path"] != proof.RESULT:
            raise DockError("ARTIFACT_CHANGED")
        data, sig = read_file(guarded(files.final, "files/" + proof.RESULT))
        if sig[-1] != manifest[0]["sha256"]:
            raise DockError("ARTIFACT_CHANGED")
        return data, dict(task_id=row["task_id"], conv_id=row["conv_id"])
