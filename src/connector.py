"""Advisory, bounded Connector 1.8 log counts. Never a delivery or retry signal."""

import json
import math
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from .contracts import DockError, Status
from .workspace import guarded, read_file

# Glog has local month/day, no year or conversation identifier. Do not emit log text.
LINE = re.compile(
    rb"^[IWEF](\d{4}) (\d\d:\d\d:\d\d)(?:\.\d+)?\s+\d+\s+[\w.-]+\.go:\d+\]"
    rb"\s+\[connector\]\s+(.+)"
)
EVENTS = (
    (b"Session pipe: ATTACH_FOLDER -> ok=true", "attached"),
    (b"Session pipe: DETACH_FOLDER -> ok=true", "detached"),
    (b"Sandbox: chat policy built", "policy"),
    (b"ConnectAck: connected=true", "handshake"),
    (b"ConnectAck: connected=false", "disconnected"),
    (b"ToolCall received", "calls"),
    (b"ToolResult sent", "returns"),
    (b"Sandbox: OS sandbox created", "sandbox"),
    (b"SessionComplete", "ended"),
    (b"Proactive rollover", "rollover"),
)
TOOLS = {
    b"view_file": "read",
    b"read_file": "read",
    b"write_to_file": "write",
    b"list_dir": "list",
    b"list_mcp": "discovery",
}


def file_evidence(row):
    body = json.loads(row["body"])
    return {
        "input_count": len(body["inputs"]),
        "output_count": len(body["outputs"]),
        "bundle": bool(body.get("bundle")),
        "published": bool(body["outputs"] and row["stage"] == "COMPLETED"),
        "delivery_confirmed": row["delivery"] == "CONFIRMED",
        "answer_recorded": bool(row["answer"]),
        "files_before_receipt": row["output_state"] == "VERIFIED" and not row["answer"],
    }


def classify(counts, expected):
    if not expected:
        return "NO_FILES_REQUESTED"
    if counts["denied"] or counts["disconnected"]:
        return "ERROR_SIGNAL"
    if counts["write"]:
        return "WRITE_REQUEST_SEEN"
    if counts["read"] or counts["list"]:
        return "READ_OR_LIST_SEEN"
    if counts["calls"] or counts["discovery"] or counts["other"]:
        return "NO_KNOWN_FILE_TOOL"
    if counts["handshake"]:
        return "HANDSHAKE_ONLY"
    return "NO_TOOL_EVIDENCE"


def summarize_log(path, start, end, *, expected=True):
    """Correlate local wall-clock seconds, including an interval across New Year."""
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= end - start <= 86400):
        raise DockError("INVALID_INTERVAL")
    try:
        lo, hi = [
            datetime.fromtimestamp(t).strftime("%m%d %H:%M:%S").encode() for t in (start, end)
        ]
    except (ValueError, OSError, OverflowError):
        raise DockError("INVALID_INTERVAL") from None
    try:
        path = Path(path).absolute()
        data = read_file(guarded(Path(path.anchor), path.relative_to(path.anchor).as_posix()))[0]
    except (DockError, OSError, ValueError) as exc:
        return {
            "signal": "LOG_UNAVAILABLE",
            "reason": getattr(exc, "code", "LOG_UNREADABLE"),
            "counts": {},
            "attribution": "unknown",
        }
    counts = Counter()
    before = after = False
    for line in data.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        stamp = m[1] + b" " + m[2]
        if lo <= hi:
            before |= stamp <= lo
            after |= stamp >= hi
            if not lo <= stamp <= hi:
                continue
        elif hi < stamp < lo:
            continue
        message = m[3]
        if message.startswith(b"-> "):
            tool = message[3:].split(None, 1)
            counts[TOOLS.get(tool[0] if tool else None, "other")] += 1
        elif re.search(
            rb"OS sandbox unavailable|permission_denied|access is denied", message, re.I
        ):
            counts["denied"] += 1
        else:
            for prefix, tag in EVENTS:
                if message.startswith(prefix):
                    counts[tag] += 1
                    break
    return {
        "signal": classify(counts, expected),
        "counts": dict(counts),
        "attribution": "ambiguous" if counts["handshake"] > 1 else "time_only",
        "coverage_uncertain": not (before and after) or counts["calls"] != counts["returns"],
    }


def diagnose(queue, task_id, log):
    """Read-only. An unarmed task has no connector window to correlate."""
    from .queue import lookup

    failure = None
    try:
        status = queue.status(Status(task_id=task_id))
    except DockError as exc:
        if exc.code != "ARTIFACT_CHANGED":
            raise
        failure = exc.code
        status = queue.describe(lookup(queue.db, task_id), False)
    row = lookup(queue.db, task_id)
    result = {k: status[k] for k in ("stage", "delivery", "output_state", "reason_code")}
    evidence = file_evidence(row)
    if failure:
        evidence.update(published=False, publication_error=failure)
    result["files"] = evidence
    start = row["armed_at"]
    if start is None:
        result["connector"] = {"signal": "NOT_ARMED"}
    else:
        end = row["updated"] if status["status"] != "running" else time.time()
        result["connector"] = summarize_log(
            log,
            start,
            min(start + 86400, max(start, end)),
            expected=bool(evidence["input_count"] or evidence["output_count"]),
        )
    return result
