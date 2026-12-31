"""Sanitized desktop run events and delivery summaries shared by live backends."""

import time
from datetime import datetime

from .contracts import Status, digest, encode
from .queue import lookup


class Trace:
    def __init__(self, lab):
        self.start = time.monotonic()
        self.path = lab / (
            "run-" + datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f") + ".jsonl"
        )
        print("Trace", self.path, flush=True)

    def __call__(self, kind, *, echo=False, **kw):
        row = {"t": round(time.monotonic() - self.start, 4), "event": kind, **kw}
        if self.path.parent.name.startswith("gd-m6-"):
            row["wall"] = time.time()
        with self.path.open("a", encoding="utf-8") as f:
            print(encode(row), file=f, flush=True)
        if echo or kind in (
            "outcome",
            "stopped",
            "preflight",
            "begin_send",
            "monitor",
            "control_error",
        ):
            print(encode(row), flush=True)


def summarize(q, t, log, ui):
    status = q.status(Status(task_id=t))
    state = lookup(q.db, t)
    details = {
        k: status[k]
        for k in (
            "task_id",
            "request_id",
            "stage",
            "status",
            "delivery",
            "reason_code",
            "output_state",
        )
    }
    log(
        "outcome",
        **details,
        fenced=state["armed_at"] is not None,
        sends=ui.attempts,
        ack_seconds=round(state["observed"] - state["armed_at"], 3)
        if state["observed"] and state["armed_at"]
        else None,
        result_hash=digest(status["result"])[:16] if status.get("result") else None,
        elapsed=round(state["updated"] - state["created"], 3),
        preview_seconds=round(ui.refresh.spent, 3),
    )
    return state
