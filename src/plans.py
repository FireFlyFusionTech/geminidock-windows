"""Immutable, local source snapshots and crash-safe progress. No desktop dependencies."""

import os
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import source
from .contracts import DockError, digest, encode
from .db import identity
from .isolation import checked, overlap
from .lease import mutex
from .packets import HEX, MAX_PARTS, MAX_ROUND, SIZES, generate, reticket, strict_json, unpack
from .workspace import atomic_write, check_names, guarded, read_file, sha

MAX_METADATA = 64 * 1024 * 1024


def outside_mounts(*paths, required=None, project=None):
    """A parent grant exposes everything underneath it, including private result files."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        if required is not None:
            raise DockError("MOUNTS_UNAVAILABLE")
        return
    registry = Path(local) / "Gemini" / "connected_folders.json"
    try:
        registry.lstat()
    except FileNotFoundError:
        if required is not None:
            raise DockError("MOUNTS_UNAVAILABLE") from None
        return
    try:
        data = read_file(guarded(Path(local), "Gemini/connected_folders.json"))[0]
        accounts = strict_json(data.removeprefix(b"\xef\xbb\xbf"), "MOUNTS_UNAVAILABLE")["accounts"]
        registered = set()
        for key, item in accounts.items():
            for folder in item.get("mounted", []):
                mount = Path(folder)
                if not mount.is_absolute() or any(overlap(mount.resolve(), p) for p in paths):
                    raise DockError("PRIVATE_PATH_EXPOSED")
                if required and digest(key) != project["account"]:
                    if overlap(mount.resolve(), Path(project["path"])):
                        raise DockError("MOUNT_ACCOUNT_CONFLICT")
                    continue
                registered.add(mount)
        if required is not None and required not in registered:
            raise DockError("MOUNT_UNVERIFIED")
    except (AttributeError, KeyError, TypeError, OSError, RuntimeError, ValueError):
        raise DockError("MOUNTS_UNAVAILABLE") from None


def immutable(root, rel, data):
    """Never replace different data at a published name, including on partial retries."""
    check_names([rel])
    path = guarded(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        current = read_file(guarded(root, rel))[0]
    except FileNotFoundError:
        # Install a complete flushed file without replacing a racing writer.
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        temp = Path(tmp.name)
        try:
            if os.name == "nt":
                temp.rename(path)
            else:
                os.link(temp, path)
        except FileExistsError:
            pass
        finally:
            temp.unlink(missing_ok=True)
        current = read_file(guarded(root, rel))[0]
    if current != data:
        raise DockError("FILE_CONFLICT")
    return path


def metadata(value):
    data = encode(value).encode()
    if len(data) > MAX_METADATA:
        raise DockError("PLAN_TOO_LARGE")
    return data


def snapshot(job, raw):
    checksum = sha(raw)
    immutable(job, f"packets/{checksum[:24]}.txt", raw)
    return {"sha256": checksum, "bytes": len(raw)}


def patch_boundaries(selected, part_kib, batch_size):
    """Greedy grouping, never split a patch preimage across turns."""
    ends = []
    start = last = 0
    spanning = None
    for number, raw in enumerate(generate(selected, part_kib), 1):
        tail = unpack(raw)[0][-1]
        if tail["offset"] + len(tail["text"].encode()) != selected["files"][tail["path"]]["bytes"]:
            spanning = tail["path"]
            continue
        if number - last > batch_size:
            raise DockError(
                "PATCH_FILE_OVER_BUDGET",
                path=spanning or tail["path"],
                required_parts=number - last,
            )
        if number - start > batch_size:
            ends.append(last)
            start = last
        last = number
        spanning = None
    return ends + [last]


def create(job, repo, task, *, part_kib=32, batch_size=2, patch=False, **selection):
    job = Path(job)
    repo = checked(repo)
    checked(job.parent)
    check_names([job.name])
    if overlap(job, repo):
        raise DockError("UNSAFE_LAYOUT")
    outside_mounts(job)
    if not task.strip() or len(task) > 8000 or any(c in task for c in "\r\n\0"):
        raise DockError("INVALID_TEXT")
    if part_kib not in SIZES or not 1 <= batch_size <= MAX_PARTS:
        raise DockError("INVALID_BUDGET")
    if job.exists():
        raise DockError("NEW_JOB_REQUIRED")
    selected = source.select(repo, **selection)
    ends = patch_boundaries(selected, part_kib, batch_size) if patch else None
    try:
        job.mkdir()
    except FileExistsError:
        raise DockError("NEW_JOB_REQUIRED") from None
    with mutex(checked(job)):
        packets = [snapshot(job, p) for p in generate(selected, part_kib)]
        source.check_source(selected)
        plan = dict(
            version=1,
            id=secrets.token_hex(16),
            job=str(job),
            identity=identity(job),
            task=task,
            mode="patch" if patch else "review",
            part_kib=part_kib,
            batch_size=batch_size,
            batch_ends=ends or [*range(batch_size, len(packets), batch_size), len(packets)],
            selection=selection,
            source=selected,
            packets=packets,
        )
        data = metadata(plan)
        atomic_write(guarded(job, "plan.json"), data)
        state = dict(
            plan_sha256=sha(data),
            channel=None,
            rounds=[],
            pending=None,
            supplement_refs=[],
            extras={},
        )
        result = Plan(job, plan, state)
        result.save()
        return result.summary()


class Plan:
    def __init__(self, job, plan, state):
        self.job, self.plan, self.state = job, plan, state
        self.source = plan["source"]
        self.root = Path(self.source["root"])
        self.packets = plan["packets"]
        self.ends = plan["batch_ends"]
        self.total = len(self.ends)

    @property
    def rounds(self):
        return self.state["rounds"]

    @property
    def last(self):
        return self.rounds[-1] if self.rounds else None

    @property
    def completed(self):
        return sum(r["state"] in ("complete", "no_change") for r in self.rounds)

    @property
    def waiting(self):
        return bool(
            self.last and self.last["state"] == "need_context" and not self.state["supplement_refs"]
        )

    @property
    def pending(self):
        return self.state["pending"]

    def save(self):
        if identity(checked(self.job)) != self.plan["identity"]:
            raise DockError("JOB_CHANGED")
        data = metadata(dict(data=self.state, checksum=digest(self.state)))
        atomic_write(guarded(self.job, "progress.json"), data)

    def summary(self):
        channel = self.state["channel"]
        return dict(
            job=str(self.job),
            id=self.plan["id"],
            head=self.source["head"],
            mode=self.plan["mode"],
            coverage=self.source["coverage"],
            part_kib=self.plan["part_kib"],
            parts=len(self.packets),
            packet_bytes=sum(p["bytes"] for p in self.packets),
            batches=self.total,
            completed=self.completed,
            unchanged=sum(r["state"] == "no_change" for r in self.rounds),
            patched_files=sum(len(r["patched"]) for r in self.rounds),
            rounds=len(self.rounds),
            extra_files=len(self.state["extras"]),
            channel=channel and channel["kind"],
        )

    def check(self, names=None):
        all_files = self.source["files"] | self.state["extras"]
        return source.check_source(dict(self.source, files=all_files), names)

    def base_refs(self):
        batch = self.completed
        if batch >= self.total:
            raise DockError("JOB_COMPLETE")
        offset = self.ends[batch - 1] if batch else 0
        return self.packets[offset : self.ends[batch]]

    def current_refs(self):
        return self.state["supplement_refs"] or self.base_refs()

    def read_packets(self, refs):
        packets = []
        for spec in refs:
            checksum = spec["sha256"]
            if not HEX.fullmatch(checksum):
                raise DockError("JOB_CHANGED")
            raw, sig = read_file(guarded(self.job, f"packets/{checksum[:24]}.txt"))
            if sig[-1] != checksum or len(raw) != spec["bytes"]:
                raise DockError("PACKET_CHANGED")
            packets.append(raw)
        return packets

    def check_batch(self, refs):
        packets = self.read_packets(refs)
        names = {row["path"] for p in packets for row in unpack(p)[0]}
        self.check(names)
        return packets

    def accepted(self, r):
        data, sig = read_file(guarded(self.job, f"rounds/{r['seq']}/verified.json"))
        if sig[-1] != r["result_sha256"]:
            raise DockError("CHECKPOINT_CHANGED")
        return data

    def supplement(self, names):
        if self.pending or not self.waiting or not names:
            raise DockError("NO_CONTEXT_REQUEST")
        self.check()
        self.accepted(self.last)
        prior = self.read_packets(self.base_refs())
        current = {r["path"] for p in prior for r in unpack(p)[0]}
        check_names([*current, *names])
        selected = source.select(self.root, extra=names, only_extra=True)
        additions = []
        for raw in generate(selected, self.plan["part_kib"]):
            if len(prior) + len(additions) >= MAX_ROUND:
                raise DockError("CONTEXT_OVER_BUDGET")
            additions.append(raw)
        for path, spec in selected["files"].items():
            old = self.source["files"].get(path) or self.state["extras"].get(path)
            if old and spec["sha256"] != old["sha256"]:
                raise DockError("SOURCE_CHANGED")
            if not old:
                self.state["extras"][path] = spec
        self.check()
        self.state["supplement_refs"] = [snapshot(self.job, reticket(p)) for p in prior] + [
            snapshot(self.job, p) for p in additions
        ]
        self.save()
        return dict(self.summary(), added=names, parts_next=len(self.current_refs()))


@contextmanager
def opened(job):
    job = checked(job)
    outside_mounts(job)
    with mutex(job):
        try:
            raw, sig = read_file(guarded(job, "plan.json"), limit=MAX_METADATA)
            plan = strict_json(raw, "JOB_CHANGED")
            journal = strict_json(
                read_file(guarded(job, "progress.json"), limit=MAX_METADATA)[0], "JOB_CHANGED"
            )
            state = journal["data"]
            if (
                digest(state) != journal["checksum"]
                or sig[-1] != state["plan_sha256"]
                or plan["version"] != 1
                or plan["identity"] != identity(job)
                or Path(plan["job"]) != job
            ):
                raise DockError("JOB_CHANGED")
            instance = Plan(job, plan, state)
        except (TypeError, KeyError, FileNotFoundError):
            raise DockError("JOB_CHANGED") from None
        yield instance
