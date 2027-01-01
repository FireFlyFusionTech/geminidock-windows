"""Read declared project inputs. The M2 simulator writes ONLY inside the private home."""

import hashlib
import json
import os
import stat
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from .contracts import DockError, encode
from .db import identity

MAX_FILE = 10 * 1024 * 1024
MAX_TOTAL = 50 * 1024 * 1024


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_names(names):
    seen = set()
    parents = set()
    for raw in names:
        parts = raw.split("/")
        if any(
            (
                not p
                or p in (".", "..")
                or p.endswith((" ", "."))
                or any(ord(ch) < 32 or ch in r'<>:"\|?*' for ch in p)
                or PureWindowsPath(p).is_reserved()
            )
            for p in parts
        ):
            raise DockError("INVALID_PATH")
        key = raw.casefold()
        components = key.split("/")
        ancestors = ["/".join(components[:n]) for n in range(1, len(components))]
        if key in seen or key in parents or any(p in seen for p in ancestors):
            raise DockError("DUPLICATE_PATH")
        seen.add(key)
        parents.update(ancestors)


def guarded(root, rel):
    path = root
    for part in [None, *rel.split("/")]:
        if part is not None:
            path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise DockError("UNSAFE_LINK")
    return path


def read_file(path, *, limit=MAX_FILE):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise DockError("UNSAFE_LINK")
    if info.st_size > limit:
        raise DockError("FILE_TOO_LARGE")
    with path.open("rb") as fp:
        first = os.fstat(fp.fileno())
        data = fp.read(info.st_size + 1)
        last = os.fstat(fp.fileno())
    for other in (first, last, path.lstat()):
        if not os.path.samestat(info, other) or (info.st_mtime_ns, info.st_size, 1) != (
            other.st_mtime_ns,
            len(data),
            other.st_nlink,
        ):
            raise DockError("FILE_CHANGED")
    return data, (info.st_dev, info.st_ino, info.st_mtime_ns, len(data), sha(data))


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def inputs(project, body, dest=None):
    root = Path(project["path"])
    check_names(body["inputs"])
    check_names([item["path"] for item in body["outputs"]])
    result = {}
    packets = []
    total = 0
    try:
        if identity(root) != project["identity"] or root.resolve(strict=True) != root:
            raise DockError("PROJECT_CHANGED")
        for rel in body["inputs"]:
            data, sig = read_file(guarded(root, rel))
            total += len(data)
            if total > MAX_TOTAL:
                raise DockError("TOTAL_TOO_LARGE")
            result[rel] = sig[-1]
            if body.get("bundle"):
                packets.append(data)
            if dest is not None:
                atomic_write(guarded(dest, rel), data)
        if body.get("bundle"):
            from .proof import contract, inspect_packets

            contract(body, result)
            inspect_packets(packets)
        return result
    except OSError:
        raise DockError("INPUT_UNAVAILABLE") from None


def prepare_prompt(body, marker):
    text = (
        f"本轮标记 {marker}\n任务要求\n{body['text']}\n"
        f"仅使用本轮已声明输入 {encode(body['inputs'])}，输出 {encode(body['outputs'])}。"
        "无文件要求时只使用会话上下文，给出实际结果或失败原因。\n"
        f"成功时末行写 GD_OK {marker}，失败时末行写 GD_ERROR {marker}。"
    )
    if len(text) > 8000:
        raise DockError("PROMPT_TOO_LONG")
    return text


def reject_constant(_):
    raise ValueError("non-finite JSON number")


def valid(data, spec):
    try:
        text = data.decode("utf-8")
        if spec["kind"] == "json":
            obj = json.loads(text, parse_constant=reject_constant)
            return isinstance(obj, dict) and all(k in obj for k in spec["required_keys"])
        return bool(text.strip())
    except (UnicodeError, ValueError, RecursionError):
        return False


class Artifacts:
    """Two observations >=1s apart, immutable private snapshots and restartable delivery."""

    def __init__(self, home, task_id):
        self.root = home / "spool" / task_id
        self.input_dir = self.root / "in"
        self.out = self.root / "out"
        self.final = self.root / "published"
        self.previous = None

    def check_inputs(self, t, copy):
        if self.out.exists() and any(self.out.iterdir()):
            raise DockError("OUTPUT_NOT_EMPTY")
        dest = self.input_dir if copy else None
        if inputs(t, json.loads(t["body"]), dest) != json.loads(t["inputs"]):
            raise DockError("INPUT_CHANGED")

    def manifest_bytes(self, answer, files):
        return encode(files).encode()

    def valid_output(self, data, item):
        return valid(data, item)

    def sample(self, specs, now):
        if not specs:
            return "NOT_REQUIRED", []
        try:
            batch = self.read(specs)
        except (FileNotFoundError, PermissionError):
            self.previous = None
            return "PENDING", []
        signature = [s for _, s in batch]
        if not self.previous or self.previous[1] != signature:
            self.previous = (now, signature)
            return "PENDING", []
        if now - self.previous[0] < 1:
            return "PENDING", []
        files = []
        for item, (data, sig) in zip(specs, batch, strict=True):
            if not self.valid_output(data, item):
                return "INVALID", []
            snap = self.root / "snapshots" / sig[-1]
            if not snap.exists():
                atomic_write(snap, data)
            if read_file(snap)[1][-1] != sig[-1]:
                raise DockError("SNAPSHOT_CHANGED")
            files.append(
                {"path": item["path"], "kind": item["kind"], "bytes": len(data), "sha256": sig[-1]}
            )
        return "VERIFIED", files

    def read(self, specs):
        batch = []
        total = 0
        for item in specs:
            data, sig = read_file(guarded(self.out, item["path"]))
            total += len(data)
            if total > MAX_TOTAL:
                raise DockError("TOTAL_TOO_LARGE")
            batch.append((data, sig))
        return batch

    def verify_source(self, files):
        batch = self.read(files)
        if [s[-1] for _, s in batch] != [f["sha256"] for f in files]:
            raise DockError("OUTPUT_CHANGED")
        return batch

    def publish(self, answer, files, *, verify_only=False):
        def ensure(rel, data):
            dest = guarded(self.final, rel)
            if not verify_only and not dest.exists():
                atomic_write(dest, data)
            if read_file(dest)[0] != data:
                raise DockError("ARTIFACT_CHANGED")

        for item in files:
            data = read_file(self.root / "snapshots" / item["sha256"])[0]
            if sha(data) != item["sha256"]:
                raise DockError("ARTIFACT_CHANGED")
            ensure("files/" + item["path"], data)
        ensure("manifest.json", self.manifest_bytes(answer, files))
        ensure("result.md", (answer + "\n\nDONE\n").encode())
        return self.final / "result.md"
